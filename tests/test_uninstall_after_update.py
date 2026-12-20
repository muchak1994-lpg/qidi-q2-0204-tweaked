#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Uninstall from the PC after the printer updated itself from Fluidd, against a pretend printer (no network, no QIDI
files). The PC backups know only what the PC wrote; the update changed some of it and added files.

Run:  python tests/test_uninstall_after_update.py
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import build  # noqa: E402
import firmware  # noqa: E402
import install  # noqa: E402
from test_install import FakePrinter, sha  # noqa: E402

FAN = "/home/qidi/klipper/klippy/extras/fan.py"
CFG = "/home/qidi/printer_data/config/printer.cfg"
OTHER = "/home/qidi/printer_data/config/other.cfg"
MOTION = "/home/qidi/klipper/klippy/extras/motion.py"
LIB = "/usr/local/lib/q2-update"
CODE = LIB + "/q2_update.py"
VERSION = LIB + "/VERSION"
PATH_UNIT = "/etc/systemd/system/q2-update.path"
SERVICE = "/etc/systemd/system/q2-update.service"
STOCK = {FAN: b"speed = 1\r\nlimit = 2\r\n", CFG: b"[idle_timeout]\r\ntimeout: 43200\r\n\r\n[x]\r\n",
         OTHER: b"[o]\r\n", MOTION: b"steps = 1\r\n"}
OWNER_CFG = b"[idle_timeout]\ntimeout: 43200\n\n[x]\n#*# mesh = 1\n"


