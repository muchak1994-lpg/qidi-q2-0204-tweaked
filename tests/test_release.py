#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Release bundle: keys, manifest, signature.  Run:  python tests/test_release.py"""
import io
import json
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ed25519  # noqa: E402
import release  # noqa: E402


def edits(text):
    return [["  G1 X1\n", "  G1 X1\n  M117 %s\n" % text]]


def module(text, **more):
    return {"id": "m", "files": {"/etc/a.py": dict({"edits": edits(text)}, **more)}}


class Keys(unittest.TestCase):
    def test_keygen_writes_a_pair_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            secret, public = release.keygen(d)
            self.assertEqual(ed25519.public_key(release.read_key(secret)), release.read_key(public))
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(secret.stat().st_mode), 0o600)
            with self.assertRaises(release.ReleaseError):
                release.keygen(d)

    def test_a_bad_key_file_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "k").write_text("not hex")
            with self.assertRaises(release.ReleaseError):
                release.read_key(Path(d) / "k")
            (Path(d) / "k").write_text("ab" * 16)
            with self.assertRaises(release.ReleaseError):
                release.read_key(Path(d) / "k")


class Manifest(unittest.TestCase):
    def setUp(self):
        self.secret = bytes(range(32))
        self.public = ed25519.public_key(self.secret)
        self.files = {"/etc/a.cfg": b"one\n", "/usr/local/lib/x/b.py": b"print(1)\n"}
        self.owners = {"/etc/a.cfg": ["m1"], "/usr/local/lib/x/b.py": ["m2", "m1"]}
        self.zip = release.make_zip(self.files)
        self.manifest = release.make_manifest(
            "1.2.3", "01.01.03.04", self.files, self.owners,
            [{"id": "m1", "files": {}, "_dir": Path("x")}, {"id": "m2", "files": {}}],
            {"/etc/a.cfg": ["ab"]}, {"/etc/a.cfg": {"sha256": "cd", "size": 1}, "/other": {"sha256": "ef"}},
            "q2-update-1.2.3.zip", self.zip, originals={"/home/x.py": "99"},
            dropped=[{"id": "gone", "path": "/home/x.py", "versions": []}], since={"/home/x.py": {"m1": "1.2.3"}})
        self.body = release.manifest_bytes(self.manifest)
        self.sig = ed25519.sign(self.secret, self.body)

    def test_roundtrip(self):
        got = release.verify_manifest(self.body, self.sig, self.public)
        self.assertEqual(got["version"], "1.2.3")
        self.assertEqual(got["files"]["/etc/a.cfg"]["sha256"], release.sha256(b"one\n"))
        self.assertEqual(got["files"]["/usr/local/lib/x/b.py"]["modules"], ["m1", "m2"])
        self.assertEqual(got["zip"]["sha256"], release.sha256(self.zip))
        self.assertEqual(got["stock_index"], {"/etc/a.cfg": {"sha256": "cd"}})  # only files that are shipped
        self.assertNotIn("_dir", got["modules"][0])  # nothing of the PC's folders leaks into the manifest
        self.assertEqual(got["originals"], {"/home/x.py": "99"})
        self.assertEqual(got["dropped"], [{"id": "gone", "path": "/home/x.py", "versions": []}])
        self.assertEqual(got["since"], {"/home/x.py": {"m1": "1.2.3"}})

    def test_any_change_of_the_manifest_breaks_the_signature(self):
        with self.assertRaises(release.ReleaseError):
            release.verify_manifest(self.body.replace(b"1.2.3", b"9.9.9"), self.sig, self.public)

    def test_other_key_is_refused(self):
        with self.assertRaises(release.ReleaseError):
            release.verify_manifest(self.body, self.sig, ed25519.public_key(bytes(32)))

    def test_signed_but_unknown_format_is_refused(self):
        bad = release.manifest_bytes(dict(self.manifest, format=99))
        with self.assertRaises(release.ReleaseError):
            release.verify_manifest(bad, ed25519.sign(self.secret, bad), self.public)

    def test_manifest_bytes_are_stable(self):
        self.assertEqual(release.manifest_bytes(json.loads(self.body)), self.body)

    def test_zip_is_deterministic_and_holds_the_files(self):
        self.assertEqual(release.make_zip(self.files), self.zip)
        with zipfile.ZipFile(io.BytesIO(self.zip)) as z:
            self.assertEqual(sorted(z.namelist()), ["files/etc/a.cfg", "files/usr/local/lib/x/b.py"])
            self.assertEqual(z.read("files/etc/a.cfg"), b"one\n")


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "core.autocrlf=false"] + list(args), check=True, capture_output=True)


