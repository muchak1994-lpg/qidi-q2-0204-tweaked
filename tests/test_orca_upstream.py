#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Look at OrcaSlicer's own Q2 profile before a release (needs the internet, so it is skipped unless asked for).

Our "(Tweaked)" machine profiles set only z_hop_types and before_layer_change_gcode; the end G-code is OrcaSlicer's own,
and the chamber fan is switched off by the printer (module chamber-fan-off-at-end). If OrcaSlicer starts to set one of
these itself, our copy would override its own; this test then says so.

Run:  Q2_CHECK_ORCA=1 python tests/test_orca_upstream.py          (the newest OrcaSlicer, branch main)
      Q2_CHECK_ORCA=v2.5.4 python tests/test_orca_upstream.py     (one release)
"""
import json
import os
import unittest
import urllib.parse
import urllib.request

WANT = os.environ.get("Q2_CHECK_ORCA", "")
REF = "main" if WANT in ("", "1") else WANT
RAW = "https://raw.githubusercontent.com/SoftFever/OrcaSlicer/%s/resources/profiles/Qidi/machine/%s.json"


def profile(name):
    with urllib.request.urlopen(RAW % (REF, urllib.parse.quote(name)), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def chain(name):
    """The profile and the ones it inherits from, nearest first."""
    out = []
    while name:
        data = profile(name)
        out.append((name, data))
        name = data.get("inherits")
    return out


@unittest.skipUnless(WANT, "needs the internet: Q2_CHECK_ORCA=1")
class OrcaQ2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chain = chain("Qidi Q2 0.4 nozzle")

    def first(self, key):
        for name, data in self.chain:
            if key in data:
                return name, data[key]
        return None, None

    def test_orca_does_not_set_the_layer_change_code_itself(self):
        name, value = self.first("before_layer_change_gcode")
        self.assertFalse(value, "OrcaSlicer %s now sets before_layer_change_gcode in %s: our profile overrides it" % (REF, name))

    def test_orca_does_not_set_the_z_hop_type_itself_other_than_what_we_know(self):
        name, value = self.first("z_hop_types")
        self.assertEqual(value, ["Auto Lift"], "%s: z_hop_types is now %r in %s" % (REF, value, name))

    def test_orcas_end_gcode_calls_print_end_and_leaves_the_chamber_fan_to_the_printer(self):
        name, value = self.first("machine_end_gcode")
        self.assertIn("PRINT_END", value, "%s: no PRINT_END in the end G-code of %s" % (REF, name))
        self.assertNotIn("M106 P3", value)


if __name__ == "__main__":
    unittest.main()
