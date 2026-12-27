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
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ed25519  # noqa: E402
import firmware  # noqa: E402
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


class RetiredModules(unittest.TestCase):
    """A module that left the project and is listed in install.RETIRED goes off the printers from Fluidd too, when the
    updater in the release before can do it; any other removed module still needs the PC installer."""
    GONE = {"x": {"id": "x", "files": {"/usr/local/lib/q2-x/x.py": {"source": "x"}}}}

    def test_a_retired_module_is_no_reason_for_the_computer(self):
        self.assertEqual(release.computer_changes([], self.GONE, retired={"x"}), [])

    def test_a_removed_module_that_is_not_listed_still_needs_the_computer(self):
        found = release.computer_changes([], self.GONE)
        self.assertEqual(len(found), 1)
        self.assertIn("x: the module was removed", found[0])

    def test_an_updater_that_cannot_take_it_off_asks_for_a_release_without_removals_first(self):
        found = release.computer_changes([], self.GONE, retired={"x"}, can_remove=False)
        self.assertEqual(len(found), 1)
        self.assertIn("cannot take retired modules off", found[0])

    def test_the_manifest_carries_the_retired_modules(self):
        entry = {"id": "x", "since": "1.0.1", "service": None, "folder": "/usr/local/lib/q2-x",
                 "files": ["/usr/local/lib/q2-x/x.py"]}
        manifest = release.make_manifest("1.0.1", "01.01.03.04", {}, {}, [], {}, {}, "z.zip", b"z", retired=[entry])
        self.assertEqual(manifest["retired"], [entry])
        self.assertEqual(release.make_manifest("1.0.1", "01.01.03.04", {}, {}, [], {}, {}, "z.zip", b"z")["retired"], [])


class Names(unittest.TestCase):
    def test_a_release_is_made_under_the_names_the_printers_from_1_5_0_on_look_for(self):
        """Not the names up to 1.4.6: that updater would install only a part of 1.5.0 (68 of 73 modules, tried on a PC
        5.12.2026). Under other names it finds nothing, changes nothing and its notice asks for the computer. The same
        names are published by the pretend releases of test_self_update.py and test_update_notice.py."""
        self.assertEqual(release.asset_names("1.5.0"), {"zip": "q2-update2-1.5.0.zip",
                                                        "manifest": "q2-update2-1.5.0.manifest.json",
                                                        "sig": "q2-update2-1.5.0.manifest.json.sig"})