def release(folder, version, limit, timeout, files, newer=False):
    """The project's modules as one release had them; `files` {printer path: content} of the self-update module."""
    folder = folder / version
    folder.mkdir(parents=True)
    sources = {}
    for n, (path, content) in enumerate(sorted(files.items())):
        (folder / ("f%d" % n)).write_bytes(content)
        sources[path] = {"source": "f%d" % n}
    idle = {CFG: {"base": "printer", "edits": [["timeout: 43200\n", timeout]]}}
    if newer:  # this release also changes files the first install never touched
        idle[CFG]["previous"] = [[["timeout: 43200\n", "timeout: 300\n"]]]
        idle[OTHER] = {"base": "printer", "edits": [["[o]\n", "[o]\nfrom_update: 1\n"]]}
        idle[MOTION] = {"edits": [["steps = 1\r\n", "steps = 2\r\n"]]}
        sources[CFG] = {"base": "printer", "edits": [["[x]\n", "[x]\nupdater: 1\n"]]}  # a second module's line
    return [
        {"id": "fan", "order": 1, "files": {FAN: {"edits": [["limit = 2\r\n", "limit = %d\r\n" % limit]]}}},
        {"id": "extra", "order": 2, "default": False,
         "files": {FAN: {"edits": [["speed = 1\r\n", "speed = 9\r\n"]]}}},
        {"id": "idle", "order": 3, "files": idle},
        {"id": "self-update", "order": 4, "default": False, "_dir": folder, "files": sources,
         "actions": [["systemctl", "enable", "--now", "q2-update.path"]]},
    ]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.saved = (firmware.load_index, firmware.extract, firmware.extract_many, install.build.load_modules,
                      install.load_history, install.VERSION)
        firmware.load_index = lambda: {"files": {p: {"sha256": sha(d)} for p, d in STOCK.items()}}
        firmware.extract = lambda p: STOCK[p]
        firmware.extract_many = lambda paths: {p: STOCK[p] for p in paths}
        self.old = release(self.tmp / "mods", "1.4.2", 3, "timeout: 300\n",
                           {CODE: b"CODE = 1\n", VERSION: b"1.4.2\n", PATH_UNIT: b"[Path]\n"})
        self.new = release(self.tmp / "mods", "1.4.3", 5, "timeout: 600\nretry: 2\n",
                           {CODE: b"CODE = 2\n", VERSION: b"1.4.3\n", PATH_UNIT: b"[Path]\n",
                            SERVICE: b"[Service]\n"}, newer=True)
        owner = dict(STOCK)
        owner[CFG] = OWNER_CFG
        self.p = FakePrinter(owner)
        self.out = io.StringIO()
        self.use(self.old, "1.4.2")

    def tearDown(self):
        (firmware.load_index, firmware.extract, firmware.extract_many, install.build.load_modules,
         install.load_history, install.VERSION) = self.saved
        shutil.rmtree(self.tmp)

    def use(self, modules, version):
        """The copy of the project on the PC: its modules, its version and the results it lists as released."""
        install.build.load_modules = lambda: modules
        install.VERSION = version
        releases = [self.old] if modules is self.old else [self.old, self.new]
        history = {}
        for mods in releases:  # what the lock files hold: every file as built with all modules
            built = build.build(mods, stock_reader=lambda p: STOCK[p])[0]
            for path, data in built.items():
                history.setdefault(path, []).append(sha(data))
        install.load_history = lambda: history

    def install_old(self, ids=("fan", "idle", "self-update")):
        selected = [m for m in self.old if m["id"] in ids]
        built = build.build(selected, stock_reader=lambda p: STOCK[p])
        with contextlib.redirect_stdout(self.out):
            changes = install.plan(self.p, selected, built=built)
            return install.do_install(self.p, selected, changes, "h", backups=self.tmp / "backups")

    def update_from_fluidd(self):
        """What the updater writes for 1.4.3 on a printer without the module "extra"."""
        mods = {m["id"]: m for m in self.new}
        put = lambda path, data: self.p.install(data, path, "qidi", "qidi", "644")
        put(FAN, build.apply_edits(STOCK[FAN], mods["fan"]["files"][FAN]["edits"], "fan"))
        idle, updater = mods["idle"], mods["self-update"]
        both = [idle, updater]
        put(CFG, install.apply_config_edits(install.strip_config_edits(self.p.read(CFG), both, CFG), both, CFG))
        put(OTHER, install.apply_config_edits(self.p.read(OTHER), [idle], OTHER))
        put(MOTION, build.apply_edits(STOCK[MOTION], idle["files"][MOTION]["edits"], "idle"))
        for path, spec in updater["files"].items():
            if "source" in spec:
                put(path, (updater["_dir"] / spec["source"]).read_bytes())

    def uninstall(self, found=None):
        with contextlib.redirect_stdout(self.out):
            install.do_uninstall(self.p, found or install.host_backups("h", self.tmp / "backups"))

    def snapshot(self):
        return {path: entry[0] for path, entry in self.p.files.items()}


