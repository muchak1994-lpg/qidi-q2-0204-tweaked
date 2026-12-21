#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""self-update: the whole update against a folder that stands for the printer and a fake GitHub.
Run:  python tests/test_self_update.py"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import ed25519  # noqa: E402
import firmware  # noqa: E402
import install  # noqa: E402
import local_printer  # noqa: E402
import release  # noqa: E402

MOD = ROOT / "modules" / "self-update"
spec = importlib.util.spec_from_file_location("q2_update", MOD / "files" / "q2_update.py")
q2u = importlib.util.module_from_spec(spec)
spec.loader.exec_module(q2u)

PREFIX = "https://github.com/test/proj/releases/download/"
API = "https://api.example/latest"
SECRET = bytes(range(1, 33))
PUBLIC = ed25519.public_key(SECRET)
LIB = "/usr/local/lib/q2-update"
VER = LIB + "/VERSION"
THING = "/usr/local/lib/q2-thing/thing.py"
OTHER = "/usr/local/lib/q2-other/other.py"
EXTRA = "/usr/local/lib/q2-b/b.py"
CFG = "/home/qidi/printer_data/config/gcode_macro.cfg"
CODE = "/home/qidi/klipper/klippy/extras/code.py"
SCREEN = "/home/qidi/QIDI_Client/bin/qidiclient"
LIBFILE = "/usr/local/bin/algo_app/_internal/lib.so"

CFG_ORIGINAL = "[gcode_macro A]\ngcode:\n  G1 X1\n"
CODE_ORIGINAL = "def a():\n    return 1\n\n\ndef b():\n    return 2\n"
A_OLD = [["    return 1\n", "    return 10  # a old\n"]]
A_NEW = [["    return 1\n", "    return 11  # a new\n"]]
B = [["    return 2\n", "    return 22  # b\n"]]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def edit(text):
    return [["  G1 X1\n", "  G1 X1\n  M117 %s\n" % text]]


def edited(original, *edits):
    for group in edits:
        for old, new in group:
            original = original.replace(old, new)
    return original.encode()


def modules():
    """The module definitions of the newer release (previous: what the installed release did)."""
    return [
        {"id": "self-update", "files": {VER: {"source": "files/VERSION"}}, "restart": ["klipper"]},
        {"id": "thing", "files": {THING: {"source": "x"}}, "restart": ["klipper"]},
        {"id": "other", "files": {OTHER: {"source": "x"}}, "restart": ["moonraker"]},
        {"id": "macro", "files": {CFG: {"base": "printer", "edits": edit("new"), "previous": [edit("old")]}}},
        {"id": "codea", "files": {CODE: {"edits": A_NEW, "previous": [A_OLD]}}, "restart": ["klipper"]},
        {"id": "codeb", "files": {CODE: {"edits": B}, EXTRA: {"source": "x"}}},
        {"id": "screen", "files": {SCREEN: {"byte_edits": [[5, "aa", "bb"]]}}},
        {"id": "libs", "files": {}, "sources": "sources.json", "restart": ["algo_app"]},
    ]


OWNERS = {VER: ["self-update"], THING: ["thing"], OTHER: ["other"], EXTRA: ["codeb"], LIBFILE: ["libs"]}


def shipped(version, thing="thing 2", lib="lib 2"):
    return {VER: (version + "\n").encode(), THING: ("print('%s')\n" % thing).encode(),
            OTHER: b"print('other 1')\n", EXTRA: b"print('b 1')\n", LIBFILE: lib.encode()}


class World:
    """The printer folder, the network, what the printer is doing and the commands that were run."""

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.root = self.tmp / "printer"
        self.state_dir = self.tmp / "state"
        self.state_dir.mkdir()
        self.commands = []
        self.written = []
        self.said = []
        self.downloads = []
        self.klipper_ready = True
        self.broken = False  # Klipper in its error state, as Moonraker reports it: no status of the printer then
        self.silent = False  # Moonraker does not answer at all
        self.units = []  # what systemd says about services: "name|present|enabled|active"
        self.print_state = "standby"
        self.heater = 0
        self.free = 10 ** 10
        self.during_download = None
        self.after_restart = None
        self.p = local_printer.LocalPrinter(root=str(self.root), runner=self._run)
        self.p.http_json = self._http_json
        real_install = self.p.install

        def recording(data, path, owner, group, mode):
            real_install(data, path, owner, group, mode)
            self.written.append(path)
        self.p.install = recording
        self.net = {}
        self.old = {VER: b"1.0.0\n", THING: b"print('thing 1')\n", OTHER: b"print('other 1')\n",
                    EXTRA: b"print('b 1')\n", LIBFILE: b"lib 1", CFG: edited(CFG_ORIGINAL, edit("old")),
                    CODE: edited(CODE_ORIGINAL, A_OLD, B), SCREEN: bytes.fromhex("0000000000bb0000")}
        for path, data in self.old.items():
            self.put(path, data)
        self.history = {p: [sha(d)] for p, d in self.old.items() if p in OWNERS}

    def _run(self, command):
        self.commands.append(command)
        if "systemctl restart" in command and self.after_restart:
            self.after_restart()
        if command.startswith("for u in "):
            return "".join(line + "\n" for line in self.units).encode()
        return b""

    def _http_json(self, path):
        if self.silent:
            raise install.InstallError("Moonraker does not answer")
        if self.broken:
            return {"result": {"state": "error"}} if path == "/printer/info" else {"error": {"code": 503}}
        if path == "/printer/info":
            return {"result": {"state": "ready" if self.klipper_ready else "startup"}}
        if path.startswith("/printer/objects/query"):
            return {"result": {"status": {"print_stats": {"state": self.print_state},
                                          "extruder": {"target": self.heater}, "heater_bed": {"target": 0},
                                          "idle_timeout": {"state": "Ready"}, "virtual_sdcard": {"is_active": False},
                                          "multi_color_controller": {}, "heaters": {"available_heaters": []}}}}
        raise AssertionError(path)

    def put(self, path, data):
        real = self.root / path.lstrip("/")
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_bytes(data)

    def get(self, path):
        return (self.root / path.lstrip("/")).read_bytes()

    def restarts(self):
        return [c.split()[-1].replace(".service", "") for c in self.commands if "systemctl restart" in c]

    def publish(self, version="1.0.1", mods=None, files=None, firmware_version=None, secret=SECRET, tamper_zip=False,
                bad_url=False, dropped=None, since=None, originals=None, stock=None, added=None, needs_pc=None,
                retired=None):
        files = files if files is not None else shipped(version)
        zipped = release.make_zip(files)
        code = dict({CODE: sha(CODE_ORIGINAL.encode())}, **(originals or {}))
        manifest = release.make_manifest(
            version, firmware_version or firmware.VERSION, files, OWNERS, mods or modules(), self.history,
            {p: {"sha256": s} for p, s in (stock or {}).items()},
            "q2-update2-%s.zip" % version, zipped, originals=code, dropped=dropped, since=since, added=added, needs_pc=needs_pc,
            retired=retired)
        body = release.manifest_bytes(manifest)
        base = (PREFIX if not bad_url else "https://evil.example/") + "v%s/" % version
        names = {"manifest": "q2-update2-%s.manifest.json" % version, "sig": "q2-update2-%s.manifest.json.sig" % version,
                 "zip": "q2-update2-%s.zip" % version}
        self.net = {API: json.dumps({"tag_name": "v" + version, "draft": False, "prerelease": False, "assets": [
            {"name": n, "browser_download_url": base + n} for n in names.values()]}).encode(),
            PREFIX + "v%s/" % version + names["manifest"]: body,
            PREFIX + "v%s/" % version + names["sig"]: ed25519.sign(secret, body),
            PREFIX + "v%s/" % version + names["zip"]: (zipped[:-1] + bytes([zipped[-1] ^ 1])) if tamper_zip else zipped}
        for path, data in files.items():  # what the next release will know about this one
            self.history.setdefault(path, []).append(sha(data))

    def updater(self):
        def fetch(url, limit):
            assert not url.endswith(".zip"), "the zip must go to the disk, not through memory"
            if url not in self.net:
                err = OSError("no such address")
                err.code = 404
                raise err
            return self.net[url]

        def download(url, target, limit):
            data = self.net[url]
            if len(data) > limit:
                raise q2u.UpdateError("the download is larger than announced")
            Path(target).write_bytes(data)
            self.downloads.append(url)
            if self.during_download:
                self.during_download()
            return sha(data), len(data)
        return q2u.Updater(self.p, PUBLIC, fetch=fetch, download=download, say=self.said.append, state=self.state_dir,
                           lib=LIB, release_url=API, prefix=PREFIX, sleep=lambda s: None,
                           free_space=lambda path: self.free)

    def leftovers(self):
        """Everything under the state folder: a successful or undone update leaves nothing behind. The list of
        installed modules is meant to stay, so it is not counted."""
        return sorted(str(p.relative_to(self.state_dir)) for p in self.state_dir.rglob("*")
                      if p.is_file() and p.name != "modules.json")


    def module_list(self):
        """The list of installed modules as it is on the disk, None when there is none."""
        path = self.state_dir / "modules.json"
        return path.read_bytes() if path.is_file() else None


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.w = World(self.tmp.name)
        saved = install.check_printer
        install.check_printer = lambda p, require_idle=True: install.check_idle(p)  # no firmware file on the fake
        self.addCleanup(setattr, install, "check_printer", saved)
        self.addCleanup(setattr, install, "IDLE_WAIT", install.IDLE_WAIT)
        install.IDLE_WAIT = 0  # no waiting for a Klipper that does not answer
        self.w.publish()

    def run_update(self):
        return self.w.updater().run_update()

    def assert_unchanged(self, restarts=0):
        for path, data in self.w.old.items():
            self.assertEqual(self.w.get(path), data, path)
        self.assertEqual(len(self.w.restarts()), restarts, self.w.restarts())
        self.assertEqual(self.w.leftovers(), [])
        self.assertIsNone(self.w.module_list())  # only a finished update writes it

    def refuses(self, fragment=""):
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertIn(fragment, str(ctx.exception))
        self.assert_unchanged()