class StandardSince(unittest.TestCase):
    """A printer must see which modules a release adds to every install: it cannot add them and installs nothing then."""

    def test_the_first_release_that_had_a_module_in_every_install(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            git(repo, "init", "-q")
            for tag, mods in (("v1.0.0", {"a": {}, "b": {"default": False}}), ("v1.1.0", {"a": {}, "b": {}, "c": {}})):
                for mid, extra in mods.items():
                    folder = repo / "modules" / mid
                    folder.mkdir(parents=True, exist_ok=True)
                    (folder / "module.json").write_text(json.dumps(dict({"id": mid}, **extra)), encoding="utf-8")
                git(repo, "add", "-A")
                git(repo, "commit", "-qm", tag)
                git(repo, "tag", tag)
            now = [{"id": "a"}, {"id": "b"}, {"id": "c"}, {"id": "d"}, {"id": "choice", "default": False}]
            self.assertEqual(release.standard_since(now, "1.2.0", repo),
                             {"a": "1.0.0", "b": "1.1.0", "c": "1.1.0", "d": "1.2.0"})

    def test_the_manifest_carries_it_and_the_releases_for_the_computer(self):
        plain = release.make_manifest("1.2.3", "f", {}, {}, [], {}, {}, "z", b"")
        self.assertEqual((plain["added"], plain["needs_pc"]), ({}, {}))
        marked = release.make_manifest("1.2.3", "f", {}, {}, [], {}, {}, "z", b"", added={"a": "1.2.3"},
                                       needs_pc={"1.2.0": "why"})
        self.assertEqual((marked["added"], marked["needs_pc"]), ({"a": "1.2.3"}, {"1.2.0": "why"}))

    def test_a_repository_without_release_tags_is_refused(self):
        """A shallow clone: every module would look new, and printers that left one out would be turned away."""
        with tempfile.TemporaryDirectory() as d:
            git(Path(d), "init", "-q")
            with self.assertRaisesRegex(release.ReleaseError, "tag"):
                release.standard_since([{"id": "a"}], "1.2.0", Path(d))


SCREEN = {"/home/qidi/bin": {"generator": "screen", "result_sha256": "aa"}}
BEFORE = {
    "base": {"files": SCREEN},
    "act": {"actions": [["systemctl", "enable", "x"]]},
    "gen": {"generate": "mac"},
    "own": {"files": {"/usr/local/lib/a.py": {"source": "a.py"}, "/usr/local/lib/b.py": {"source": "b.py"}}},
    "code": {"files": {"/home/qidi/a.py": {"edits": edits("x")}}},
    "conf": {"files": {"/home/qidi/a.cfg": {"base": "printer", "edits": edits("x")}}},
    "bytes": {"files": {"/home/qidi/prog": {"byte_edits": [[0, "aa", "bb"], [4, "cc", "dd"]]}}},
}


class ForTheComputer(unittest.TestCase):
    """What the printer cannot see for itself must be written down in modules/NEEDS-PC.json, for good."""

    def setUp(self):  # CI has no QIDI package: no stock files here
        patched = mock.patch.object(firmware, "load_index", lambda: {"files": {}})
        patched.start()
        self.addCleanup(patched.stop)

    def repo(self, d, tag="v1.5.0", listed=None, updater="if install.printer_can_add(module, stock):\n"):
        repo = Path(d)
        git(repo, "init", "-q")
        if updater:
            files = repo / "modules" / "self-update" / "files"
            files.mkdir(parents=True)
            (files / "q2_update.py").write_text(updater, encoding="utf-8")
        for mid, spec in BEFORE.items():
            folder = repo / "modules" / mid
            folder.mkdir(parents=True)
            (folder / "module.json").write_text(json.dumps(dict(spec, id=mid)), encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", tag)
        git(repo, "tag", tag)
        self.listing(repo, listed or {})
        return repo

    def listing(self, repo, content):
        (repo / "modules" / "NEEDS-PC.json").write_text(json.dumps(content), encoding="utf-8")

    def now(self, **changed):
        mods = {mid: dict(json.loads(json.dumps(spec)), id=mid) for mid, spec in BEFORE.items()}
        for mid, spec in changed.items():
            if spec is None:
                del mods[mid]
            else:
                mods[mid].update(spec)
        return list(mods.values())

    def test_changes_the_printer_cannot_make_stop_the_release_until_they_are_listed(self):
        cases = {"base": {"files": {"/home/qidi/bin": {"generator": "screen", "result_sha256": "bb"}}},
                 "act": {"actions": [["systemctl", "disable", "x"]]},
                 "gen": {"generate": "dns"},
                 "own": {"files": {"/usr/local/lib/a.py": {"source": "a.py"}}},
                 "conf": {"files": {}}}
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d)
            for mid, spec in list(cases.items()) + [("act", None)]:
                with self.subTest(mid, removed=spec is None):
                    with self.assertRaisesRegex(release.ReleaseError, "(?s)%s.*NEEDS-PC.json" % mid):
                        release.needs_pc(self.now(**{mid: spec}), "1.5.1", repo)
                    self.listing(repo, {"1.5.1": "why"})
                    self.assertEqual(release.needs_pc(self.now(**{mid: spec}), "1.5.1", repo), {"1.5.1": "why"})
                    self.listing(repo, {})

    def test_what_the_printer_would_pass_over_in_silence_needs_an_entry_too(self):
        """Second review, 6.12.2026: each of these was installed from Fluidd, or skipped, without a word."""
        conf, own = BEFORE["conf"]["files"], BEFORE["own"]["files"]
        cases = {
            # the last module to edit one of QIDI's code files stops: nobody takes the old change out
            "code": {"files": {}},
            # the printer never writes bytes: any change of them, here one taken back
            "bytes": {"files": {"/home/qidi/prog": {"byte_edits": [[0, "aa", "bb"]]}}},
            # its first file of its own would make an installed module look absent
            "conf": {"files": dict(conf, **{"/usr/local/lib/first.py": {"source": "first.py"}})},
            # a generated file makes the printer pass over the whole module
            "own": {"files": dict(own, **{"/usr/local/lib/gen": {"generator": "screen", "result_sha256": "cc"}})},
        }
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d)
            for mid, spec in cases.items():
                with self.subTest(mid):
                    with self.assertRaisesRegex(release.ReleaseError, "(?s)%s: .*NEEDS-PC.json" % mid):
                        release.needs_pc(self.now(**{mid: spec}), "1.5.1", repo)

    def test_a_new_module_right_after_an_updater_that_adds_none_needs_an_entry(self):
        """Printers with 1.5.3 would be offered Install and then refuse: the new updater goes out first, alone."""
        new = [{"id": "new", "files": {"/usr/local/lib/new.py": {"source": "n.py"}}}]
        for updater in (None, "# it cannot add modules\n"):
            with self.subTest(updater), tempfile.TemporaryDirectory() as d:
                repo = self.repo(d, updater=updater)
                with self.assertRaisesRegex(release.ReleaseError, "(?s)new: .*without new modules first.*NEEDS-PC.json"):
                    release.needs_pc(self.now() + new, "1.5.1", repo)
                self.assertEqual(release.needs_pc(self.now(), "1.5.1", repo), {})  # the updater alone

    def test_a_new_module_the_printer_cannot_add_needs_an_entry(self):
        add = {"/usr/local/lib/new.py": {"source": "n.py"}}
        cases = {"a question": {"files": add, "question": "?"}, "no files": {"actions": [["x"]]},
                 "an action": {"files": add, "actions": [["fluidd-card", "x"]]},
                 "bytes": {"files": {"/home/qidi/prog": {"byte_edits": [[0, "aa", "bb"]]}}}}
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d)
            for name, spec in cases.items():
                with self.subTest(name):
                    with self.assertRaisesRegex(release.ReleaseError, "(?s)new: .*NEEDS-PC.json"):
                        release.needs_pc(self.now() + [dict(spec, id="new")], "1.5.1", repo)
            left_out = dict(cases["a question"], id="new", default=False)
            self.assertEqual(release.needs_pc(self.now() + [left_out], "1.5.1", repo), {})

    def test_without_the_tag_of_an_earlier_release_nothing_is_compared_so_none_is_made(self):
        """gh release create makes the tag on GitHub only: without git fetch --tags 1.5.1 would go out unchecked."""
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d, tag="v1.4.6")
            with self.assertRaisesRegex(release.ReleaseError, "git fetch --tags"):
                release.needs_pc(self.now(), "1.5.1", repo)

    def test_changes_the_printer_makes_or_sees_itself_need_no_entry(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d)
            same = self.now(code={"files": {}},  # another module still edits the file, so the printer takes it out
                            act={"short": "other words"},
                            own={"files": dict(BEFORE["own"]["files"], **{"/usr/local/lib/c.py": {"source": "c.py"}})})
            more = [{"id": "new", "files": {"/usr/local/lib/new.py": {"source": "n.py"}}}, {"id": "heir", "files": {"/home/qidi/a.py": {"edits": edits("y")}}}]
            self.assertEqual(release.needs_pc(same + more, "1.5.1", repo), {})

    def test_every_listed_release_up_to_this_one_travels_with_it(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d, listed={"1.5.1": "one", "1.5.3": "three", "1.6.0": "later"})
            self.assertEqual(release.needs_pc(self.now(), "1.5.4", repo), {"1.5.1": "one", "1.5.3": "three"})

    def test_there_is_nothing_to_compare_with_before_1_5_0(self):
        """Printers older than 1.5.0 do not read these releases at all: they come to 1.5.0 or later from the PC."""
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d, tag="v1.4.6")
            self.assertEqual(release.needs_pc(self.now(act=None), "1.5.0", repo), {})

    def test_a_missing_or_odd_list_stops_the_release(self):
        with tempfile.TemporaryDirectory() as d:
            repo = self.repo(d)
            for content in ({"1.5": "why"}, {"1.5.1": ""}, ["1.5.1"]):
                self.listing(repo, content)
                with self.assertRaisesRegex(release.ReleaseError, "NEEDS-PC.json"):
                    release.needs_pc(self.now(), "1.5.1", repo)
            (repo / "modules" / "NEEDS-PC.json").unlink()
            with self.assertRaisesRegex(release.ReleaseError, "NEEDS-PC.json"):
                release.needs_pc(self.now(), "1.5.1", repo)

    def test_the_projects_own_list_is_there_and_readable(self):
        self.assertIsInstance(release.listed_for_pc(release.REPO), dict)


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