class AfterAnUpdateTest(Base):
    def test_the_printer_gets_everything_back(self):
        self.install_old()
        self.update_from_fluidd()
        self.p.files[CFG][0] += b"#*# shaper = 9\n"  # a calibration saved since
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.assertEqual(self.snapshot(), {FAN: STOCK[FAN], CFG: OWNER_CFG + b"#*# shaper = 9\n", OTHER: STOCK[OTHER],
                                           MOTION: STOCK[MOTION]}, self.out.getvalue())
        self.assertIn(["systemctl", "disable", "--now", "q2-update.path"], self.p.actions)
        self.assertIn(["systemctl", "disable", "--now", "q2-update.service"], self.p.actions)
        # the folders the updater fills while it runs, after it is stopped
        stop = self.p.actions.index(["systemctl", "stop", "q2-update.path", "q2-update.service",
                                     "q2-update-resume.service"])
        state = self.p.actions.index(["rm", "-rf", "/var/lib/q2-update"])
        self.assertLess(stop, state)
        self.assertIn(["rmdir", LIB], self.p.actions)

    def test_an_added_file_from_outside_the_module_goes_although_this_copy_has_it_with_crlf(self):
        added = LIB + "/tool.py"
        (self.tmp / "mods" / "tool.py").write_bytes(b"x = 1\r\n")  # an old Windows Git copy of tools/
        self.new[3]["files"][added] = {"source": "../tool.py"}
        self.install_old()
        self.update_from_fluidd()
        self.p.files[added][0] = b"x = 1\n"  # what the release put on the printer
        self.use(self.new, "1.4.3")
        install.load_history()[added] = []  # a version on no list: only this copy's own file tells that it is ours
        self.uninstall()
        self.assertNotIn(added, self.snapshot(), self.out.getvalue())

    def test_a_release_with_the_same_result_as_this_copy_lists_also_goes_back(self):
        self.install_old(("fan", "extra", "idle", "self-update"))  # every module: the results are on the list
        mods = {m["id"]: m for m in self.new}
        both = build.build([mods["fan"], mods["extra"]], stock_reader=lambda p: STOCK[p])[0][FAN]
        self.p.files[FAN][0] = both
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.assertEqual(self.p.read(FAN), STOCK[FAN], self.out.getvalue())

    def test_a_hand_edit_made_after_the_update_stays(self):
        self.install_old()
        self.update_from_fluidd()
        self.p.files[FAN][0] = self.p.read(FAN) + b"mine = 1\r\n"  # outside the places we change
        self.p.files[CFG][0] = self.p.read(CFG).replace(b"timeout: 600", b"timeout: 900")  # inside them
        self.p.files[SERVICE][0] = b"[Service]\nmine\n"  # a file the update added, changed by hand
        self.p.files[MOTION][0] = b"steps = 3\r\n"
        edited_cfg = self.p.read(CFG)
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.assertIn(b"mine = 1", self.p.read(FAN))
        self.assertEqual(self.p.read(CFG), edited_cfg)
        self.assertEqual(self.p.read(SERVICE), b"[Service]\nmine\n")
        self.assertEqual(self.p.read(MOTION), b"steps = 3\r\n")
        self.assertIn("left alone", self.out.getvalue())

    def test_an_older_copy_of_the_project_refuses_and_changes_nothing(self):
        self.install_old()
        self.update_from_fluidd()
        before, actions = self.snapshot(), list(self.p.actions)
        for run in (self.uninstall, lambda: install.do_uninstall_stock(self.p, self.old),
                    lambda: install.check_not_newer(self.p)):
            with self.assertRaisesRegex(install.InstallError, "1.4.3.*1.4.2|newest version"):
                run()
        self.assertEqual((self.snapshot(), self.p.actions), (before, actions))

    def test_the_same_or_a_newer_copy_is_allowed(self):
        self.install_old()
        install.check_not_newer(self.p)  # 1.4.2 on the printer and on the PC
        self.use(self.new, "1.5.0")
        install.check_not_newer(self.p)
        self.p.files[VERSION][0] = b"not a version\n"
        install.check_not_newer(self.p)  # nothing to compare: the file checks still protect the printer

    def test_without_the_first_install_backup_added_files_stay(self):
        backup = self.install_old()
        record = json.loads((backup / "install.json").read_text(encoding="utf-8"))
        record["already_ours"] = 3  # as a run over an installed printer records it
        (backup / "install.json").write_text(json.dumps(record), encoding="utf-8")
        self.update_from_fluidd()
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.assertIn(SERVICE, self.p.files)  # it could have been there before the oldest backup
        self.assertIn("--from-stock", self.out.getvalue())

    def test_without_the_update_module_nothing_else_is_touched(self):
        self.install_old(("fan", "idle"))
        mods = {m["id"]: m for m in self.new}
        self.p.files[OTHER][0] = install.apply_config_edits(self.p.read(OTHER), [mods["idle"]], OTHER)
        added = self.p.read(OTHER)
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.assertEqual(self.p.read(OTHER), added)  # no update from Fluidd could have written it
        self.assertEqual(self.p.read(FAN), STOCK[FAN])
        self.assertNotIn(["rm", "-rf", "/var/lib/q2-update"], self.p.actions)

    def test_uninstall_from_stock_removes_the_updater_folders(self):
        self.install_old()
        saved = install.build.build
        built = saved(self.old, stock_reader=lambda p: STOCK[p])
        install.build.build = lambda sel: built
        try:
            with contextlib.redirect_stdout(self.out):
                install.do_uninstall_stock(self.p, self.old)
        finally:
            install.build.build = saved
        self.assertIn(["rm", "-rf", "/var/lib/q2-update"], self.p.actions)


