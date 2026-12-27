#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The case light after an Automm3 calibration: the screen is marked awake without backlight, so it sleeps again after
its sleep time and QIDI puts the lamp out. Seen on the printer 27.12.2026: the screen was asleep, the lamp had been
switched on for the test and stayed on after it.

Rendering tests are skipped without jinja2.
"""
import sys
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_macros import sections  # noqa: E402
sys.path.insert(0, str(ROOT / "modules" / "automm3-calibration" / "files"))
import q2_autocal_light  # noqa: E402

CFG = ROOT / "modules" / "automm3-calibration" / "files" / "qidi_calibration_q2.cfg"
COMMAND = q2_autocal_light.COMMAND
LAMP = "gcode_macro _TWEAKED_AUTOCAL_LAMP"
SLEEP_AGAIN = ["SMART_STATUS SCREEN=1", "RESPOND TYPE=command MSG=q2_quiet_wake"]


def render(lamp=1.0, led_mode=1):
    env = jinja2.Environment("{%", "%}", "{", "}", extensions=["jinja2.ext.do"])
    printer = {"output_pin caselight": {"value": lamp}, "gcode_macro SMART_STATUS": {"led_mode": led_mode}}
    text = env.from_string(cfg()[LAMP]["gcode"]).render(printer=printer)
    return [line.strip() for line in text.splitlines() if line.strip()]


def cfg():
    return sections(CFG.read_text(encoding="utf-8"))


class Gcode:
    """The parts of Klipper's gcode object the add-on uses."""

    def __init__(self, handler):
        self.handlers = {COMMAND: handler} if handler else {}
        self.gcode_help = {COMMAND: "author's help"}
        self.scripts = []

    def register_command(self, name, func, desc=None):
        if func is None:
            return self.handlers.pop(name, None)
        assert name not in self.handlers
        self.handlers[name] = func
        self.gcode_help[name] = desc

    def run_script_from_command(self, script):
        self.scripts.append(script)


class Printer:
    def __init__(self, gcode, shutdown=False):
        self.gcode, self.shutdown, self.events = gcode, shutdown, {}

    def get_printer(self):
        return self

    def lookup_object(self, name):
        return self.gcode

    def register_event_handler(self, event, func):
        self.events[event] = func

    def is_shutdown(self):
        return self.shutdown


class Gcmd:
    def __init__(self, **params):
        self.params = params

    def get(self, name, default=None):
        return self.params.get(name, default)


def run(handler, shutdown=False, **params):
    gcode = Gcode(handler)
    printer = Printer(gcode, shutdown)
    q2_autocal_light.load_config(printer)
    printer.events["klippy:connect"]()
    gcode.handlers[COMMAND](Gcmd(**params))
    return gcode


class AddOnTest(unittest.TestCase):
    def test_the_authors_command_runs_and_then_the_lamp_is_looked_at(self):
        order = []
        gcode = run(lambda gcmd: order.append("test"), TEMP="240")
        self.assertEqual((order, gcode.scripts), (["test"], ["_TWEAKED_AUTOCAL_LAMP"]))
        self.assertEqual(gcode.gcode_help[COMMAND], "author's help")

    def test_a_test_that_fails_still_gets_the_lamp_looked_at_and_keeps_its_error(self):
        def fails(gcmd):
            raise ValueError("no load cell")
        gcode = Gcode(fails)
        printer = Printer(gcode)
        q2_autocal_light.load_config(printer)
        printer.events["klippy:connect"]()
        with self.assertRaisesRegex(ValueError, "no load cell"):
            gcode.handlers[COMMAND](Gcmd())
        self.assertEqual(gcode.scripts, ["_TWEAKED_AUTOCAL_LAMP"])

    def test_a_dry_run_and_a_shut_down_printer_are_left_alone(self):
        self.assertEqual(run(lambda gcmd: None, DRY="1").scripts, [])
        self.assertEqual(run(lambda gcmd: None, shutdown=True).scripts, [])

    def test_without_the_authors_command_nothing_is_added(self):
        gcode = Gcode(None)
        printer = Printer(gcode)
        q2_autocal_light.load_config(printer)
        printer.events["klippy:connect"]()
        self.assertEqual(gcode.handlers, {})

    def test_the_config_loads_the_add_on_and_adds_no_button(self):
        self.assertIn("q2_autocal_light", cfg())
        self.assertNotIn("gcode_macro " + COMMAND, cfg())
        self.assertNotIn("SET_PIN", cfg()[LAMP]["gcode"])


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class LampMacroTest(unittest.TestCase):
    def test_a_lit_lamp_goes_out_with_the_screen(self):
        self.assertEqual(render(), SLEEP_AGAIN)

    def test_a_dark_chamber_stays_dark(self):
        self.assertEqual(render(lamp=0.0), [])

    def test_manual_light_mode_is_the_users_business(self):
        self.assertEqual(render(led_mode=0), [])


if __name__ == "__main__":
    unittest.main()
