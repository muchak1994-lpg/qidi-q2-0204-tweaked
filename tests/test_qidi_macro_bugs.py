#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Module qidi-macro-bugs: M204 without its values, and the Box motor name in PAUSE."""
import json
import os
import unittest

try:
    import jinja2
except ImportError:
    jinja2 = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "modules", "qidi-macro-bugs", "module.json"), encoding="utf-8") as fh:
    PAUSE, M204 = list(json.load(fh)["files"].values())[0]["edits"]


@unittest.skipUnless(jinja2, "needs jinja2")
class MacroBugsTest(unittest.TestCase):
    def render(self, text, **values):
        env = jinja2.Environment("{%", "%}", "{", "}")    # as Klipper does
        return [l.strip() for l in env.from_string(text).render(**values).splitlines()
                if l.strip() and not l.strip().startswith("#")]

    def test_m204_with_values_works_as_before(self):
        for params, want in (({"S": "5000"}, "5000.0"), ({"P": "4000", "T": "8000"}, "4000.0"),
                             ({"S": "9000", "P": "3000", "T": "5000"}, "3000.0")):
            self.assertEqual(self.render(M204[1], params=params)[0], "SET_VELOCITY_LIMIT ACCEL=%s" % want)

    def test_m204_without_values_changes_nothing(self):
        for params in ({}, {"P": "4000"}, {"T": "4000"}):
            out = self.render(M204[1], params=params)
            self.assertEqual(len(out), 1, out)
            self.assertTrue(out[0].startswith("RESPOND MSG="), out)

    def test_pause_names_the_box_motor_by_its_slot(self):
        self.assertEqual(self.render(PAUSE[1], slot_sync="slot2"), ["SET_STEPPER_ENABLE STEPPER=slot2 enable=0"])


if __name__ == "__main__":
    unittest.main()