class AddedModuleTest(Base):
    """A module the printer added from Fluidd: no PC backup knows it, the list on the printer does."""
    TOOL = "/usr/local/lib/q2-fresh/fresh.py"
    UNIT_FILE = "/etc/systemd/system/q2-fresh.service"

    def setUp(self):
        super().setUp()
        folder = self.tmp / "fresh"
        folder.mkdir()
        (folder / "a").write_bytes(b"print('new')\n")
        (folder / "b").write_bytes(b"[Service]\n")
        self.new.append({"id": "fresh", "order": 5, "_dir": folder,
                         "files": {self.TOOL: {"source": "a"}, self.UNIT_FILE: {"source": "b"},
                                   MOTION: {"edits": [["steps = 1\r\n", "steps = 1\r\nfresh = 1\r\n"]]},
                                   OTHER: {"base": "printer", "edits": [["[o]\n", "[o]\nfresh: 1\n"]]}},
                         "actions": [["systemctl", "enable", "--now", "q2-fresh.service"]]})

    def add_from_fluidd(self):
        self.update_from_fluidd()
        fresh = self.new[-1]
        for path, name in ((self.TOOL, "a"), (self.UNIT_FILE, "b")):
            self.p.install((fresh["_dir"] / name).read_bytes(), path, "root", "root", "644")
        self.p.install(install.apply_config_edits(self.p.read(OTHER), [fresh], OTHER), OTHER, "qidi", "qidi", "644")
        idle = next(m for m in self.new if m["id"] == "idle")
        idle["files"].pop(MOTION, None)  # only the added module changes this code file
        self.p.install(build.apply_edits(STOCK[MOTION], fresh["files"][MOTION]["edits"], "fresh"), MOTION,
                       "qidi", "qidi", "644")
        self.p.install(install.module_list_bytes(["fan", "idle", "self-update", "fresh"], ["fresh"]),
                       install.MODULE_LIST, "root", "root", "644")

    def check_gone(self):
        left = self.snapshot()
        for path in (self.TOOL, self.UNIT_FILE):
            self.assertNotIn(path, left, self.out.getvalue())
        self.assertIn(["rm", "-rf", "/var/lib/q2-update"], self.p.actions)  # the list goes with this folder
        self.assertNotIn(b"fresh: 1", self.p.read(OTHER))
        self.assertEqual(self.p.read(MOTION), STOCK[MOTION], self.out.getvalue())
        self.assertIn(["systemctl", "disable", "--now", "q2-fresh.service"], self.p.actions)

    def test_uninstall_removes_it(self):
        self.install_old()
        self.add_from_fluidd()
        self.use(self.new, "1.4.3")
        self.uninstall()
        self.check_gone()

    def test_also_without_the_backup_of_the_first_install(self):
        self.install_old()
        self.add_from_fluidd()
        self.use(self.new, "1.4.3")
        for folder in install.host_backups("h", self.tmp / "backups"):
            record = json.loads((folder / "install.json").read_text(encoding="utf-8"))
            (folder / "install.json").write_text(json.dumps(dict(record, already_ours=3)), encoding="utf-8")
        self.uninstall()
        self.assertIn("no backup of a first install", self.out.getvalue())
        self.check_gone()

    def test_it_goes_also_after_a_later_run_on_the_pc_rewrote_its_file(self):
        self.install_old()
        self.add_from_fluidd()
        self.use(self.new, "1.4.3")
        (self.tmp / "fresh" / "a").write_bytes(b"print('newer')\n")
        selected = [m for m in self.new if m["id"] in ("fan", "idle", "self-update", "fresh")]
        built = build.build(selected, stock_reader=lambda p: STOCK[p])
        with contextlib.redirect_stdout(self.out):
            changes = install.plan(self.p, selected, built=built)
            install.do_install(self.p, selected, changes, "h", backups=self.tmp / "backups2")
        first = install.host_backups("h", self.tmp / "backups")
        later = install.host_backups("h", self.tmp / "backups2")
        self.uninstall(later + first if later[0].name > first[0].name else first + later)
        self.check_gone()

    def test_the_pc_writes_the_list_and_keeps_what_was_added(self):
        self.install_old()
        install.write_module_list(self.p, ["fan", "self-update"])
        self.assertEqual(install.read_module_list(self.p), (["fan", "self-update"], []))
        self.p.install(install.module_list_bytes(["fresh"], ["fresh"]), install.MODULE_LIST, "root", "root", "644")
        install.write_module_list(self.p, ["idle", "self-update"])
        self.assertEqual(install.read_module_list(self.p), (["fresh", "idle", "self-update"], ["fresh"]))

    def test_no_list_without_the_updater(self):
        self.install_old(("fan", "idle"))
        install.write_module_list(self.p, ["fan", "idle"])
        self.assertNotIn(install.MODULE_LIST, self.snapshot())


