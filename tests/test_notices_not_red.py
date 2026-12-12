#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Red in Fluidd's console means an error. A notice that needs a window on the printer screen still has to send the red
line (only that opens the window), so a console filter hides its copy and a plain line says the same.
Skipped parts need jinja2.
"""
import json
import re
import sys
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notify_macros import sections, dedent  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODS = ROOT / "modules"
NOTICES = (
    ("maintenance-reminders/files/q2_maint.cfg", "delayed_gcode _TWEAKED_MAINT_REMIND_SHORT",
     "gcode_macro _TWEAKED_MAINT", {"short_due": 1}),
    ("maintenance-reminders/files/q2_maint.cfg", "delayed_gcode _TWEAKED_MAINT_REMIND_LONG",
     "gcode_macro _TWEAKED_MAINT", {"long_due": 1}),
    ("end-guard/files/q2_end_guard.cfg", "delayed_gcode _TWEAKED_END_GUARD_POPUP",
     "gcode_macro _TWEAKED_END_GUARD", {"hold": 1}),
)


def shipped():
    m = json.loads((MODS / "fluidd-console-filters" / "module.json").read_text(encoding="utf-8"))
    return json.loads(m["actions"][0][1])


def hidden(line):
    for f in shipped():
        if f.get("type") == "expression":
            if re.search(f["value"], line):
                return True
        elif f["value"].lower() in line.lower():
            return True
    return False


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class NoticesNotRedTest(unittest.TestCase):
    def responds(self, cfg, section, macro, due):
        parsed = sections((MODS / cfg).read_text(encoding="utf-8"))
        env = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                                 variable_end_string="}", extensions=["jinja2.ext.do"])
        values = {"short_h": 100, "long_h": 300, "hold_seconds": 300}
        values.update(due)
        printer = {macro: values, "print_stats": {"state": "complete"}}
        text = env.from_string(dedent(parsed[section]["gcode"])).render(printer=printer, params={})
        return [l.strip() for l in text.split("\n") if l.strip().startswith("RESPOND")]

    def test_each_notice_opens_the_window_and_shows_one_plain_line(self):
        for case in NOTICES:
            lines = self.responds(*case)
            self.assertEqual(len(lines), 2, case[1])
            red = re.fullmatch(r'RESPOND TYPE=error MSG="(.+)"', lines[0])
            plain = re.fullmatch(r'RESPOND MSG="(.+)"', lines[1])
            self.assertTrue(red and plain, lines)
            self.assertTrue(hidden("!! " + red.group(1)), "red copy stays visible: " + red.group(1))
            self.assertFalse(hidden("echo: " + plain.group(1)), "plain line is hidden: " + plain.group(1))
            self.assertNotIn(";", plain.group(1))

    def test_real_errors_stay_red(self):
        for line in ("!! Tweaked update: not while a heater is on.", "!! Tweaked update: not while a print is running or paused.",
                     "!! Move out of range: 0.000 280.000 10.000 [0.000]", "!! Heater extruder not heating at expected rate"):
            self.assertFalse(hidden(line), line)


class ReleasedFilterListTest(unittest.TestCase):
    def test_an_update_from_fluidd_replaces_the_filter_of_release_1_4_6(self):
        """update-notice changes the saved list only when outdated() says an older value of ours is there."""
        sys.path.insert(0, str(ROOT / "tools"))
        import console_filters
        released = 'RESPOND TYPE=error MSG="New TWEAKED version|!! New TWEAKED version|RESPOND MSG="Tweaked update'
        saved = [{"id": "tweaked-update-echo", "enabled": True, "name": "Hide update notice commands",
                  "type": "expression", "value": released}]
        wanted = shipped()
        self.assertTrue(console_filters.outdated(saved, wanted))
        new = {f["id"]: f for f in console_filters.merged(json.dumps(saved), wanted)}
        self.assertEqual(new["tweaked-update-echo"]["value"],
                         next(w for w in wanted if w["id"] == "tweaked-update-echo")["value"])

    def test_the_screen_filter_of_release_1_4_6_learns_the_wake_up_word_in_an_update_from_fluidd(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import console_filters
        released = "SMART_STATUS MODE=|SMART_STATUS state updated|// Light sync:"
        saved = [{"id": "tweaked-smart-status-echo", "enabled": False, "name": "Hide screen and light status",
                  "type": "expression", "value": released}]
        wanted = shipped()
        self.assertTrue(console_filters.outdated(saved, wanted))
        new = {f["id"]: f for f in console_filters.merged(json.dumps(saved), wanted)}["tweaked-smart-status-echo"]
        self.assertTrue(re.search(new["value"], "// q2_wake_screen"))
        self.assertFalse(new["enabled"])   # a switch the user turned off stays off

    def test_the_screen_filter_also_hides_the_quiet_wake_word_and_the_released_value_learns_it(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import console_filters
        released = "SMART_STATUS MODE=|SMART_STATUS state updated|// Light sync:|q2_wake_screen"
        saved = [{"id": "tweaked-smart-status-echo", "enabled": True, "name": "Hide screen and light status",
                  "type": "expression", "value": released}]
        wanted = shipped()
        self.assertTrue(console_filters.outdated(saved, wanted))
        new = {f["id"]: f for f in console_filters.merged(json.dumps(saved), wanted)}["tweaked-smart-status-echo"]
        for line in ("// q2_quiet_wake", "RESPOND TYPE=command MSG=q2_quiet_wake", "// q2_wake_screen"):
            self.assertTrue(re.search(new["value"], line), line)


if __name__ == "__main__":
    unittest.main()
