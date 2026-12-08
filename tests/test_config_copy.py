# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The installer saves the printer's whole configuration folder on the PC before it checks or advises anything.

QIDI's update package from USB (our "option 2") empties that folder, so the copy must exist by the time the installer
sends someone there."""
import contextlib
import io
import shutil
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "tools"))

import install  # noqa: E402
from test_install import FakePrinter  # noqa: E402

CONFIG = {"printer.cfg": b"[printer]\r\n#*# SAVE_CONFIG\r\n",
          "klipper-macros-qd/gcode_macro.cfg": b"[gcode_macro X]\n",
          ".moonraker.conf.bkp": b"old\n"}


class Printer(FakePrinter):
    def __init__(self):
        super().__init__({})
        self.config = dict(CONFIG)
        self.writes = []

    def install(self, data, path, owner, group, mode):
        self.writes.append(path)
        super().install(data, path, owner, group, mode)

    def config_files(self):
        return dict(self.config)

    def close(self):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.p = Printer()
        self.out = io.StringIO()
        self.planned = []
        self.saved = (install.BACKUPS, install.SSHPrinter.__dict__["open"], install.show_plan,
                      install.build.load_modules, install.load_history)
        install.BACKUPS = self.tmp / "backups"
        install.SSHPrinter.open = classmethod(lambda cls, *a: self.p)
        install.show_plan = lambda p, selected, host, retired=(): self.planned.append(host) or ([], set(), [])
        install.build.load_modules = lambda: [{"id": "base", "order": 1, "files": {}}]
        install.load_history = lambda: {}

    def tearDown(self):
        (install.BACKUPS, install.SSHPrinter.open, install.show_plan, install.build.load_modules,
         install.load_history) = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def main(self, command):
        with contextlib.redirect_stdout(self.out):
            return install.main([command, "--host", "h", "--toolhead", "no", "--tailscale", "no", "--orca", "no"])

    def copies(self):
        return sorted(install.BACKUPS.glob("config-h-*"))

    def files(self, folder):
        return {f.relative_to(folder).as_posix(): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


class CopyTest(Base):
    def test_the_copy_is_made_before_the_installer_refuses_a_printer(self):
        self.p.firmware_0204 = False
        for command in ("install", "plan", "uninstall"):
            self.assertEqual(self.main(command), 1, command)
        (folder,) = self.copies()
        self.assertEqual(self.files(folder), CONFIG)
        self.assertEqual((self.p.writes, self.p.actions, self.planned), ([], [], []))
        said = self.out.getvalue()
        self.assertLess(said.index(folder.name), said.index("not on firmware"))

    def test_the_backup_command_only_copies(self):
        self.assertEqual(self.main("backup"), 0)
        (folder,) = self.copies()
        self.assertEqual(self.files(folder), CONFIG)
        self.assertEqual((self.p.writes, self.p.actions, self.p.restarts, self.planned), ([], [], [], []))
        self.assertIn(folder.name, self.out.getvalue())

    def test_the_backup_command_works_on_any_firmware_and_during_a_print(self):
        self.p.firmware_0204, self.p.state = False, "printing"
        self.assertEqual(self.main("backup"), 0)
        self.assertEqual(len(self.copies()), 1)

    def test_an_unchanged_configuration_is_not_copied_again(self):
        self.main("backup")
        first = self.copies()
        self.main("backup")
        self.assertEqual(self.copies(), first)
        self.p.config["printer.cfg"] = b"[printer]\r\n# calibrated again\r\n"
        self.main("backup")
        self.assertEqual(len(self.copies()), 2)
        self.assertEqual(self.files(first[0]), CONFIG)  # the earlier copy stays as it was

    def test_without_a_copy_nothing_is_done(self):
        def broken():
            raise install.InstallError("printer command failed")
        self.p.config_files = broken
        self.assertEqual(self.main("install"), 1)
        self.assertEqual((self.p.writes, self.p.actions, self.planned, self.copies()), ([], [], [], []))

    def test_a_copy_that_cannot_be_written_stops_the_installer(self):
        install.BACKUPS.parent.mkdir(exist_ok=True)
        install.BACKUPS.write_bytes(b"a file where the folder should be")
        self.assertEqual(self.main("install"), 1)
        self.assertIn("could not save the copy of your configuration", self.out.getvalue())
        self.assertEqual(self.planned, [])

    def test_a_printer_without_that_folder_still_gets_the_normal_answer(self):
        self.p.config, self.p.firmware_0204 = {}, False
        self.assertEqual(self.main("install"), 1)
        self.assertIn("not on firmware", self.out.getvalue())
        self.assertEqual(self.copies(), [])
        self.assertEqual(self.main("backup"), 1)

    def test_the_usb_advice_names_the_copy(self):
        def refuse(*a, **kw):
            raise install.InstallError("these files are not QIDI's: x" + install.OTHER_MODS_HINT)
        install.show_plan = refuse
        self.assertEqual(self.main("install"), 1)
        (folder,) = self.copies()
        after = self.out.getvalue().split("STOPPED:")[1]
        self.assertIn(folder.name, after)
        self.assertIn("replaces your configuration", after)

    def test_a_copy_is_not_taken_for_an_install_backup(self):
        self.main("backup")
        self.assertEqual(install.host_backups("h", install.BACKUPS), [])


class ReadingTest(unittest.TestCase):
    def printer(self, members):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as tar:
            for name, data in members:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        p = install.SSHPrinter.__new__(install.SSHPrinter)
        self.asked = []
        p._run = lambda command, **kw: self.asked.append((command, kw)) or (raw.getvalue() if members else b"")
        return p

    def test_the_whole_folder_is_read_as_root_in_one_command(self):
        p = self.printer([("./printer.cfg", b"a"), ("./klipper-macros-qd/m.cfg", b"b")])
        self.assertEqual(p.config_files(), {"printer.cfg": b"a", "klipper-macros-qd/m.cfg": b"b"})
        ((command, kw),) = self.asked
        self.assertIn("/home/qidi/printer_data/config", command)
        self.assertTrue(kw.get("sudo"))  # some files there are readable by their owner only

    def test_names_that_would_leave_the_folder_are_skipped(self):
        p = self.printer([("../evil", b"x"), ("/etc/evil", b"x"), ("./a/../../evil", b"x"), ("./ok.cfg", b"y")])
        self.assertEqual(p.config_files(), {"ok.cfg": b"y"})

    def test_no_folder_means_no_files(self):
        self.assertEqual(self.printer([]).config_files(), {})


if __name__ == "__main__":
    unittest.main()