class RetiredFromFluidd(Case):
    """A module that left the project is taken off by the update from Fluidd (install.RETIRED, listed in the manifest)."""
    ENTRY = {"id": "other", "since": "1.0.1", "service": None, "folder": "/usr/local/lib/q2-other", "files": [OTHER]}

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, install, "RETIRED", install.RETIRED)
        files = shipped("1.0.1")
        del files[OTHER]
        self.w.publish(mods=[m for m in modules() if m["id"] != "other"], files=files, retired=[self.ENTRY])

    def test_its_file_goes_and_the_rest_of_the_update_is_done(self):
        text = self.run_update()
        self.assertRegex(text, r"^Tweaked 1\.0\.1 installed")
        self.assertFalse((self.w.root / OTHER.lstrip("/")).exists())
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")
        self.assertTrue([c for c in self.w.commands if "rmdir" in c and "q2-other" in c], self.w.commands)

    def test_a_file_the_owner_changed_stays(self):
        self.w.put(OTHER, b"print('my own version')\n")
        self.run_update()
        self.assertEqual(self.w.get(OTHER), b"print('my own version')\n")
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")

    def test_a_busy_printer_takes_nothing_off(self):
        self.w.print_state = "printing"
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertEqual(self.w.get(OTHER), b"print('other 1')\n")