class TakeOutTest(unittest.TestCase):
    def spec(self, edits, previous):
        return [{"id": "idle", "files": {CFG: {"edits": edits, "previous": previous}}}]

    def test_the_longer_change_is_taken_out_first(self):
        short, long = [["timeout: 43200\n", "timeout: 600\n"]], [["timeout: 43200\n", "timeout: 600\nretry: 2\n"]]
        data = b"[idle_timeout]\ntimeout: 600\nretry: 2\n"
        self.assertEqual(install.take_out(data, self.spec(short, [long]), CFG), b"[idle_timeout]\ntimeout: 43200\n")

    def test_lines_that_are_in_no_known_version_are_an_error(self):
        with self.assertRaises(build.BuildError):
            install.take_out(b"timeout: 900\n", self.spec([["a\n", "b\n"]], [[]]), CFG)


class MainTest(Base):
    def test_the_installer_refuses_before_it_touches_anything(self):
        self.install_old()
        self.update_from_fluidd()
        saved = (install.SSHPrinter.__dict__["open"], install.notify_setup.remove)
        removed = []
        install.SSHPrinter.open = staticmethod(lambda *a: self.p)
        install.notify_setup.remove = removed.append
        self.p.close = lambda: None
        actions = list(self.p.actions)
        try:
            with contextlib.redirect_stdout(self.out):
                for command in (["uninstall", "--from-stock"], ["install"], ["plan"]):
                    self.assertEqual(install.main(command + ["--host", "h"]), 1, command)
        finally:
            install.SSHPrinter.open, install.notify_setup.remove = saved
        self.assertEqual((removed, self.p.actions), ([], actions))
        self.assertIn("newest version", self.out.getvalue())


class RealModulesTest(unittest.TestCase):
    def test_no_configuration_change_keeps_its_new_text_inside_the_old(self):
        """Taking our lines out looks for the new text. If that were part of QIDI's text, it would be found in an
        untouched file too, and the "removal" would add lines."""
        for m in build.load_modules():
            for path, spec in m.get("files", {}).items():
                if spec.get("base") != "printer":
                    continue
                for edits in [spec.get("edits", [])] + spec.get("previous", []):
                    for old, new in edits:
                        self.assertNotIn(new.replace("\r\n", "\n"), old.replace("\r\n", "\n"), (m["id"], path))


if __name__ == "__main__":
    unittest.main()
