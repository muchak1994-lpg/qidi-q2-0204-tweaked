#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The case light of a filament drying: on as soon as the preparation (homing, bed down) begins, without waking the
printer screen, and off again by itself if no drying follows while the screen sleeps.

The macros come from idle-timeout-drying and are rendered with Klipper's delimiters against a fake `printer`. Rendering
tests are skipped without jinja2.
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

MACROS = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
CFG = ROOT / "modules" / "idle-timeout-drying" / "files" / "q2-drying-idle.cfg"
JS = ROOT / "modules" / "fluidd-drying-button" / "files" / "q2-drying.js"
ON = ["SET_PIN PIN=caselight VALUE=1", "UPDATE_DELAYED_GCODE ID=_TWEAKED_DRY_LIGHT_OFF DURATION=600"]
OFF = ["SET_PIN PIN=caselight VALUE=0"]


def module(ident):
    return json.loads((ROOT / "modules" / ident / "module.json").read_text(encoding="utf-8"))


def prepare():
    """The preparation macro as idle-timeout-drying writes it (drying-lower-no-rehome then changes its moves)."""
    return module("idle-timeout-drying")["files"][MACROS]["edits"][0][1]


def macro(name):
    return sections(CFG.read_text(encoding="utf-8"))[name]["gcode"]


def render(body, enable=1, lamp=0.0, screen=0, dry=None, active=False, paused=False, z=200.0, idle="Ready",
           params=None):
    body = "\n".join(line.split("#")[0].rstrip() for line in body.split("\n"))
    env = jinja2.Environment("{%", "%}", "{", "}")
    printer = {"smart_output_pin caselight": {"enable": enable}, "output_pin caselight": {"value": lamp},
               "gcode_macro SMART_STATUS": {"ui_screen_active": screen},
               "multi_color_controller": {"drying": {} if dry is None else {"extra": {"dry_state": dry}}},
               "virtual_sdcard": {"is_active": active}, "pause_resume": {"is_paused": paused},
               "toolhead": {"position": {"z": z}, "homed_axes": ""}, "idle_timeout": {"state": idle}}

    def raise_error(message):
        raise ValueError(message)

    text = env.from_string(dedent(body)).render(printer=printer, params=params or {}, rawparams="",
                                                action_raise_error=raise_error)
    return [line.strip() for line in text.split("\n") if line.strip()]


