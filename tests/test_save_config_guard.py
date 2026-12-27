#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""save-config-guard: a damaged saved-settings block is never written over (27.12.2026, QIDI_Q2 #49).

Runs the real PrinterConfig of the stock and of the patched configfile.py on temporary printer.cfg files
(needs the unpacked stock tree in work/stock).
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = "/home/qidi/klipper/klippy/configfile.py"
STOCK = ROOT / "work" / "stock" / "files" / FILE.lstrip("/")

REGULAR = "[extruder]\ncontrol: pid\npid_kp: 1.0\n\n"
HEADER = ("#*# <---------------------- SAVE_CONFIG ---------------------->\n"
          "#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n"
          "#*#\n")
GOOD = REGULAR + HEADER + "#*# [input_shaper]\n#*# shaper_freq_x = 65.0\n"
NO_BLOCK = REGULAR
BAD = {
    "a line without the space": REGULAR + HEADER + "#*# [input_shaper]\n#*#shaper_freq_x = 65.0\n",
    "a line without the prefix": REGULAR + HEADER + "#*# [input_shaper]\nshaper_freq_x = 65.0\n",
    "an empty line inside the block": REGULAR + HEADER + "#*# [input_shaper]\n\n#*# shaper_freq_x = 65.0\n",
    "a prefixed line above the block": REGULAR + "#*# stray\n" + HEADER + "#*# [input_shaper]\n",
}


class CommandError(Exception):
    pass


class Gcode:
    error = CommandError

    def __init__(self):
        self.restarts = []
        self.said = []

    def register_command(self, *args, **kwargs):
        pass

    def request_restart(self, how):
        self.restarts.append(how)

    def respond_info(self, msg, log=True):
        self.said.append(msg)


class State:
    """virtual_sdcard, pause_resume and heaters in one."""

    def __init__(self, printing=False, paused=False):
        self.printing, self.is_paused, self.switched_off = printing, paused, 0

    def is_active(self):
        return self.printing

    def turn_off_all_heaters(self):
        self.switched_off += 1


class Printer:
    def __init__(self, cfg, state):
        self.cfg = cfg
        self.gcode = Gcode()
        self.gcode.state = state

    def lookup_object(self, name, default=None):
        return self.gcode if name == "gcode" else self.gcode.state

    def get_start_args(self):
        return {"config_file": str(self.cfg)}


def source(patched):
    raw = STOCK.read_bytes()
    spec = json.loads((ROOT / "modules" / "save-config-guard" / "module.json").read_text(encoding="utf-8"))["files"][FILE]
    assert hashlib.sha256(raw).hexdigest() == spec["stock_sha256"]
    text = raw.decode("utf-8")
    for old, new in spec["edits"] if patched else []:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


class SaveConfigGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not STOCK.is_file():
            raise unittest.SkipTest("stock configfile.py is not unpacked on this computer")

    def save(self, content, command, patched=True, **state):
        """Run one save command; returns (files in the folder, printer.cfg text, gcode, raised error)."""
        ns = {"__name__": "configfile"}
        exec(compile(source(patched), "configfile.py", "exec"), ns)
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "printer.cfg"
            cfg.write_bytes(content.encode())
            printer = Printer(cfg, State(**state))
            config = ns["PrinterConfig"](printer)
            config.autosave = config._build_config_wrapper("[extruder]\ncontrol = pid\npid_kp = 35.0\n", str(cfg))
            raised = None
            try:
                getattr(config, command)(printer.gcode)
            except CommandError as e:
                raised = e
            return sorted(p.name for p in Path(folder).iterdir()), cfg.read_bytes(), printer.gcode, raised

    def test_stock_really_writes_behind_a_damaged_block(self):
        for command in ("cmd_SAVE_CONFIG", "cmd_SAVE_CONFIG_QD"):
            _, data, _, raised = self.save(BAD["a line without the space"], command, patched=False)
            self.assertIsNone(raised)
            self.assertIn(b"#control: pid", data)
            self.assertEqual(data.count(b"DO NOT EDIT"), 2)

    def test_save_config_refuses_and_leaves_the_file(self):
        for why, content in BAD.items():
            with self.subTest(why):
                files, data, gcode, raised = self.save(content, "cmd_SAVE_CONFIG")
                self.assertIn("damaged", str(raised))
                self.assertEqual(data, content.encode())
                self.assertEqual(files, ["printer.cfg"])
                self.assertEqual(gcode.restarts, [])

    def test_a_refused_save_ends_the_heating_only_when_nothing_prints(self):
        bad = BAD["a line without the space"]
        for state, times in (({}, 1), ({"printing": True}, 0), ({"paused": True}, 0)):
            with self.subTest(state):
                _, _, gcode, raised = self.save(bad, "cmd_SAVE_CONFIG", **state)
                self.assertEqual(gcode.state.switched_off, times)
                self.assertEqual("switched off" in str(raised), bool(times))
        for content, command in ((bad, "cmd_SAVE_CONFIG_QD"), (GOOD, "cmd_SAVE_CONFIG")):
            with self.subTest(command):
                self.assertEqual(self.save(content, command)[2].state.switched_off, 0)

    def test_save_config_qd_warns_and_lets_the_print_go_on(self):
        for why, content in BAD.items():
            with self.subTest(why):
                files, data, gcode, raised = self.save(content, "cmd_SAVE_CONFIG_QD")
                self.assertIsNone(raised)
                self.assertIn("damaged", gcode.said[0])
                self.assertEqual(data, content.encode())
                self.assertEqual(files, ["printer.cfg"])

    def test_a_file_the_stock_bug_has_doubled_already_is_left_alone(self):
        doubled = self.save(BAD["a line without the space"], "cmd_SAVE_CONFIG", patched=False)[1]
        self.assertEqual(doubled.count(b"DO NOT EDIT"), 2)
        for command in ("cmd_SAVE_CONFIG", "cmd_SAVE_CONFIG_QD"):
            files, data, _, _ = self.save(doubled.decode(), command)
            self.assertEqual((files, data), (["printer.cfg"], doubled))

    def test_healthy_files_are_saved_as_before(self):
        for content in (GOOD, NO_BLOCK, GOOD.replace("\n", "\r\n")):
            for command in ("cmd_SAVE_CONFIG", "cmd_SAVE_CONFIG_QD"):
                with self.subTest(command=command, content=content[-30:]):
                    files, data, gcode, raised = self.save(content, command)
                    stock_data = self.save(content, command, patched=False)[1]
                    self.assertIsNone(raised)
                    self.assertEqual(gcode.said, [])
                    self.assertEqual(data, stock_data)
                    self.assertIn(b"#*# pid_kp = 35.0", data)
                    self.assertEqual(len(files), 2)     # the new file and the backup


if __name__ == "__main__":
    unittest.main()
