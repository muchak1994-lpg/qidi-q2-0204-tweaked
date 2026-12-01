#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""drying-lower-no-rehome: "Lower the bed" of the filament drying homes only when an axis is not homed.

QIDI's prepare_filament_dry always runs G28 first. The edit is taken from the module (QIDI's file is never needed) and
both versions are rendered with jinja2 using Klipper's delimiters. Rendering tests are skipped without jinja2.
"""
import json
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "drying-lower-no-rehome" / "module.json"
TARGET = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
STOCK = ["G28", "G1 Y260 F12000", "G1 Z200 F480"]
HOMED = ["SAVE_GCODE_STATE NAME=_TWEAKED_LOWER", "G90", "G1 Z200 F480", "G1 Y260 F12000",
         "RESTORE_GCODE_STATE NAME=_TWEAKED_LOWER"]


def module():
    return json.loads(MODULE.read_text(encoding="utf-8"))


def edit():
    (pair,) = module()["files"][TARGET]["edits"]
    return pair


def commands(text, homed):
    env = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                             variable_end_string="}")
    out = env.from_string(text).render(printer={"toolhead": {"homed_axes": homed}},
                                       action_respond_info=lambda m: "")
    lines = [line.strip() for line in out.split("\n")]
    return [line for line in lines if line and not line.startswith("#")]


class ModuleTests(unittest.TestCase):
    def test_the_replaced_text_is_qidis_three_moves(self):
        old, _ = edit()
        self.assertEqual([line.strip() for line in old.split("\n") if line.strip()], STOCK)

    def test_klipper_is_restarted_and_the_module_is_on_by_default(self):
        self.assertEqual(module()["restart"], ["klipper"])
        self.assertTrue(module().get("default", True))
        self.assertEqual(list(module()["files"]), [TARGET])


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class RenderTests(unittest.TestCase):
    def test_with_all_axes_homed_the_bed_goes_down_first_and_nothing_is_homed(self):
        got = commands(edit()[1], "xyz")
        self.assertEqual([line for line in got if not line.startswith("RESPOND")], HOMED)

    def test_the_console_says_that_homing_was_left_out(self):
        got = commands(edit()[1], "xyz")
        self.assertEqual(len([line for line in got if line.startswith("RESPOND MSG=")]), 1)
        # Klipper cuts a G-code line at ';' and '#'
        self.assertFalse([line for line in got if ";" in line or "#" in line])

    def test_with_any_axis_not_homed_it_is_qidis_sequence(self):
        for homed in ("", "x", "y", "z", "xy", "xz", "yz"):
            with self.subTest(homed=homed):
                self.assertEqual(commands(edit()[1], homed), STOCK)


if __name__ == "__main__":
    unittest.main()