class HappyPath(Case):
    def test_updates_what_is_installed_restarts_only_what_changed_and_leaves_nothing_behind(self):
        text = self.run_update()
        # all or nothing: after an installed release there is nothing left to do, so nothing else is said
        self.assertRegex(text, r"^Tweaked 1\.0\.1 installed: \d+ file\(s\) changed\.$")
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")
        self.assertEqual(self.w.get(LIBFILE), b"lib 2")
        self.assertEqual(self.w.get(VER), b"1.0.1\n")
        self.assertEqual(self.w.get(CFG), edited(CFG_ORIGINAL, edit("new")))
        self.assertEqual(self.w.get(CODE), edited(CODE_ORIGINAL, A_NEW, B))
        self.assertEqual(self.w.get(SCREEN), self.w.old[SCREEN])  # screen edits are only checked
        self.assertNotIn(OTHER, self.w.written)  # unchanged files are not written again
        self.assertEqual(sorted(self.w.restarts()), ["algo_app", "klipper"])
        self.assertEqual(self.w.leftovers(), [])

    def test_the_version_file_is_written_last(self):
        self.run_update()
        self.assertEqual(self.w.written[-1], VER)

    def test_what_goes_to_the_journal_is_whole_lines_and_names_the_printer(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.run_update()
        text = out.getvalue()
        self.assertIn("Backup on the printer (", text)
        self.assertNotIn("on the PC", text)
        self.assertNotIn("\r", text)  # a counting line showed in the journal as "blob data"
        self.assertRegex(text, re.compile(r"^Installing (\d+)/\1$", re.M))

    def test_only_the_files_that_change_are_read_from_the_zip(self):
        read = []
        real = zipfile.ZipFile.read

        def recording(zf, name, *a, **k):
            read.append(name)
            return real(zf, name, *a, **k)
        zipfile.ZipFile.read = recording
        self.addCleanup(setattr, zipfile.ZipFile, "read", real)
        self.run_update()
        self.assertEqual(sorted(read), sorted("files/" + p.lstrip("/") for p in (VER, THING, LIBFILE)))

    def test_a_second_update_to_the_same_release_is_a_no_op(self):
        self.run_update()
        del self.w.written[:], self.w.commands[:]
        self.assertIn("Already up to date", self.run_update())
        self.assertEqual((self.w.written, self.w.restarts()), ([], []))

    def test_a_module_that_is_not_installed_is_not_added(self):
        (self.w.root / LIBFILE.lstrip("/")).unlink()
        self.run_update()
        self.assertFalse((self.w.root / LIBFILE.lstrip("/")).exists())
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")

    def whole_refused(self, *modules):
        """The release cannot be installed completely: nothing changes, the zip is not even fetched, and the modules
        that stand in the way are named (the author, 5.12.2026: all or nothing)."""
        before, listed = {path: self.w.get(path) for path in self.w.old}, self.w.module_list()
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertEqual(self.w.module_list(), listed)
        text = str(ctx.exception)
        self.assertIn("nothing was changed", text)
        self.assertIn("installer on the PC", text)
        for module in modules:
            self.assertIn(module, text)
        self.assertEqual({path: self.w.get(path) for path in self.w.old}, before)
        self.assertEqual((self.w.written, self.w.restarts(), self.w.downloads, self.w.leftovers()), ([], [], [], []))
        return text

    def in_the_way(self, path, data, *modules):
        self.w.put(path, data)
        return self.whole_refused(*modules)

    def test_a_file_that_is_not_ours_stops_the_whole_update(self):
        self.in_the_way(OTHER, b"somebody else's\n", "other")

    def test_a_changed_library_file_stops_the_whole_update(self):
        self.in_the_way(LIBFILE, b"somebody else's", "libs")

    def test_a_screen_program_in_an_unknown_state_stops_the_whole_update(self):
        self.in_the_way(SCREEN, bytes.fromhex("0000000000cc0000"), "screen")

    def test_a_config_edit_that_was_changed_by_hand_stops_the_whole_update(self):
        self.in_the_way(CFG, CFG_ORIGINAL.replace("G1 X1", "G1 X2").encode(), "macro")

    def test_a_code_file_changed_by_hand_names_every_module_that_edits_it(self):
        self.in_the_way(CODE, self.w.old[CODE] + b"# by hand\n", "codea", "codeb")

    def test_a_module_sharing_a_code_file_with_a_blocked_module_is_named_too(self):
        self.in_the_way(EXTRA, b"somebody else's\n", "codea", "codeb")

    def fresh(self, first, **extra):
        """A module the printer does not have; `first` is the release from which it is part of every install."""
        path = "/usr/local/lib/q2-fresh/fresh.py"
        OWNERS[path] = ["fresh"]
        self.addCleanup(OWNERS.pop, path, None)
        mods = modules() + [dict({"id": "fresh", "files": {path: {"source": "x"}}}, **extra)]
        self.w.publish(mods=mods, files=dict(shipped("1.0.1"), **{path: b"print('new')\n"}), added={"fresh": first})
        return path

    def test_a_new_optional_module_or_one_left_out_before_stops_nothing(self):
        for first, extra in (("1.0.1", {"default": False}), ("1.0.0", {})):
            path = self.fresh(first, **extra)
            self.assertIn("installed", self.run_update())
            self.assertFalse((self.w.root / path.lstrip("/")).exists())
            self.setUp()

    def test_a_release_marked_for_the_computer_changes_nothing(self):
        self.w.publish(needs_pc={"1.0.1": "the screen program base changes"})
        self.assertIn("the screen program base changes", self.whole_refused())

    def test_a_computer_release_that_was_skipped_still_asks_for_the_computer(self):
        """1.0.1 needed the computer and was never installed: 1.0.2 must not slip past it (review, 5.12.2026)."""
        self.w.publish(version="1.0.2", needs_pc={"1.0.1": "a module was removed"})
        text = self.whole_refused()
        self.assertIn("1.0.2", text)
        self.assertIn("a module was removed", text)

    def test_a_computer_release_the_printer_already_has_stops_nothing(self):
        self.w.publish(version="1.0.2", needs_pc={"1.0.0": "installed from the PC long ago"})
        self.assertIn("1.0.2 installed", self.run_update())

    def absent(self, own=True, there=None, default=False):
        """A module whose configuration lines do not fit this printer; with `own` it also has a file of its own,
        which the printer has only when `there` is given."""
        path = "/usr/local/lib/q2-extra/extra.py"
        OWNERS[path] = ["extra"]
        self.addCleanup(OWNERS.pop, path, None)
        files = {CFG: {"base": "printer", "edits": [["[gcode_macro Z]\n", "[gcode_macro Z]\n# extra\n"]]}}
        shipped_files = shipped("1.0.1")
        if own:
            files[path] = {"source": "x"}
            shipped_files[path] = b"print('extra 2')\n"
        if there is not None:
            self.w.put(path, there)
            self.w.history[path] = [sha(b"print('extra 1')\n")]
        self.w.publish(mods=modules() + [{"id": "extra", "default": default, "files": files}], files=shipped_files,
                       added={"extra": "1.0.0"} if default else None)
        return path

    def test_a_module_that_is_not_there_stops_nothing_though_its_lines_do_not_fit(self):
        for default in (False, True):
            path = self.absent(default=default)
            self.assertIn("1.0.1 installed", self.run_update())
            self.assertFalse((self.w.root / path.lstrip("/")).exists())
            self.assertNotIn(b"# extra", self.w.get(CFG))
            self.setUp()

    def test_a_module_that_is_there_and_whose_lines_do_not_fit_stops_the_update(self):
        self.absent(there=b"print('extra 1')\n")
        self.whole_refused("extra")

    def test_a_module_with_somebody_elses_file_in_its_place_stops_the_update(self):
        self.absent(there=b"somebody else's\n")
        self.whole_refused("extra")

    def test_without_a_file_of_its_own_nothing_shows_a_module_is_absent_and_the_update_stops(self):
        self.absent(own=False)
        self.whole_refused("extra")

    def test_an_edit_a_module_no_longer_makes_is_taken_out_of_the_code_file(self):
        mods = modules()
        del mods[5]["files"][CODE]  # codeb stopped editing the code file
        self.w.publish(mods=mods, dropped=[{"id": "codeb", "path": CODE, "versions": [B]}])
        self.run_update()
        self.assertEqual(self.w.get(CODE), edited(CODE_ORIGINAL, A_NEW))

    def test_a_change_left_by_a_module_that_is_gone_keeps_that_file_for_the_pc(self):
        gone = [["def a():\n", "# gone\ndef a():\n"]]
        current = edited(CODE_ORIGINAL, A_OLD, B, gone)
        self.w.put(CODE, current)
        self.w.publish(dropped=[{"id": "gone", "path": CODE, "versions": [gone]}])
        self.whole_refused("codea")
        self.assertEqual(self.w.get(CODE), current)

    def new_change(self, first):
        """codea starts to change a second code file in this release; `first` is the release that file first came in."""
        second = "/home/qidi/klipper/klippy/extras/second.py"
        original = "x = 1\n"
        self.w.put(second, original.encode())
        mods = modules()
        mods[4]["files"][second] = {"edits": [["x = 1\n", "x = 2\n"]]}
        self.w.publish(mods=mods, originals={second: sha(original.encode())}, since={second: {"codea": first}})
        return second, original

    def test_a_change_that_is_new_in_this_release_is_applied_to_an_installed_module(self):
        second, _ = self.new_change("1.0.1")
        self.run_update()
        self.assertEqual(self.w.get(second), b"x = 2\n")
        self.assertEqual(self.w.get(CODE), edited(CODE_ORIGINAL, A_NEW, B))

    def test_a_change_an_installed_release_already_had_but_is_missing_stops_the_update(self):
        second, original = self.new_change("1.0.0")
        self.whole_refused("codea")
        self.assertEqual(self.w.get(second), original.encode())

    def test_a_change_that_moved_between_modules_counts_for_the_module_that_has_it_now(self):
        self.w.publish(dropped=[{"id": "gone", "path": CODE, "versions": [A_OLD]}])
        self.run_update()
        self.assertEqual(self.w.get(CODE), edited(CODE_ORIGINAL, A_NEW, B))

    def test_a_code_change_without_a_named_original_stops_the_update(self):
        second = "/home/qidi/klipper/klippy/extras/second.py"
        self.w.put(second, b"x = 1\n")
        mods = modules()
        mods[4]["files"][second] = {"edits": [["x = 1\n", "x = 2\n"]]}
        self.w.publish(mods=mods, since={second: {"codea": "1.0.1"}})
        self.whole_refused("codea")
        self.assertEqual(self.w.get(second), b"x = 1\n")

    def test_a_module_whose_files_are_qidis_originals_is_not_installed(self):
        self.w.put(LIBFILE, b"qidi's library")
        self.w.publish(stock={LIBFILE: sha(b"qidi's library")})
        text = self.run_update()
        self.assertEqual(self.w.get(LIBFILE), b"qidi's library")
        self.assertIn("installed", text)


FRESH = "/usr/local/lib/q2-fresh/fresh.py"
UNIT = "/etc/systemd/system/q2-fresh.service"
FRESH_LINE = [["gcode:\n", "description: fresh\ngcode:\n"]]


class NewModules(Case):
    """A module that joins every install with this release is added by the updater, when the printer can do all of
    it (owner, 19.12.2026). The screen program and what reads QIDI's own files stay with the PC installer."""

    whole_refused = HappyPath.whole_refused

    def publish_fresh(self, version="1.0.1", first="1.0.1", stock=None, **change):
        for path in (FRESH, UNIT):
            OWNERS[path] = ["fresh"]
            self.addCleanup(OWNERS.pop, path, None)
        module = {"id": "fresh",
                  "files": {FRESH: {"source": "x"}, UNIT: {"source": "x"},
                            CFG: {"base": "printer", "edits": FRESH_LINE}},
                  "actions": [["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", "q2-fresh.service"],
                              ["systemctl", "restart", "q2-fresh.service"]],
                  "restart": ["moonraker"]}
        module.update(change)
        self.w.units = ["q2-fresh.service|present|disabled|inactive"]  # what systemd says once the file is there
        files = dict(shipped(version), **{FRESH: b"print('new')\n", UNIT: b"[Service]\n"})
        self.w.publish(version=version, mods=modules() + [module], files=files, added={"fresh": first}, stock=stock)

    def listed(self):
        return json.loads((self.w.state_dir / "modules.json").read_text(encoding="utf-8"))

    def there(self, path):
        return (self.w.root / path.lstrip("/")).exists()

    def test_it_is_added_and_written_down(self):
        self.publish_fresh()
        text = self.run_update()
        self.assertIn("New in this release: fresh", text + "".join(self.w.said))
        self.assertEqual(self.w.get(FRESH), b"print('new')\n")
        self.assertEqual(self.w.get(UNIT), b"[Service]\n")
        self.assertIn(b"description: fresh", self.w.get(CFG))
        self.assertIn("systemctl enable --now q2-fresh.service", "\n".join(self.w.commands))
        self.assertIn("fresh", self.listed()["modules"])
        self.assertIn("thing", self.listed()["modules"])
        self.assertEqual(self.listed()["added"], ["fresh"])
        self.assertEqual(self.w.leftovers(), [])

    def test_the_next_release_keeps_it_among_the_added(self):
        self.publish_fresh()
        self.run_update()
        self.publish_fresh(version="1.0.2")
        self.assertIn("1.0.2 installed", self.run_update())
        self.assertEqual(self.listed()["added"], ["fresh"])

    def test_it_is_added_also_when_its_first_release_was_skipped(self):
        self.publish_fresh(version="1.0.2", first="1.0.1")
        self.run_update()
        self.assertTrue(self.there(FRESH))

    def pc_only(self, **change):
        self.publish_fresh(**change)
        self.whole_refused("fresh")
        self.assertFalse(self.there(FRESH))
        self.assertFalse((self.w.state_dir / "modules.json").exists())

    def test_a_question_needs_the_pc(self):
        self.pc_only(question="Which one?")

    def test_files_from_qidis_own_need_the_pc(self):
        self.pc_only(sources="sources.json")

    def test_a_fluidd_card_needs_the_pc(self):
        self.pc_only(actions=[["fluidd-card", "x"]])

    def test_removing_something_needs_the_pc(self):
        self.pc_only(actions=[["rm", "-f", "/tmp/x"]])

    def test_a_change_of_the_screen_program_needs_the_pc(self):
        self.pc_only(files={SCREEN: {"byte_edits": [[5, "bb", "cc"]]}})

    def test_a_module_without_files_needs_the_pc(self):
        self.w.publish(mods=modules() + [{"id": "switch-off", "actions": [["systemctl", "disable", "x"]]}],
                       added={"switch-off": "1.0.1"})
        self.whole_refused("switch-off")

    def test_an_own_file_over_one_of_qidis_needs_the_pc(self):
        self.w.put(FRESH, b"qidi's")
        self.publish_fresh(stock={FRESH: sha(b"qidi's")})
        self.whole_refused("fresh")
        self.assertEqual(self.w.get(FRESH), b"qidi's")

    def test_a_hand_made_file_in_its_place_stops_the_update(self):
        self.publish_fresh()
        self.w.put(FRESH, b"mine")
        self.whole_refused("fresh")
        self.assertEqual(self.w.get(FRESH), b"mine")

    def test_lines_that_do_not_fit_stop_the_update_before_the_download(self):
        self.publish_fresh(files={FRESH: {"source": "x"}, UNIT: {"source": "x"},
                                  CFG: {"base": "printer", "edits": [["[gcode_macro Z]\n", "# z\n"]]}})
        self.whole_refused("fresh")
        self.assertFalse(self.there(FRESH))

    def with_a_code_change(self):
        change = [["def b():\n", "# fresh\ndef b():\n"]]
        self.publish_fresh(files={FRESH: {"source": "x"}, UNIT: {"source": "x"}, CODE: {"edits": change}})
        return change

    def test_its_change_of_qidis_code_joins_the_changes_of_the_others(self):
        change = self.with_a_code_change()
        self.run_update()
        self.assertEqual(self.w.get(CODE), edited(CODE_ORIGINAL, A_NEW, B, change))
        self.assertEqual(self.listed()["added"], ["fresh"])

    def test_a_failed_update_takes_its_change_of_qidis_code_out_again(self):
        self.with_a_code_change()

        def fail():
            self.w.klipper_ready = False
            self.w.after_restart = None
        self.w.after_restart = fail
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertEqual(self.w.get(CODE), self.w.old[CODE])
        self.assertFalse(self.there(FRESH))

    def test_a_failed_update_takes_the_new_module_out_again(self):
        self.publish_fresh()

        def fail():
            self.w.klipper_ready = False
            self.w.after_restart = None
        self.w.after_restart = fail
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertFalse(self.there(FRESH))
        self.assertFalse(self.there(UNIT))
        self.assertEqual(self.w.get(CFG), self.w.old[CFG])
        ran = "\n".join(self.w.commands)
        self.assertIn("systemctl disable --now q2-fresh.service", ran)
        self.assertEqual(ran.count("systemctl restart q2-fresh.service"), 1)
        self.assertFalse((self.w.state_dir / "modules.json").exists())
        self.assertEqual(self.w.leftovers(), [])

    def test_an_update_waiting_for_a_restart_lists_it_only_when_it_is_done(self):
        self.publish_fresh()

        def print_started():
            self.w.print_state = "printing"
        real = self.w.p.install

        def install_then_print(data, path, owner, group, mode):
            real(data, path, owner, group, mode)
            if path == VER:
                print_started()
        self.w.p.install = install_then_print
        self.assertIn("the restart waits", self.run_update())
        self.assertFalse((self.w.state_dir / "modules.json").exists())
        self.w.print_state = "standby"
        self.w.p.install = real
        self.run_update()
        self.assertEqual(self.listed()["added"], ["fresh"])

    def test_a_damaged_list_is_written_again(self):
        (self.w.state_dir / "modules.json").write_text("{", encoding="utf-8")
        self.publish_fresh()
        self.run_update()
        self.assertEqual(self.listed()["added"], ["fresh"])


class Refusals(Case):
    def test_wrong_signature(self):
        self.w.publish(secret=bytes(range(2, 34)))
        self.refuses("signature")

    def test_tampered_manifest(self):
        for url in list(self.w.net):
            if url.endswith(".manifest.json"):
                self.w.net[url] = self.w.net[url].replace(b"1.0.1", b"9.9.9")
        self.refuses("signature")

    def test_tampered_zip(self):
        self.w.publish(tamper_zip=True)
        self.refuses("not the one the manifest names")

    def test_asset_from_another_address(self):
        self.w.publish(bad_url=True)
        self.refuses("not from this project")

    def test_incomplete_release(self):
        net = json.loads(self.w.net[API])
        net["assets"] = net["assets"][:2]
        self.w.net[API] = json.dumps(net).encode()
        self.refuses("no complete update bundle")

    def test_a_release_under_the_names_of_the_releases_up_to_1_4_6_is_not_taken(self):
        net = json.loads(self.w.net[API])
        for asset in net["assets"]:
            asset["name"] = asset["name"].replace("q2-update2-", "q2-update-")
        self.w.net[API] = json.dumps(net).encode()
        self.refuses("no complete update bundle")

    def test_other_firmware(self):
        self.w.publish(firmware_version="01.01.09.99")
        self.refuses("update the printer first")

    def test_a_printing_printer(self):
        self.w.print_state = "printing"
        self.refuses("printing")
        self.assertEqual(self.w.downloads, [])

    def test_a_heating_printer(self):
        self.w.heater = 200
        self.refuses("heater")

    def test_placeholder_key_refuses_everything(self):
        up = self.w.updater()
        up.public = bytes(32)
        with self.assertRaises(q2u.UpdateError) as ctx:
            up.run_update()
        self.assertIn("release key", str(ctx.exception))
        self.assert_unchanged()

    def test_an_update_that_could_not_update_itself_changes_nothing(self):
        own = LIB + "/q2_update.py"
        mods = modules()
        mods[0]["files"][own] = {"source": "files/q2_update.py"}
        OWNERS[own] = ["self-update"]
        self.addCleanup(OWNERS.pop, own)
        self.w.put(own, b"somebody else's updater")
        self.w.old[own] = b"somebody else's updater"
        self.w.publish(mods=mods, files=dict(shipped("1.0.1"), **{own: b"print('updater 2')\n"}))
        self.refuses("cannot update itself")

    def test_no_release_yet(self):
        self.w.net = {}
        self.assertIn("No newer release", self.run_update())

    def test_installed_version_unknown(self):
        (self.w.root / VER.lstrip("/")).unlink()
        del self.w.old[VER]
        self.refuses("not known")

    def test_odd_module_name_in_a_signed_manifest(self):
        self.w.publish(mods=[{"id": "../evil", "files": {}}])
        self.refuses("odd module name")

    def test_odd_file_name_in_a_signed_manifest(self):
        files = dict(shipped("1.0.1"), **{"/etc/../root/x": b"x"})
        OWNERS["/etc/../root/x"] = ["thing"]
        self.addCleanup(OWNERS.pop, "/etc/../root/x")
        self.w.publish(files=files)
        self.refuses("odd file name")

    def test_more_new_data_than_the_printer_may_hold_in_memory(self):
        up = self.w.updater()
        up.max_changed = 10
        with self.assertRaises(q2u.UpdateError) as ctx:
            up.run_update()
        self.assertIn("installer on the PC", str(ctx.exception))
        self.assert_unchanged()

    def test_not_enough_free_space(self):
        self.w.free = 1000
        self.refuses("free space")
        self.assertEqual(self.w.downloads, [])


class Busy(Case):
    def start_print(self):
        self.w.print_state = "printing"

    def test_a_print_started_during_the_download_changes_nothing(self):
        self.w.during_download = self.start_print
        self.refuses("busy")

    def test_a_print_during_a_later_download_never_brings_back_an_earlier_version(self):
        self.run_update()
        installed = {p: self.w.get(p) for p in self.w.old}
        self.w.publish("1.0.2", files=shipped("1.0.2", thing="thing 3"))
        del self.w.commands[:]
        self.w.during_download = self.start_print
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertEqual({p: self.w.get(p) for p in self.w.old}, installed)
        self.assertEqual(self.w.restarts(), [])
        self.assertEqual(self.w.leftovers(), [])

    def test_a_print_started_after_the_files_are_written_keeps_them_and_restarts_later(self):
        real = self.w.p.install

        def then_print(data, path, owner, group, mode):
            real(data, path, owner, group, mode)
            if path == VER:
                self.start_print()
        self.w.p.install = then_print
        text = self.run_update()
        self.assertIn("restart waits", text)
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")
        self.assertEqual(self.w.restarts(), [])
        with self.assertRaises(q2u.UpdateError):  # still printing: still nothing restarts
            self.run_update()
        self.assertEqual(self.w.restarts(), [])
        self.w.print_state = "standby"
        text = self.run_update()
        self.assertEqual(sorted(self.w.restarts()), ["algo_app", "klipper"])
        self.assertIn("restarted", text.lower())
        self.assertEqual(self.w.leftovers(), [])


class Failure(Case):
    def fail_on_write(self, number):
        real = self.w.p.install
        calls = []

        def flaky(data, path, owner, group, mode):
            calls.append(path)
            if len(calls) == number:
                raise install.InstallError("disk full")
            real(data, path, owner, group, mode)
        self.w.p.install = flaky

    def test_klipper_that_does_not_come_back_puts_everything_back_and_restarts_again(self):
        self.w.klipper_ready = False
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertIn("undone", str(ctx.exception))
        self.assertGreaterEqual(self.w.restarts().count("klipper"), 2)
        self.assert_unchanged(restarts=len(self.w.restarts()))

    def test_a_write_that_fails_in_the_middle_puts_back_what_was_written(self):
        self.fail_on_write(3)
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertNotIn("moonraker", self.w.restarts())
        self.assert_unchanged(restarts=len(self.w.restarts()))

    def test_a_failure_restores_this_run_only_never_an_older_one(self):
        self.run_update()
        installed = {p: self.w.get(p) for p in self.w.old}
        self.w.publish("1.0.2", files=shipped("1.0.2", thing="thing 3"))
        self.fail_on_write(2)
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertEqual({p: self.w.get(p) for p in self.w.old}, installed)

    def test_after_an_undo_only_restarts_run_again_not_settings(self):
        mods = modules()
        mods[1]["actions"] = [["systemctl", "enable", "--now", "q2-thing.service"],
                              ["systemctl", "restart", "q2-thing.service"]]
        self.w.units = ["q2-thing.service|present|disabled|inactive"]
        self.w.publish(mods=mods)
        self.w.klipper_ready = False
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        ran = [c for c in self.w.commands if c.startswith("systemctl ")]
        self.assertEqual(ran.count("systemctl enable --now q2-thing.service"), 1, ran)
        self.assertIn("systemctl disable --now q2-thing.service", ran)
        self.assertEqual(ran.count("systemctl restart q2-thing.service"), 2, ran)
        for path, data in self.w.old.items():
            self.assertEqual(self.w.get(path), data, path)
        self.assertEqual(self.w.leftovers(), [])

    def test_a_file_new_in_this_release_is_added_and_an_undo_removes_it(self):
        extra = "/usr/local/lib/q2-thing/new.py"
        mods = modules()
        mods[1]["files"][extra] = {"source": "x"}
        OWNERS[extra] = ["thing"]
        self.addCleanup(OWNERS.pop, extra)
        self.w.publish(mods=mods, files=dict(shipped("1.0.1"), **{extra: b"print('new')\n"}))
        self.w.klipper_ready = False
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertFalse((self.w.root / extra.lstrip("/")).exists())
        self.w.klipper_ready = True
        self.run_update()
        self.assertEqual(self.w.get(extra), b"print('new')\n")

    def test_a_file_that_cannot_be_put_back_is_tried_again_at_the_next_run(self):
        real = self.w.p.install
        calls = []

        def twice(data, path, owner, group, mode):
            calls.append(path)
            if len(calls) in (3, 4):  # the third write fails, then the first one cannot be put back
                raise install.InstallError("disk error")
            real(data, path, owner, group, mode)
        self.w.p.install = twice
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertIn("putting back failed", str(ctx.exception))
        self.assertIn("not everything", str(ctx.exception))
        self.assertIn("pending.json", self.w.leftovers())
        text = self.run_update()
        self.assertIn("undone", text)
        self.assertIn("1.0.1 installed", text)
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")
        self.assertEqual(self.w.leftovers(), [])

    def test_a_damaged_note_about_an_earlier_update_is_removed(self):
        (self.w.state_dir / "pending.json").write_text("{half", encoding="utf-8")
        self.assertIn("1.0.1 installed", self.run_update())
        self.assertEqual(self.w.leftovers(), [])

    def test_check_offers_only_a_newer_signed_release(self):
        self.assertEqual(self.w.updater().check(), ("1.0.1", (1, 0, 0)))
        self.assertEqual(self.w.downloads, [])
        self.run_update()
        self.assertIsNone(self.w.updater().check())

    def test_a_klipper_broken_by_the_update_gets_the_old_files_and_a_restart(self):
        restarted = []

        def break_then_heal():
            if "klipper" in self.w.commands[-1]:
                restarted.append(1)
                self.w.broken = len(restarted) == 1  # the new files break it, the old ones work again
        self.w.after_restart = break_then_heal
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertIn("undone", str(ctx.exception))
        self.assertEqual(len(restarted), 2, self.w.commands)
        for path, data in self.w.old.items():
            self.assertEqual(self.w.get(path), data, path)
        self.assertEqual(self.w.leftovers(), [])

    def test_a_file_changed_since_the_update_wrote_it_is_never_overwritten_by_an_undo(self):
        real = self.w.p.install

        def then_print(data, path, owner, group, mode):
            real(data, path, owner, group, mode)
            if path == VER:
                self.w.print_state = "printing"
        self.w.p.install = then_print
        self.run_update()  # files written, the restart waits
        self.w.p.install = real
        self.w.put(THING, b"written by the installer on the PC\n")
        self.w.print_state = "standby"
        self.w.klipper_ready = False
        with self.assertRaises(q2u.UpdateError):
            self.run_update()
        self.assertEqual(self.w.get(THING), b"written by the installer on the PC\n")
        self.assertEqual(self.w.get(VER), b"1.0.0\n")
        self.assertEqual(self.w.leftovers(), [])

    def no_restart_after_the_undo(self):
        for path, data in self.w.old.items():
            self.assertEqual(self.w.get(path), data, path)
        self.assertEqual(sorted(self.w.restarts()), ["algo_app", "klipper"])  # the install's own, none after
        self.assertIn("pending.json", self.w.leftovers())  # the restart is owed, and done after the print

    def test_putting_things_back_never_restarts_while_a_print_runs(self):
        up = self.w.updater()

        def too_slow():  # Klipper needed longer than the wait, came back, and a print was started
            raise q2u.UpdateError("Klipper is not ready 240 s after the restart")
        up.wait_klipper = too_slow
        self.w.after_restart = lambda: setattr(self.w, "print_state", "printing")
        with self.assertRaises(q2u.UpdateError):
            up.run_update()
        self.no_restart_after_the_undo()

    def test_a_silent_moonraker_never_allows_a_restart(self):
        self.w.after_restart = lambda: setattr(self.w, "silent", True)  # Klipper might be printing: nobody can say
        with self.assertRaises(q2u.UpdateError) as ctx:
            self.run_update()
        self.assertIn("switch the printer off and on", str(ctx.exception))
        self.no_restart_after_the_undo()


class PowerCut(BaseException):
    """Nothing catches this, as nothing runs after the power is gone."""


class Interrupted(Case):
    def cut_at(self, write):
        real = self.w.p.install
        calls = []

        def cut(data, path, owner, group, mode):
            calls.append(path)
            if len(calls) == write:
                raise PowerCut()
            real(data, path, owner, group, mode)
        self.w.p.install = cut
        with self.assertRaises(PowerCut):
            self.run_update()
        self.assertIn("pending.json", self.w.leftovers())
        self.w.p.install = real
        text = self.run_update()
        self.assertIn("undone", text)
        self.assertIn("1.0.1 installed", text)
        self.assertEqual(self.w.get(VER), b"1.0.1\n")
        self.assertEqual(self.w.get(THING), b"print('thing 2')\n")
        self.assertEqual(self.w.leftovers(), [])

    def test_an_update_cut_off_in_the_middle_is_undone_and_then_done_again(self):
        self.cut_at(2)

    def test_an_update_cut_off_before_the_first_file_is_forgotten_and_done_again(self):
        self.cut_at(1)

    def test_stale_downloads_are_removed(self):
        stale = self.w.state_dir / "download" / "q2-update-0.9.0.zip"
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"old")
        self.run_update()
        self.assertEqual(self.w.leftovers(), [])


