#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""chamber-fan-off-at-end: the chamber circulation fan (M106 P3) goes off when a print ends.

QIDI's PRINT_END has the line commented out (CANCEL_PRINT has it). OrcaSlicer sends nothing for this fan when the filament's
air filtration is off, and the printer itself switches it on at the print start - so after a finished print it kept running
(read from the G-code of a PETG print, 15.12.2026). The line moved from the Orca profiles "(Tweaked)" into the printer, so
that Orca's own end G-code is used as it is, and every slicer gets the same result.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import install  # noqa: E402

CFG = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
MOD_FILE = ROOT / "modules/chamber-fan-off-at-end/module.json"

QIDI = ("[gcode_macro PRINT_END]\ngcode:\n"
        "    M400\n    CLEAR_PAUSE\n    M106 P2 S0\n    M106 P0 S0\n"
        "    M106 P4 S0                                                     # 关闭空调\n"
        "    # M106 P3 S0\n    DISABLE_BOX_HEATER\n    \n    M104 S0\n"
        "\n[gcode_macro CANCEL_PRINT]\ngcode:\n"
        "    M400\n    M106 P2 S0\n    M106 P0 S0\n    M106 P3 S0\n    M106 P4 S0\n").encode("utf-8")


def macro(data, name):
    text = data.decode("utf-8")
    start = text.index("[gcode_macro %s]" % name)
    end = text.find("\n[", start + 1)
    return text[start:end if end > 0 else len(text)]


def commands(text, word):
    return [l.split("#")[0].strip() for l in text.splitlines() if l.split("#")[0].strip() == word]


class ChamberFanAtTheEndTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = json.loads(MOD_FILE.read_text(encoding="utf-8"))
        cls.spec = cls.mod["files"][CFG]

    def apply(self, data):
        return build.apply_edits(data, self.spec["edits"], "chamber-fan-off-at-end", any_eol=True)

    def test_print_end_switches_the_chamber_fan_off_once(self):
        end = macro(self.apply(QIDI), "PRINT_END")
        self.assertEqual(commands(end, "M106 P3 S0"), ["M106 P3 S0"])

    def test_the_line_is_where_qidis_commented_line_was(self):
        lines = macro(self.apply(QIDI), "PRINT_END").splitlines()
        i = [n for n, l in enumerate(lines) if l.split("#")[0].strip() == "M106 P3 S0"][0]
        self.assertEqual(lines[i + 1].strip(), "DISABLE_BOX_HEATER")
        self.assertTrue(lines[i - 1].lstrip().startswith("M106 P4 S0"))

    def test_nothing_else_changes(self):
        before, after = QIDI.decode("utf-8").splitlines(), self.apply(QIDI).decode("utf-8").splitlines()
        self.assertEqual(len(after), len(before))
        changed = [(b, a) for b, a in zip(before, after) if b != a]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0][0].strip(), "# M106 P3 S0")
        self.assertEqual(macro(self.apply(QIDI), "CANCEL_PRINT"), macro(QIDI, "CANCEL_PRINT"))

    def test_taken_out_completely_on_uninstall(self):
        self.assertEqual(install.strip_config_edits(self.apply(QIDI), [self.mod], CFG), QIDI)


class OrcaProfilesUseOrcasEndGcodeTest(unittest.TestCase):
    """The "(Tweaked)" machine profiles no longer carry a copy of the end G-code: Orca's own is inherited."""

    def test_no_end_gcode_in_the_machine_profiles(self):
        files = sorted((ROOT / "orca-profiles" / "machine").glob("*(Tweaked).json"))
        self.assertEqual(len(files), 4)
        for f in files:
            with self.subTest(f.name):
                self.assertNotIn("machine_end_gcode", json.loads(f.read_text(encoding="utf-8")))

    def test_what_the_profiles_still_set(self):
        for f in sorted((ROOT / "orca-profiles" / "machine").glob("*(Tweaked).json")):
            with self.subTest(f.name):
                data = json.loads(f.read_text(encoding="utf-8"))
                self.assertEqual(data["z_hop_types"], ["Normal Lift"])
                self.assertIn("M106 P3 S255", data["before_layer_change_gcode"])


if __name__ == "__main__":
    unittest.main()