class WiringTest(unittest.TestCase):
    def test_the_preparation_lights_the_chamber_before_anything_moves(self):
        lines = [line.strip() for line in prepare().split("\n")]
        self.assertIn("_TWEAKED_DRY_LIGHT", lines)
        self.assertLess(lines.index("_TWEAKED_DRY_LIGHT"), lines.index("G28"))
        refusal = max(n for n, line in enumerate(lines) if "action_raise_error" in line)
        self.assertGreater(lines.index("_TWEAKED_DRY_LIGHT"), refusal)

    def test_the_fluidd_button_does_not_wake_the_printer_screen(self):
        source = JS.read_text(encoding="utf-8")
        self.assertIn("run('prepare_filament_dry', 'lowered')", source)
        self.assertNotIn("MSG=q2_wake_screen", source)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class LightMacroTest(unittest.TestCase):
    def test_a_dark_chamber_gets_light_and_an_off_timer(self):
        self.assertEqual(render(macro("gcode_macro _TWEAKED_DRY_LIGHT")), ON)

    def test_a_light_that_is_on_already_is_left_alone_and_gets_no_timer(self):
        self.assertEqual(render(macro("gcode_macro _TWEAKED_DRY_LIGHT"), lamp=1.0), [])

    def test_with_the_light_switch_off_nothing_happens(self):
        self.assertEqual(render(macro("gcode_macro _TWEAKED_DRY_LIGHT"), enable=0), [])

    def test_the_timer_switches_off_when_the_screen_sleeps_and_nothing_runs(self):
        body = macro("delayed_gcode _TWEAKED_DRY_LIGHT_OFF")
        self.assertEqual(render(body, lamp=1.0), OFF)
        self.assertEqual(render(body, lamp=1.0, dry=0), OFF)

    def test_the_timer_leaves_the_light_alone_otherwise(self):
        body = macro("delayed_gcode _TWEAKED_DRY_LIGHT_OFF")
        for kept in ({"screen": 1}, {"dry": 1}, {"active": True}, {"paused": True}):
            self.assertEqual(render(body, lamp=1.0, **kept), [], kept)

    def test_chamber_zero_is_refused_because_qidi_would_ignore_it_and_the_lamp_must_stay_dark(self):
        # live 11.12.2026: SET_FILAMENT_DRY ... BED_TEMP=45 CHAMBER_TEMP=0 answers "ok" but QIDI starts nothing
        body = macro("gcode_macro SET_FILAMENT_DRY")
        for chamber in ("0", "-5"):
            with self.assertRaisesRegex(ValueError, "above 0"):
                render(body, params={"END_TIME": "300", "BED_TEMP": "45", "CHAMBER_TEMP": chamber})
        with self.assertRaisesRegex(ValueError, "above 0"):  # no CHAMBER_TEMP at all is the same as 0
            render(body, params={"END_TIME": "300", "BED_TEMP": "45"})

    def test_a_stop_and_a_real_chamber_temperature_are_not_refused(self):
        body = macro("gcode_macro SET_FILAMENT_DRY")
        stop = render(body, dry=1, params={"END_TIME": "0", "BED_TEMP": "0", "CHAMBER_TEMP": "0"})
        self.assertNotIn("_TWEAKED_DRY_LIGHT", stop)
        start = render(body, params={"END_TIME": "300", "BED_TEMP": "0", "CHAMBER_TEMP": "30"})
        self.assertEqual(start[-1], "_TWEAKED_DRY_LIGHT")

    def test_a_drying_start_lights_the_chamber_a_stop_does_not(self):
        body = macro("gcode_macro SET_FILAMENT_DRY")
        start = render(body, params={"END_TIME": "3600", "BED_TEMP": "70", "CHAMBER_TEMP": "55"})
        self.assertEqual(start[-1], "_TWEAKED_DRY_LIGHT")
        self.assertLess(next(n for n, line in enumerate(start) if line.startswith("QIDI_BASE_SET_FILAMENT_DRY")),
                        start.index("_TWEAKED_DRY_LIGHT"))
        stop = render(body, dry=1, params={"END_TIME": "0", "BED_TEMP": "0", "CHAMBER_TEMP": "0"})
        self.assertNotIn("_TWEAKED_DRY_LIGHT", stop)


class UpgradeTest(unittest.TestCase):
    """A printer with an earlier release gets QIDI's lines back and then the new ones; both modules change the macro."""
    MODS = [module("idle-timeout-drying"), module("drying-lower-no-rehome")]

    def qidi(self, eol):
        text = self.MODS[0]["files"][MACROS]["edits"][0][0] + "    G1 Z200 F480\n\n[gcode_macro x]\n"
        return text.replace("\n", eol).encode("utf-8")

    def apply(self, data, first):
        data = build.apply_edits(data, first, "idle", any_eol=True)
        return build.apply_edits(data, self.MODS[1]["files"][MACROS]["edits"], "lower", any_eol=True)

    def test_the_released_preparation_is_listed_and_upgrades(self):
        spec = self.MODS[0]["files"][MACROS]
        released = [e for e in spec["previous"] if "Filament drying is already running" in e[0][1]
                    and "_TWEAKED_DRY_LIGHT" not in e[0][1]]
        self.assertEqual(len(released), 1)
        for eol in ("\n", "\r\n"):
            back = install.strip_config_edits(self.apply(self.qidi(eol), released[0]), self.MODS, MACROS)
            self.assertEqual(back, self.qidi(eol))
            self.assertEqual(install.apply_config_edits(back, self.MODS, MACROS),
                             self.apply(self.qidi(eol), spec["edits"]))


if __name__ == "__main__":
    unittest.main()