class AfterAStart(Case):
    """After a start of the printer the unit q2-update-resume leaves a request when an update is not finished. Found
    29.11.2026: a power cut while a release broke Klipper left a printer that nothing could repair (no status to prove it
    is idle, no macros to start the updater, nothing run at the start)."""

    def klipper_breaks_with_the_new_files(self):
        new = shipped("1.0.1")[THING]
        self.w.after_restart = lambda: setattr(self.w, "broken", self.w.get(THING) == new)

    def cut_while_klipper_does_not_come_back(self):
        """Everything is written, Klipper restarts into an error, and the power goes while the updater waits."""
        self.klipper_breaks_with_the_new_files()
        up = self.w.updater()

        def cut(seconds):
            raise PowerCut()
        up.sleep = cut
        with self.assertRaises(PowerCut):
            up.run_update()
        self.assertTrue(self.w.broken)
        self.assertIn("pending.json", self.w.leftovers())
        zip_left = self.w.state_dir / "download" / "q2-update2-1.0.1.zip"  # nothing runs after the power is gone
        zip_left.parent.mkdir(exist_ok=True)
        zip_left.write_bytes(b"the downloaded zip")
        del self.w.commands[:], self.w.said[:]

    def cut_while_writing(self, write):
        real, calls = self.w.p.install, []

        def cut(data, path, owner, group, mode):
            calls.append(path)
            if len(calls) == write:
                raise PowerCut()
            real(data, path, owner, group, mode)
        self.w.p.install = cut
        with self.assertRaises(PowerCut):
            self.run_update()
        self.w.p.install = real
        del self.w.commands[:], self.w.said[:]

    def start_of_the_printer(self, make=None):
        """The unit q2-update-resume, then the path unit that sees the request and starts the updater."""
        request = self.w.state_dir / "request"
        request.mkdir(exist_ok=True)
        if (self.w.state_dir / "pending.json").is_file():
            (request / "resume").write_bytes(b"")
        return q2u.serve(state=self.w.state_dir, make=make or self.w.updater, say=self.w.said.append)

    def assert_old_files_and_nothing_left(self):
        for path, data in self.w.old.items():
            self.assertEqual(self.w.get(path), data, path)
        self.assertEqual(self.w.leftovers(), [])
        self.assertIsNone(self.w.module_list())

    def test_the_printer_puts_the_old_files_back_on_its_own(self):
        self.cut_while_klipper_does_not_come_back()
        self.start_of_the_printer()
        self.assert_old_files_and_nothing_left()
        self.assertFalse(self.w.broken)
        self.assertTrue(any("undone" in s for s in self.w.said), self.w.said)

    def test_the_undo_writes_no_empty_lines_and_names_klippers_error_once(self):
        self.cut_while_klipper_does_not_come_back()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.start_of_the_printer()
        self.assertNotIn("0 file(s)", out.getvalue())  # the restart after an undo writes no files
        self.assertEqual(out.getvalue().count("Klipper reports an error"), 1, out.getvalue())

    def test_a_cut_while_writing_that_breaks_klipper_is_undone_at_the_start(self):
        self.cut_while_writing(5)  # every file but the last (VERSION)
        old = dict(self.w.old)
        self.w.broken = True  # the half new, half old files do not load
        self.w.after_restart = lambda: setattr(
            self.w, "broken", any(self.w.get(path) != data for path, data in old.items()))
        self.assertEqual(self.start_of_the_printer(), 0)
        self.assert_old_files_and_nothing_left()
        self.assertIn("klipper", self.w.restarts())

    def test_a_klipper_that_is_shut_down_at_the_start_is_handled_like_one_in_error(self):
        self.cut_while_klipper_does_not_come_back()
        real = self.w.p.http_json

        def shut_down(path):
            if path == "/printer/info" and self.w.broken:
                return {"result": {"state": "shutdown"}}
            if path.startswith("/printer/objects/query"):
                return {"result": {"status": {"print_stats": {"state": "standby"}, "extruder": {"target": 0},
                                              "heater_bed": {"target": 0},
                                              "idle_timeout": {"state": "Ready"}, "virtual_sdcard": {"is_active": False},
                                              "multi_color_controller": {}, "heaters": {"available_heaters": []}}}}
            return real(path)
        self.w.p.http_json = shut_down
        self.start_of_the_printer()
        self.assert_old_files_and_nothing_left()

    def test_the_start_waits_for_klipper_to_finish_starting(self):
        self.cut_while_klipper_does_not_come_back()
        real, starting = self.w.p.http_json, [4]

        def slow(path):
            if starting[0] > 0:
                starting[0] -= 1
                return {"result": {"state": "startup"}} if path == "/printer/info" else {"error": {"code": 503}}
            return real(path)
        self.w.p.http_json = slow
        self.start_of_the_printer()
        self.assertEqual(starting[0], 0)
        self.assert_old_files_and_nothing_left()

    def test_with_a_ready_klipper_the_start_changes_nothing_and_says_what_to_run(self):
        self.cut_while_writing(3)
        before = {path: self.w.get(path) for path in self.w.old}
        self.assertEqual(self.start_of_the_printer(), 0)
        self.assertEqual({path: self.w.get(path) for path in self.w.old}, before)
        self.assertEqual(self.w.restarts(), [])
        self.assertIn("pending.json", self.w.leftovers())
        self.assertTrue(any("TWEAKED_UPDATE CONFIRM=YES" in s for s in self.w.said), self.w.said)

    def test_an_update_klipper_started_with_is_never_undone_by_itself_later(self):
        self.cut_while_klipper_does_not_come_back()  # everything written
        self.w.after_restart, self.w.broken = None, False  # at the next start Klipper loads the new files
        self.assertEqual(self.start_of_the_printer(), 0)
        self.w.broken = True  # weeks later something else breaks Klipper
        del self.w.said[:]
        self.assertEqual(self.start_of_the_printer(), 1)
        self.assertEqual(self.w.get(THING), shipped("1.0.1")[THING])
        self.assertEqual(self.w.restarts(), [])
        self.assertIn("pending.json", self.w.leftovers())
        self.assertTrue(any("nothing is undone" in s for s in self.w.said), self.w.said)

    def test_a_half_written_update_is_still_undone_after_a_good_start(self):
        self.cut_while_writing(5)
        self.assertEqual(self.start_of_the_printer(), 0)  # ready: only the message
        self.w.broken = True
        self.w.after_restart = lambda: setattr(self.w, "broken", False)
        self.start_of_the_printer()
        self.assert_old_files_and_nothing_left()

    def test_a_klipper_that_never_settles_leaves_everything_for_later(self):
        for silent in (False, True):
            if not silent:
                self.cut_while_writing(3)
                self.w.klipper_ready = False  # "startup" for as long as it is asked
            self.w.silent = silent  # or Moonraker does not answer at all
            before = {path: self.w.get(path) for path in self.w.old}
            self.assertEqual(self.start_of_the_printer(), 1)
            self.assertEqual({path: self.w.get(path) for path in self.w.old}, before)
            self.assertEqual(self.w.restarts(), [])
            self.assertIn("pending.json", self.w.leftovers())
            self.assertTrue(any("still waits" in s for s in self.w.said), self.w.said)

    def test_a_second_power_cut_during_the_rollback_is_finished_at_the_next_start(self):
        self.cut_while_klipper_does_not_come_back()
        real, calls = self.w.p.install, []

        def cut_again(data, path, owner, group, mode):
            calls.append(path)
            if len(calls) == 2:
                raise PowerCut()
            real(data, path, owner, group, mode)
        self.w.p.install = cut_again
        with self.assertRaises(PowerCut):
            self.start_of_the_printer()
        self.w.p.install = real
        self.start_of_the_printer()
        self.assert_old_files_and_nothing_left()
        self.assertFalse(self.w.broken)

    def test_without_an_unfinished_update_the_start_does_nothing(self):
        def not_needed():
            raise AssertionError("no updater is needed")
        self.assertEqual(self.start_of_the_printer(make=not_needed), 0)
        self.assertEqual((self.w.said, self.w.commands), ([], []))

    def test_a_resume_request_left_after_the_note_is_gone_does_nothing(self):
        (self.w.state_dir / "request").mkdir()
        (self.w.state_dir / "request" / "resume").write_bytes(b"")
        self.assertEqual(q2u.serve(state=self.w.state_dir, make=self.w.updater, say=self.w.said.append), 0)
        self.assertEqual((self.w.said, self.w.restarts()), ([], []))
        self.assertEqual(list((self.w.state_dir / "request").iterdir()), [])


