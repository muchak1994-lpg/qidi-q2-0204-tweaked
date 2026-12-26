#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""X/Y motor driver temperature guard (q2_driver_temp.cfg), rendered the way Klipper renders a macro.

The tick (delayed_gcode, every 2 s) is rendered with jinja2 against a fake `printer`; the G-code it prints is read back.
Skipped when jinja2 is not installed. The readings below are from a real 5 h PETG print of 21.12.2026 (X driver): the
value drops 4-7 C about once per layer, which a counter must not take for cooling down.
"""
import ast
import copy
import shlex
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_macros import dedent, jinja2, sections  # noqa: E402

CFG = ROOT / "modules" / "driver-temp-guard" / "files" / "q2_driver_temp.cfg"
TICK = "delayed_gcode _TWEAKED_DRIVER_GUARD_TICK"
MACRO = "gcode_macro _TWEAKED_DRIVER_GUARD"

# X driver, one reading a second, a print of 21.12.2026 (the highest reading of that day was 74.55 C)
REAL_X = [72.21, 67.92, 71.56, 71.95, 71.82, 71.43, 71.82, 67.40, 72.08, 73.25, 71.30, 68.05, 72.34, 74.55, 69.09, 71.95]


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class DriverGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Klipper's config reader cuts every line at "#" or ";" before Jinja sees it, inside gcode too
        text = CFG.read_text(encoding="utf-8").split("\n")
        cls.cfg = sections("\n".join(l.split("#", 1)[0].split(";", 1)[0] for l in text))
        env = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                                 variable_end_string="}", extensions=["jinja2.ext.do"], undefined=jinja2.Undefined)
        cls.tick = env.from_string(dedent(cls.cfg[TICK]["gcode"]))
        env.from_string(dedent(cls.cfg[MACRO]["gcode"]))        # the status macro must compile too
        cls.defaults = {k[len("variable_"):]: ast.literal_eval(v)
                        for k, v in cls.cfg[MACRO].items() if k.startswith("variable_")}

    def setUp(self):
        self.state = copy.deepcopy(self.defaults)
        self.notify = {"reason": ""}
        self.printer = {"print_stats": {"state": "printing"}, "gcode_macro _TWEAKED_NOTIFY": self.notify}
        self.gcode = []

    def tick_once(self, x=None, y=None):
        self.printer["gcode_macro _TWEAKED_DRIVER_GUARD"] = self.state
        self.printer["tmc2240 stepper_x"] = {"temperature": x}
        self.printer["tmc2240 stepper_y"] = {"temperature": y}
        lines = [l.strip() for l in self.tick.render(printer=self.printer).split("\n") if l.strip()]
        self.gcode += lines
        for line in lines:
            if line.startswith("SET_GCODE_VARIABLE"):
                p = dict(a.split("=", 1) for a in shlex.split(line)[1:])
                target = self.state if p["MACRO"] == "_TWEAKED_DRIVER_GUARD" else self.notify
                target[p["VARIABLE"]] = ast.literal_eval(p["VALUE"])
            if line == "PAUSE":
                self.printer["print_stats"]["state"] = "paused"
        return lines

    def feed(self, readings, y=65.0, times=1):
        for _ in range(times):
            for x in readings:
                self.tick_once(x, y)

    def count(self, start):
        return len([l for l in self.gcode if l.startswith(start)])

    def phone(self):
        return self.count("RUN_SHELL_COMMAND CMD=q2_notify")

    def console(self):
        return [l for l in self.gcode if l.startswith("RESPOND")]

    def test_thresholds(self):
        self.assertEqual((self.defaults["warn"], self.defaults["pause"]), (100.0, 110.0))

    def test_the_next_tick_is_scheduled_first(self):
        self.assertEqual(self.tick_once(70, 65)[0], "UPDATE_DELAYED_GCODE ID=_TWEAKED_DRIVER_GUARD_TICK DURATION=2")

    def test_a_real_print_says_nothing(self):
        self.feed(REAL_X, times=20)
        self.assertEqual((self.console(), self.phone(), self.count("PAUSE")), ([], 0, 0))

    def test_one_spike_says_nothing(self):
        self.feed([72.0, 140.0, 72.0, 72.0], times=5)
        self.assertEqual((self.console(), self.count("PAUSE")), ([], 0))

    def test_above_the_warning_limit_one_warning_and_no_pause_despite_the_dips(self):
        self.feed([x + 31.0 for x in REAL_X], times=10)          # 98.4 .. 105.55, the dips below 100
        self.assertEqual(self.count("PAUSE"), 0)
        self.assertEqual(len(self.console()), 1)
        self.assertNotIn("TYPE=error", self.console()[0])        # a warning is not a red line
        self.assertIn("X motor driver", self.console()[0])
        self.assertEqual(self.phone(), 1)

    def test_above_the_pause_limit_one_pause_with_a_red_line_and_the_reason_for_the_phone(self):
        self.feed([x + 42.0 for x in REAL_X], times=10)          # 109.4 .. 116.55, two dips below 110
        self.assertEqual(self.count("PAUSE"), 1)
        self.assertEqual(self.notify["reason"], "driver")
        self.assertEqual(len([l for l in self.console() if "TYPE=error" in l]), 1)
        self.assertLess(self.gcode.index([l for l in self.gcode if "VARIABLE=reason" in l][0]), self.gcode.index("PAUSE"))

    def test_no_second_pause_after_resume_until_the_driver_has_cooled(self):
        self.feed([115.0] * 10)
        self.printer["print_stats"]["state"] = "printing"       # the user presses Resume, still hot
        self.feed([115.0] * 30)
        self.assertEqual(self.count("PAUSE"), 1)
        self.feed([97.0] * 30)                                   # cooler, but not below the re-arm limit
        self.feed([115.0] * 10)
        self.assertEqual(self.count("PAUSE"), 1)
        self.feed([90.0] * 10)                                   # cooled
        self.feed([115.0] * 10)
        self.assertEqual(self.count("PAUSE"), 2)

    def test_the_y_driver_alone_is_named(self):
        for _ in range(10):
            self.tick_once(70.0, 104.0)
        self.assertIn("Y motor driver", self.console()[0])

    def test_no_pause_when_nothing_prints(self):
        for state in ("standby", "paused", "complete"):
            self.setUp()
            self.printer["print_stats"]["state"] = state
            self.feed([115.0] * 10)
            self.assertEqual(self.count("PAUSE"), 0, state)
            self.assertEqual(len(self.console()), 1, state)       # still warned

    def test_a_print_that_starts_while_already_hot_is_paused(self):
        self.printer["print_stats"]["state"] = "standby"
        self.feed([115.0] * 10)
        self.printer["print_stats"]["state"] = "printing"
        self.feed([115.0] * 3)
        self.assertEqual(self.count("PAUSE"), 1)

    def test_no_reading_while_the_motors_are_off(self):
        for _ in range(10):
            self.tick_once(None, None)
        self.assertEqual((self.console(), self.count("PAUSE")), ([], 0))

    def test_a_driver_that_is_not_there_is_skipped(self):
        for _ in range(10):
            self.tick_once(115.0, None)
            del self.printer["tmc2240 stepper_y"]
        self.assertEqual(self.count("PAUSE"), 1)

    def test_without_phone_notifications_it_still_warns_and_pauses(self):
        del self.printer["gcode_macro _TWEAKED_NOTIFY"]
        self.feed([115.0] * 10)
        self.assertEqual((self.phone(), self.count("PAUSE")), (0, 1))
        self.assertFalse([l for l in self.gcode if "_TWEAKED_NOTIFY" in l])

    def test_the_phone_message_has_the_nine_fields_of_the_sender(self):
        self.feed([x + 31.0 for x in REAL_X], times=10)
        line = [l for l in self.gcode if l.startswith("RUN_SHELL_COMMAND")][0]
        p = dict(a.split("=", 1) for a in shlex.split(line)[1:])     # Klipper's own parsing of the line
        args = shlex.split(p["PARAMS"])                              # gcode_shell_command splits once more
        self.assertEqual(args[0], "--tsv")
        self.assertEqual(len(args[1].split("\t")), 9)


if __name__ == "__main__":
    unittest.main()