class KeptOut(unittest.TestCase):
    """Downloaded files whose author allows own use only never travel in a release (Automm3AdaptivePA)."""

    THEIRS, OURS = "/p/theirs.py", "/p/ours.py"

    def modules(self, folder, sha="aa"):
        folder = Path(folder) / "modules" / "x"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sources.json").write_text(json.dumps([{"target": self.THEIRS, "sha256": sha}]), encoding="utf-8")
        data = {"id": "x", "files": {}, "sources": "sources.json", "no_redistribution": True}
        (folder / "module.json").write_text(json.dumps(data), encoding="utf-8")
        return [dict(data, _dir=folder)]

    def test_every_module_that_forbids_redistribution_is_marked(self):
        import build
        mods = build.load_modules()
        saying = {m["id"] for m in mods if "no redistribution" in m.get("note", "")}
        self.assertEqual(saying, {m["id"] for m in mods if m.get("no_redistribution")})
        self.assertIn("automm3-calibration", saying)
        self.assertEqual(len(release.kept_out(mods)), 10)

    def test_the_zip_leaves_them_out_and_the_manifest_still_names_them(self):
        import build
        with tempfile.TemporaryDirectory() as d:
            files = {self.THEIRS: b"theirs", self.OURS: b"ours"}
            owners = {self.THEIRS: ["x"], self.OURS: ["x"]}
            patches = [mock.patch.object(build, "load_modules", return_value=self.modules(d)),
                       mock.patch.object(build, "build", return_value=(files, owners)),
                       mock.patch.object(firmware, "load_index", return_value={"files": {}}),
                       mock.patch.object(release, "with_released_edits", side_effect=lambda mods, **kw: mods)]
            patches += [mock.patch.object(release, name, return_value={}) for name in
                        ("check_version_files", "check_release_key", "needs_pc", "check_lock", "released_edits",
                         "first_releases", "standard_since")]
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            out = Path(d) / "out"
            manifest = release.make(bytes(range(32)), out, "9.9.9")
            with zipfile.ZipFile(out / release.asset_names("9.9.9")["zip"]) as z:
                self.assertEqual(z.namelist(), ["files/p/ours.py"])
            self.assertEqual(sorted(manifest["files"]), [self.OURS, self.THEIRS])

    def test_a_changed_pin_of_them_needs_the_computer(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            git(repo, "init", "-q")
            self.modules(d)
            (repo / "modules" / "NEEDS-PC.json").write_text("{}", encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "1.5.11")
            git(repo, "tag", "v1.5.11")
            self.assertEqual(release.needs_pc(self.modules(d), "1.5.12", repo), {})
            with self.assertRaises(release.ReleaseError) as caught:
                release.needs_pc(self.modules(d, sha="bb"), "1.5.12", repo)
            self.assertIn("downloaded files changed", str(caught.exception))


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