class NewModulesAndAPowerCut(Case):
    """The list names a module only when all of it is there, also when the power goes in the middle."""
    publish_fresh, listed, there = NewModules.publish_fresh, NewModules.listed, NewModules.there
    cut_while_writing, start_of_the_printer = AfterAStart.cut_while_writing, AfterAStart.start_of_the_printer
    assert_old_files_and_nothing_left = AfterAStart.assert_old_files_and_nothing_left

    def test_a_cut_while_writing_takes_it_out_again_and_lists_nothing(self):
        self.publish_fresh()
        self.cut_while_writing(7)  # every file but the last (VERSION)
        self.assertTrue(self.there(FRESH) and self.there(UNIT))
        self.assertIsNone(self.w.module_list())
        self.w.broken = True
        self.w.after_restart = lambda: setattr(self.w, "broken", self.there(FRESH))
        self.assertEqual(self.start_of_the_printer(), 0)
        self.assert_old_files_and_nothing_left()
        self.assertFalse(self.there(FRESH) or self.there(UNIT))
        ran = "\n".join(self.w.commands)
        self.assertIn("systemctl disable --now q2-fresh.service", ran)
        self.assertNotIn("systemctl restart q2-fresh.service", ran)

    def test_a_cut_after_everything_is_written_lists_it_once_the_update_is_finished(self):
        self.publish_fresh()
        up = self.w.updater()

        def cut(seconds):
            raise PowerCut()
        up.sleep = cut  # the power goes while the updater waits for Klipper
        with self.assertRaises(PowerCut):
            up.run_update()
        self.assertIsNone(self.w.module_list())
        self.start_of_the_printer()  # Klipper is ready: the owner is asked, nothing is finished yet
        self.assertIsNone(self.w.module_list())
        self.run_update()
        self.assertTrue(self.there(FRESH))
        self.assertEqual(self.listed()["added"], ["fresh"])
        self.assertEqual(self.w.leftovers(), [])