class ReleasedEdits(unittest.TestCase):
    """The printer must be able to take out the edits of every earlier release before it puts the new ones in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q")
        for tag, text in (("v1.0.0", "one"), ("v1.9.0", "two"), ("v1.10.0", "three")):
            self.write(text)
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-qm", tag)
            git(self.repo, "tag", tag)

    def write(self, text):
        folder = self.repo / "modules" / "m"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "module.json").write_text(json.dumps(module(text)), encoding="utf-8")

    def test_edits_of_earlier_releases_are_added_newest_release_first_without_doubles(self):
        mods = release.with_released_edits([module("new", previous=[edits("two")])], self.repo)
        spec = mods[0]["files"]["/etc/a.py"]
        self.assertEqual(spec["edits"], edits("new"))
        self.assertEqual(spec["previous"], [edits("two"), edits("three"), edits("one")])

    def test_the_given_modules_are_not_changed(self):
        original = [module("new")]
        release.with_released_edits(original, self.repo)
        self.assertNotIn("previous", original[0]["files"]["/etc/a.py"])

    def test_a_folder_without_git_is_refused(self):
        with tempfile.TemporaryDirectory() as plain:
            with self.assertRaises(release.ReleaseError):
                release.with_released_edits([module("new")], Path(plain))


class Since(unittest.TestCase):
    """A change to a file an installed module did not touch before is new, not missing: the printer applies it."""

    def test_the_first_release_that_had_a_change_is_named_and_a_new_one_gets_this_release(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            git(repo, "init", "-q")
            folder = repo / "modules" / "m"
            folder.mkdir(parents=True)
            for tag, paths in (("v1.0.0", ["/etc/a.py"]), ("v1.1.0", ["/etc/a.py", "/etc/b.py"])):
                (folder / "module.json").write_text(json.dumps(
                    {"id": "m", "files": {p: {"edits": edits(tag)} for p in paths}}), encoding="utf-8")
                git(repo, "add", "-A")
                git(repo, "commit", "-qm", tag)
                git(repo, "tag", tag)
            found = release.first_releases(repo)
        now = [{"id": "m", "files": {p: {"edits": edits("now")} for p in ("/etc/a.py", "/etc/b.py", "/etc/c.py")}},
               {"id": "own", "files": {"/etc/d.py": {"source": "d.py"}}}]
        self.assertEqual(release.since(now, found, "1.2.0"),
                         {"/etc/a.py": {"m": "1.0.0"}, "/etc/b.py": {"m": "1.1.0"}, "/etc/c.py": {"m": "1.2.0"}})


class ReleaseKey(unittest.TestCase):
    def modules(self, d, text):
        (Path(d) / "release.public").write_text(text + "\n", encoding="utf-8")
        return [{"id": "u", "_dir": Path(d), "files": {"/usr/local/lib/u/release.public": {"source": "release.public"}}}]

    def test_a_release_is_only_made_with_the_key_the_printers_will_check(self):
        secret = bytes(range(32))
        with tempfile.TemporaryDirectory() as d:
            release.check_release_key(self.modules(d, ed25519.public_key(secret).hex()), secret)
            for wrong in ("00" * 32, ed25519.public_key(bytes(32)).hex()):
                with self.assertRaises(release.ReleaseError):
                    release.check_release_key(self.modules(d, wrong), secret)


class Originals(unittest.TestCase):
    def test_only_edited_code_files_name_their_qidi_original(self):
        mods = [{"id": "code", "files": {"/home/qidi/klipper/a.py": {"edits": edits("x")}}},
                {"id": "config", "files": {"/home/qidi/printer_data/config/a.cfg": {"base": "printer", "edits": edits("x")}}},
                {"id": "own", "files": {"/usr/local/lib/b.py": {"source": "b.py"}}},
                {"id": "binary", "files": {"/home/qidi/bin": {"byte_edits": [[0, "aa", "bb"]]}}}]
        index = {p: {"sha256": "s:" + p} for m in mods for p in m["files"]}
        self.assertEqual(release.originals(mods, index), {"/home/qidi/klipper/a.py": "s:/home/qidi/klipper/a.py"})

    def test_a_file_that_is_ours_as_a_whole_and_also_text_edited_is_refused(self):
        mods = [{"id": "own", "files": {"/usr/local/lib/b.py": {"source": "b.py"}}},
                {"id": "edit", "files": {"/usr/local/lib/b.py": {"edits": edits("x")}}}]
        with self.assertRaises(release.ReleaseError):
            release.originals(mods, {})


class DroppedEdits(unittest.TestCase):
    def test_edits_a_module_no_longer_makes_in_a_code_file_are_listed_to_be_taken_out(self):
        mods = [module("new")]  # module "m" still edits /etc/a.py
        found = {("m", "/etc/a.py"): [edits("old")], ("gone", "/etc/a.py"): [edits("a"), edits("a"), edits("b")],
                 ("gone", "/etc/other.py"): [edits("c")]}
        self.assertEqual(release.dropped_edits(mods, found, {"/etc/a.py": "sha"}),
                         [{"id": "gone", "path": "/etc/a.py", "versions": [edits("a"), edits("b")]}])


class LockCheck(unittest.TestCase):
    def test_a_release_whose_files_the_lock_does_not_record_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d) / "LOCK.json"
            files = {"/etc/a.py": b"new", "/etc/b.py": b"same"}
            lock.write_text(json.dumps({p: release.sha256(data) for p, data in files.items()}), encoding="utf-8")
            release.check_lock(files, lock)  # recorded: fine
            lock.write_text(json.dumps({"/etc/a.py": release.sha256(b"old"), "/etc/b.py": release.sha256(b"same")}),
                            encoding="utf-8")
            with self.assertRaisesRegex(release.ReleaseError, "/etc/a.py.*--update-lock"):
                release.check_lock(files, lock)
            with self.assertRaisesRegex(release.ReleaseError, "--update-lock"):
                release.check_lock(files, Path(d) / "missing.json")


class VersionFiles(unittest.TestCase):
    def test_a_module_with_another_version_file_stops_the_release(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "files").mkdir()
            (Path(d) / "files" / "VERSION").write_text("1.2.3\n", encoding="utf-8")
            mod = {"id": "m", "_dir": Path(d), "files": {"/usr/local/lib/x/VERSION": {"source": "files/VERSION"}}}
            release.check_version_files([mod], "1.2.3")
            with self.assertRaises(release.ReleaseError):
                release.check_version_files([mod], "1.2.4")


if __name__ == "__main__":
    unittest.main()
