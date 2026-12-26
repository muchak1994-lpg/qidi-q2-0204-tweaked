#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""idle-timeout-drying: the console says "turning off heaters" only when something was heating.

Any later activity (a switch of the case light is enough) starts Klipper's idle timeout again, so its G-code also runs
on a printer that is cold already. The [idle_timeout] section of module.json is rendered with Klipper's delimiters
against a fake `printer`. Skipped parts need jinja2.
"""
import json
import sys
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import build  # noqa: E402
import install  # noqa: E402
from test_notify_macros import sections, dedent  # noqa: E402

CFG = "/home/qidi/printer_data/config/printer.cfg"


def module(ident):
    return json.loads((ROOT / "modules" / ident / "module.json").read_text(encoding="utf-8"))


MOD = module("idle-timeout-drying")
SPEC = MOD["files"][CFG]
ALWAYS = ["M106 S0", "M106 P4 S0", "M104 S0", "M140 S0", "M141 S0", "DISABLE_BOX_HEATER", "M84"]
PAUSED = [line for line in ALWAYS if line != "M106 P4 S0"]  # the Polar Cooler stays as it is in a pause
IDLE, PAUSE = "M118 Idle timeout: turning off heaters", "M118 Pause timeout: turning off heaters"
Q2 = ("extruder", "heater_bed", "heater_generic chamber")
BOXES = tuple("heater_generic heater_box%d" % n for n in range(1, 5))

# the section as the releases up to 1.4.6 write it: what a printer with Tweaked has now
RELEASED = [[SPEC["edits"][0][0],
             "[idle_timeout]\ntimeout: 300            \ngcode:                   \n"
             "    {% if printer['pause_resume'].is_paused %}\n        M118 Pause timeout: turning off heaters\n"
             "    {% else %}\n        M118 Idle timeout: turning off heaters\n    {% endif %}\n"
             "    #PRINT_END              \n    M106 S0                \n    M104 S0               \n"
             "    M140 S0                \n    M141 S0                 \n    DISABLE_BOX_HEATER     \n    M84\n\n\n"]]


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class MessageOnlyWhenSomethingHeatedTest(unittest.TestCase):
    def run_idle(self, heaters=Q2, targets=None, paused=False, temperature=21.0):
        """The commands Klipper would run: rendered whole, before the first of them runs; comments cut off."""
        body = sections(SPEC["edits"][0][1])["idle_timeout"]["gcode"]
        body = "\n".join(line.split("#")[0].rstrip() for line in body.split("\n"))
        env = jinja2.Environment("{%", "%}", "{", "}")
        printer = {"heaters": {"available_heaters": list(heaters)}, "pause_resume": {"is_paused": paused}}
        for name in heaters:
            printer[name] = {"temperature": temperature, "target": (targets or {}).get(name, 0.0)}
        text = env.from_string(dedent(body)).render(printer=printer)
        return [line.strip() for line in text.split("\n") if line.strip()]

    def test_nothing_heating_no_message_and_everything_else_still_runs(self):
        for paused in (False, True):
            self.assertEqual(self.run_idle(paused=paused), PAUSED if paused else ALWAYS)

    def test_a_warm_printer_that_is_only_cooling_down_gets_no_message(self):
        self.assertEqual(self.run_idle(temperature=90.0), ALWAYS)

    def test_nozzle_bed_or_chamber_heating_is_told(self):
        for name in Q2:
            self.assertEqual(self.run_idle(targets={name: 60.0}), [IDLE] + ALWAYS, name)
            self.assertEqual(self.run_idle(targets={name: 60.0}, paused=True), [PAUSE] + PAUSED, name)

    def test_a_qidi_box_heater_is_told(self):
        for name in BOXES:
            self.assertEqual(self.run_idle(heaters=Q2 + BOXES, targets={name: 45.0}), [IDLE] + ALWAYS, name)
            self.assertEqual(self.run_idle(heaters=Q2 + BOXES, targets={name: 45.0}, paused=True),
                             [PAUSE] + PAUSED, name)

    def test_cold_boxes_give_no_message(self):
        self.assertEqual(self.run_idle(heaters=Q2 + BOXES), ALWAYS)

    def test_chamber_drying_which_heats_bed_and_chamber_is_told_once(self):
        targets = {"heater_bed": 70.0, "heater_generic chamber": 55.0}
        self.assertEqual(self.run_idle(targets=targets), [IDLE] + ALWAYS)

    def test_the_list_of_heaters_may_name_one_that_has_no_status(self):
        """A template error would stop the whole section: the heaters would stay on."""
        body = sections(SPEC["edits"][0][1])["idle_timeout"]["gcode"]
        body = "\n".join(line.split("#")[0].rstrip() for line in body.split("\n"))
        printer = {"heaters": {"available_heaters": ["heater_generic gone"]}, "pause_resume": {"is_paused": False}}
        text = jinja2.Environment("{%", "%}", "{", "}").from_string(dedent(body)).render(printer=printer)
        self.assertEqual([line.strip() for line in text.split("\n") if line.strip()], ALWAYS)


class PolarCoolerTest(unittest.TestCase):
    def test_the_section_before_the_cooler_line_is_listed_as_an_earlier_version(self):
        before = [s for s in SPEC["previous"] if "q2-idle-message" in s[0][1] and "M106 P4" not in s[0][1]]
        self.assertEqual(len(before), 1)


class UpgradeFromTheReleasedSectionTest(unittest.TestCase):
    MODS = [MOD, module("mcu-temperatures")]  # both change printer.cfg

    def qidi(self, eol):
        text = SPEC["edits"][0][0] + "[x]\n"
        for old, _ in self.MODS[1]["files"][CFG]["edits"]:
            text += old
        return (text + "#*# mesh = 1\n").replace("\n", eol).encode("utf-8")

    def apply(self, data, own):
        data = build.apply_edits(data, own, "idle", any_eol=True)
        return build.apply_edits(data, self.MODS[1]["files"][CFG]["edits"], "mcu", any_eol=True)

    def test_the_released_section_is_listed_as_an_earlier_version(self):
        self.assertIn(RELEASED, SPEC.get("previous", []))
        self.assertNotEqual(SPEC["edits"], RELEASED)

    def test_a_printer_with_the_released_section_gets_qidis_lines_back_and_then_the_new_ones(self):
        for eol in ("\n", "\r\n"):
            back = install.strip_config_edits(self.apply(self.qidi(eol), RELEASED), self.MODS, CFG)
            self.assertEqual(back, self.qidi(eol))
            self.assertEqual(install.apply_config_edits(back, self.MODS, CFG),
                             self.apply(self.qidi(eol), SPEC["edits"]))

    def test_the_new_section_is_taken_out_completely(self):
        for eol in ("\n", "\r\n"):
            on_printer = self.apply(self.qidi(eol), SPEC["edits"])
            self.assertEqual(install.strip_config_edits(on_printer, self.MODS, CFG), self.qidi(eol))


if __name__ == "__main__":
    unittest.main()