class StartUnit(unittest.TestCase):
    UNIT = MOD / "files" / "q2-update-resume.service"

    def command(self):
        text = self.UNIT.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.startswith("ExecStart=")]
        self.assertEqual(len(lines), 1, text)
        self.assertTrue(lines[0].startswith("ExecStart=/bin/sh -c '"), lines[0])
        return text, lines[0][len("ExecStart=/bin/sh -c '"):-1]

    def test_the_module_installs_the_start_unit_and_switches_it_on(self):
        mod = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        self.assertIn("/etc/systemd/system/q2-update-resume.service", mod["files"])
        self.assertIn(["systemctl", "enable", "--now", "q2-update-resume.service"], mod["actions"])
        self.assertIn("q2-update-resume.service", install.UPDATE_SERVICES)  # stopped by the uninstall

    def test_it_runs_once_at_every_start_and_counts_as_switched_on(self):
        text, _ = self.command()
        self.assertIn("Type=oneshot\n", text)
        self.assertIn("RemainAfterExit=yes\n", text)  # else the installer sees it as off and enables it every time
        self.assertIn("WantedBy=multi-user.target\n", text)

    @unittest.skipUnless(shutil.which("sh"), "needs a Unix shell")
    def test_it_asks_only_when_an_update_waits(self):
        _, script = self.command()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "q2-update" / "request").mkdir(parents=True)
            script = script.replace("/var/lib/q2-update", "q2-update")  # relative: a temp path may hold spaces
            run = lambda: subprocess.run(["sh", "-c", script], cwd=d, capture_output=True, timeout=60).returncode
            self.assertEqual(run(), 0)
            self.assertEqual(list((Path(d) / "q2-update" / "request").iterdir()), [])
            (Path(d) / "q2-update" / "pending.json").write_text("{}", encoding="utf-8")
            self.assertEqual(run(), 0)
            self.assertEqual([x.name for x in (Path(d) / "q2-update" / "request").iterdir()], ["resume"])


class Pieces(unittest.TestCase):
    def test_clean_removes_everything_that_could_break_a_gcode_line(self):
        self.assertEqual(q2u.clean('a"b\nc;d#e'), "abcde")

    def test_offer_is_a_window_with_two_buttons_that_close_it(self):
        sent = []
        q2u.offer("1.2.3", (1, 0, 0), respond=sent.append)
        self.assertIn("action:prompt_begin Tweaked update", sent[0])
        self.assertTrue(any("Install|TWEAKED_UPDATE CONFIRM=YES|primary" in s for s in sent))
        self.assertTrue(any("Not now|TWEAKED_UPDATE_LATER" in s for s in sent))
        self.assertIn("action:prompt_show", sent[-1])
        cfg = (MOD / "files" / "q2_update.cfg").read_text(encoding="utf-8")
        for macro in ("[gcode_macro TWEAKED_UPDATE]", "[gcode_macro TWEAKED_UPDATE_LATER]",
                      "[gcode_macro TWEAKED_UPDATE_CHECK]"):
            self.assertIn(macro, cfg)
        self.assertIn("action:prompt_end", cfg)

    def test_a_check_that_finds_a_release_writes_a_line_before_it_opens_the_window(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request").mkdir()
            (Path(d) / "request" / "check").write_bytes(b"")
            order = []

            class Fake:
                pending_file = Path(d) / "pending.json"

                def check(self):
                    return "9.9.9", (1, 4, 2)

            with mock.patch.object(q2u, "offer", lambda *found: order.append(found)):
                self.assertEqual(q2u.serve(state=d, make=Fake, say=order.append), 0)
            self.assertEqual(len(order), 2, order)
            self.assertIn("9.9.9", order[0])
            self.assertIn("1.4.2", order[0])
            self.assertEqual(order[1], ("9.9.9", (1, 4, 2)))

    def test_a_check_of_a_release_for_the_computer_offers_no_install(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request").mkdir()
            (Path(d) / "request" / "check").write_bytes(b"")
            said, sent = [], []

            class Fake:
                pending_file = Path(d) / "pending.json"
                for_computer = True

                def check(self):
                    return "9.9.9", (1, 4, 2)

            real = q2u.offer
            with mock.patch.object(q2u, "offer",
                                   lambda *a, **k: real(*a, respond=sent.append, **k)):
                self.assertEqual(q2u.serve(state=d, make=Fake, say=said.append), 0)
            text = " ".join(sent)
            self.assertIn("New version 9.9.9 is ready. Attention: installation requires a computer.", text)
            for word in ("prompt_button", "prompt_footer_button", "Install"):
                self.assertNotIn(word, text)
            self.assertIn("installation requires a computer", said[0])
            self.assertNotIn("asks to install", said[0])

    def check_with_notice(self, notice, sleep, for_computer=False):
        """One "check" request against an updater that found 9.9.9; returns what Fluidd's window got from the updater."""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request").mkdir()
            (Path(d) / "request" / "check").write_bytes(b"")
            sent = []

            class Fake:
                pending_file = Path(d) / "pending.json"

                def check(self):
                    self.for_computer = for_computer
                    return "9.9.9", (1, 4, 2)

            real = q2u.offer
            with mock.patch.object(q2u, "offer", lambda *a, **k: real(*a, respond=sent.append, **k)):
                self.assertEqual(q2u.serve(state=d, make=Fake, say=lambda text: None, notice=notice, sleep=sleep), 0)
            return sent

    def test_the_notice_program_takes_over_a_found_release(self):
        with tempfile.TemporaryDirectory() as n:
            got = []

            def sleep(seconds):
                got.append((Path(n) / "ask").read_text(encoding="utf-8"))
                (Path(n) / "ask").unlink()
            for pc, flag in ((False, "0"), (True, "1")):
                del got[:]
                self.assertEqual(self.check_with_notice(n, sleep, for_computer=pc), [], pc)   # no second window
                self.assertEqual(got, ["9.9.9 %s\n" % flag])
            self.assertEqual(os.listdir(n), [])

    def test_the_window_stays_with_the_updater_without_a_notice_program(self):
        waited = []
        with tempfile.TemporaryDirectory() as n:
            missing = str(Path(n) / "not-installed")
            self.assertTrue(self.check_with_notice(missing, waited.append))
            (Path(n) / "disabled").write_bytes(b"")
            self.assertTrue(self.check_with_notice(n, waited.append))
            self.assertEqual((waited, os.listdir(n)), ([], ["disabled"]))
            (Path(n) / "disabled").unlink()
            self.assertTrue(self.check_with_notice(n, waited.append))   # it never picks the request up
            self.assertTrue(waited)
            self.assertEqual(os.listdir(n), [])   # and nothing is left that would be told later

    def test_a_link_in_the_folder_of_the_notice_is_not_written_through(self):
        # the folder belongs to the user qidi, the updater is root
        with tempfile.TemporaryDirectory() as n:
            target = Path(n) / "target"
            target.write_text("keep", encoding="utf-8")
            try:
                os.symlink(str(target), str(Path(n) / "ask"))
            except (OSError, NotImplementedError):
                self.skipTest("links cannot be made here")
            self.check_with_notice(n, lambda seconds: None)
            self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    def update_macro(self, **changes):
        """What TWEAKED_UPDATE CONFIRM=YES does in a printer state (the macro as Klipper renders it)."""
        import jinja2
        cfg = (MOD / "files" / "q2_update.cfg").read_text(encoding="utf-8")
        body = cfg.split("[gcode_macro TWEAKED_UPDATE]", 1)[1].split("\n[", 1)[0].split("\ngcode:", 1)[1]
        printer = {"print_stats": {"state": "standby"}, "extruder": {"target": 0}, "heater_bed": {"target": 0},
                   "heater_generic chamber": {"target": 0}, "idle_timeout": {"state": "Ready"},
                   "virtual_sdcard": {"is_active": False}, "multi_color_controller": {"drying": {}},
                   "heaters": {"available_heaters": ["heater_bed", "heater_generic chamber", "extruder"]}}
        printer.update(changes)
        return jinja2.Environment("{%", "%}", "{", "}").from_string(body).render(printer=printer,
                                                                                 params={"CONFIRM": "YES"})

    def test_the_macro_starts_an_update_only_on_an_idle_printer(self):
        run = "RUN_SHELL_COMMAND CMD=q2_update_apply"
        self.assertIn(run, self.update_macro())
        self.assertIn(run, self.update_macro(multi_color_controller={"drying": {"extra": {"dry_state": 0}}}))
        for words, change in (("print", {"print_stats": {"state": "paused"}}),
                              ("dried", {"multi_color_controller": {"drying": {"extra": {"dry_state": 1}}}}),
                              ("heater", {"heater_generic chamber": {"target": 55}}),
                              ("heater", {"heater_bed": {"target": 60}}),
                              ("print file", {"virtual_sdcard": {"is_active": True}}),
                              ("moves", {"idle_timeout": {"state": "Printing"}}),
                              ("calibration", {"manual_probe": {"is_active": True}}),
                              ("calibration", {"bed_screws": {"is_active": True}})):
            out = self.update_macro(**change)
            self.assertNotIn(run, out, change)
            self.assertIn(words, out, change)

    def serve_once(self, what, outcome):
        """One request `what` against an updater that ends with `outcome`; returns what went to the phone."""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request").mkdir()
            (Path(d) / "request" / what).write_bytes(b"")
            told = []

            class Fake:
                pending_file = Path(d) / "pending.json"

                def run_update(self):
                    if isinstance(outcome, Exception):
                        raise outcome
                    return outcome

                def check(self):
                    return None

            q2u.serve(state=d, make=Fake, say=lambda text: None, phone=told.append)
            return told

    def test_the_phone_is_told_how_an_install_ended(self):
        self.assertEqual(self.serve_once("apply", "Tweaked updated to 1.4.7."), ["Tweaked updated to 1.4.7."])
        self.assertEqual(self.serve_once("apply", q2u.UpdateError("nothing was changed")),
                         ["Tweaked update stopped: nothing was changed"])
        self.assertEqual(len(self.serve_once("apply", RuntimeError("boom"))), 1)

    def test_the_sender_script_does_not_run_with_root_rights(self):
        # AG2 240: the service is root, the script belongs to the user qidi - whoever can change it would get root
        for uid, start in ((0, ["runuser", "-u", "qidi", "--", "sh"]), (1000, ["sh"])):
            with mock.patch.object(q2u.os, "geteuid", lambda: uid, create=True), \
                    mock.patch.object(q2u.os.path, "isfile", lambda path: True), \
                    mock.patch.object(q2u.subprocess, "run") as run:
                q2u.tell_phone("done", script="/x/send.sh")
            self.assertEqual(run.call_args[0][0][:len(start) + 1], start + ["/x/send.sh"], uid)

    def test_a_check_alone_sends_nothing_to_the_phone(self):
        self.assertEqual(self.serve_once("check", None), [])

    def test_the_service_writes_every_line_to_the_journal_at_once(self):
        unit = (MOD / "files" / "q2-update.service").read_text(encoding="utf-8")
        self.assertIn("\nEnvironment=PYTHONUNBUFFERED=1\n", unit.split("[Service]", 1)[1])

    def test_a_request_runs_apply_before_check_and_removes_the_request_files(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "request").mkdir()
            for name in ("check", "apply"):
                (Path(d) / "request" / name).write_bytes(b"")
            calls = []

            class Fake:
                def run_update(self):
                    calls.append("apply")
                    return "done"
            self.assertEqual(q2u.serve(state=d, make=Fake, say=calls.append), 0)
            self.assertEqual(calls, ["apply", "done"])
            self.assertEqual(list((Path(d) / "request").iterdir()), [])

    def test_module_files_are_in_sync(self):
        mod = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        shipped_version = (MOD / "files" / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(shipped_version, (ROOT / "VERSION").read_text(encoding="utf-8").strip(),
                         "bump modules/self-update/files/VERSION together with VERSION")
        for item in mod["files"].values():
            self.assertTrue((MOD / item["source"]).is_file(), item["source"])
            self.assertNotIn(b"\r", build.source_bytes(dict(mod, _dir=MOD), item),
                             "%s must reach the printer with LF line ends" % item["source"])
        self.assertEqual(mod["default"], True)  # on for everyone (owner, 02.12)
        self.assertIn("question", mod)

    def test_the_files_the_module_puts_on_the_printer_are_enough_to_run(self):
        mod = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d:
            for path, item in mod["files"].items():
                if path.endswith(".py"):
                    shutil.copy(MOD / item["source"], Path(d) / path.rsplit("/", 1)[1])
            code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                    "import ed25519, install, local_printer, q2_update")
            done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, d], capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))

    def test_the_placeholder_key_is_refused_by_the_verifier(self):
        placeholder = bytes.fromhex((MOD / "files" / "release.public").read_text(encoding="utf-8").strip())
        sig = ed25519.sign(SECRET, b"x")
        self.assertFalse(ed25519.verify(placeholder, b"x", sig))
        self.assertFalse(ed25519.verify(placeholder, b"x", bytes(32) + bytes(32)))

    def test_the_download_goes_to_a_file_and_never_beyond_the_announced_size(self):
        with tempfile.TemporaryDirectory() as d:
            source, target = Path(d) / "big.bin", Path(d) / "out.bin"
            data = bytes(range(256)) * 9000  # more than one block
            source.write_bytes(data)
            url = source.as_uri()
            self.assertEqual(q2u.Updater._http_to_file(url, target, len(data)), (sha(data), len(data)))
            self.assertEqual(target.read_bytes(), data)
            with self.assertRaises(q2u.UpdateError):
                q2u.Updater._http_to_file(url, target, len(data) - 1)

    def test_no_change_to_a_settings_file_only_removes_text(self):
        """The update tells installed from not installed by finding our new lines; a change that only removes lines
        would also be "found" in a file that never had it, and the module would be installed uninvited."""
        for module in build.load_modules():
            for path, spec in module.get("files", {}).items():
                if spec.get("base") != "printer":
                    continue
                for edits in [spec.get("edits", [])] + spec.get("previous", []):
                    for old, new in edits:
                        self.assertFalse(old != new and new in old, "%s: %s" % (module["id"], path))

    def test_the_release_address_is_this_project(self):
        self.assertIn("muchak1994-lpg/qidi-q2-0204-tweaked/", q2u.RELEASE_URL)
        self.assertIn("muchak1994-lpg/qidi-q2-0204-tweaked/", q2u.DOWNLOAD_PREFIX)


if __name__ == "__main__":
    unittest.main()
