#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""A pause wakes the printer screen and lights the chamber; the light goes dark with the screen. A resume lights the
chamber at once, except with the light switched off during this print. Never through SET_PIN (the user's own switch). The extra runs against a pretend
Klipper.
"""
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_photo import Obj, Printer, FILE as PHOTO_FILE  # noqa: E402

MODULE = ROOT / "modules" / "pause-light"
FILE = MODULE / "files" / "q2_pause_light.py"
MACROS = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rig:
    def __init__(self, screen=0, off=False, switch=1, lamp=0.0):
        self.p = Printer()
        self.p.screen, self.p.pin.value = screen, lamp
        self.p.smart.q2_lamp_off, self.p.smart.is_enabled = off, switch
        self.nobody = False                      # asleep screen and nothing that would keep the light
        self.p.smart.q2_resume_dark = lambda: self.p.smart.q2_lamp_off or self.nobody
        self.said = []
        self.p.gcode.respond_info = self.said.append
        config = Obj(get_printer=lambda: self.p)
        self.extra = load(FILE, "q2_pause_light").load_config(config)
        self.p.objects["q2_pause_light"] = self.extra

    def photo(self):
        extra = load(PHOTO_FILE, "q2_photo_light").load_config(Obj(get_printer=lambda: self.p))
        self.p.objects["q2_photo_light"] = extra
        return lambda on: self.p.gcode.commands["TWEAKED_PHOTO_LIGHT"](Obj(get_int=lambda name, *a, **kw: on))

    def state(self, new):
        old, self.p.print_state = self.p.print_state, new
        self.p.handlers["print_stats:printer_stats_changed"](old, new)

    def paused(self):
        self.p.print_state = "printing"
        self.state("paused")

    def screen_reports(self, screen, mode=1):
        self.p.screen = screen
        self.p.handlers["ui:sleep"]({"mode": mode, "screen": screen})

    def resume_asked(self):
        self.p.gcode.commands["TWEAKED_PAUSE_LIGHT"](Obj(get_int=lambda name, *a, **kw: 1))

    def run(self, seconds):
        self.p.reactor.run(seconds)

    @property
    def lit(self):
        return self.p.pin.value > 0


class PauseTest(unittest.TestCase):
    def test_every_pause_wakes_the_screen_and_lights_a_dark_chamber_also_with_the_light_switched_off(self):
        for screen in (0, 1):
            for off in (False, True):
                with self.subTest(screen=screen, off=off):
                    rig = Rig(screen=screen, off=off)
                    rig.paused()
                    self.assertEqual(rig.said, ["q2_wake_screen"])
                    self.assertTrue(rig.lit)
                    self.assertEqual(rig.p.gcode.scripts, [])                    # never through SET_PIN
                    self.assertEqual((rig.p.smart.q2_lamp_off, rig.p.smart.is_enabled), (off, 1))

    def test_a_resume_for_nobody_stays_dark(self):
        rig = Rig(screen=0)
        rig.p.print_state = "paused"
        rig.nobody = True
        rig.p.gcode.commands["TWEAKED_PAUSE_LIGHT"](Obj(get_int=lambda name, *a, **kw: 1))
        self.assertFalse(rig.lit)

    def test_with_the_light_switched_off_for_good_the_screen_wakes_and_the_chamber_stays_dark(self):
        rig = Rig(switch=0)
        rig.paused()
        self.assertEqual(rig.said, ["q2_wake_screen"])
        self.assertFalse(rig.lit)

    def test_only_a_pause_of_a_print_does_it(self):
        for old, new in (("standby", "printing"), ("printing", "complete"), ("printing", "cancelled"),
                         ("paused", "printing"), ("paused", "cancelled"), ("standby", "paused")):
            with self.subTest(old=old, new=new):
                rig = Rig()
                rig.p.print_state = old
                rig.state(new)
                self.assertEqual(rig.said, [])
                self.assertFalse(rig.lit)

    def test_a_screen_that_never_answers_does_not_leave_the_light_on_all_night(self):
        rig = Rig()
        rig.paused()
        rig.run(600)
        self.assertTrue(rig.lit)
        rig.run(100)
        self.assertFalse(rig.lit)

    def test_while_the_screen_is_awake_the_light_stays_and_is_looked_at_again(self):
        rig = Rig(screen=1)
        rig.paused()
        rig.run(700)
        self.assertTrue(rig.lit)
        rig.p.screen = 0
        rig.run(700)
        self.assertFalse(rig.lit)

    def test_once_the_screen_reports_the_printers_own_logic_has_the_lamp(self):
        rig = Rig()
        rig.paused()
        rig.screen_reports(1)
        rig.p.screen = 0
        rig.run(3600)
        self.assertTrue(rig.lit)                                                 # the fallback is gone

    def test_switched_to_manual_in_the_pause_the_lamp_is_left_alone(self):
        # the screen was awake at the pause (no report of a waking), then the light mode was set to "Manual"
        rig = Rig(screen=1)
        rig.paused()
        rig.screen_reports(1, mode=0)
        rig.p.screen = 0
        rig.run(3600)
        self.assertTrue(rig.lit)                                                 # no timer of ours puts it out

    def test_a_print_that_goes_on_keeps_its_light(self):
        rig = Rig()
        rig.paused()
        rig.state("printing")
        rig.run(3600)
        self.assertTrue(rig.lit)

    def test_a_print_cancelled_in_the_pause_still_goes_dark(self):
        rig = Rig()
        rig.paused()
        rig.state("cancelled")
        rig.run(700)
        self.assertFalse(rig.lit)

    def test_a_lamp_that_was_already_on_also_goes_dark_if_the_screen_never_answers(self):
        rig = Rig(lamp=1.0)
        rig.paused()
        rig.run(700)
        self.assertFalse(rig.lit)               # a pause never leaves the chamber lit longer than a screen time

    def test_the_picture_knows_that_the_lamp_has_only_just_come_on(self):
        rig = Rig()
        rig.paused()
        self.assertTrue(rig.extra.get_status(0)["fresh"])
        rig.run(6)
        self.assertFalse(rig.extra.get_status(0)["fresh"])
        rig = Rig(lamp=1.0)
        rig.paused()
        self.assertFalse(rig.extra.get_status(0)["fresh"])

    def test_nothing_gets_out_of_the_handlers_or_the_timer(self):
        rig = Rig()
        rig.p.objects["toolhead"] = object()
        with self.assertLogs(level="ERROR"):
            rig.paused()
        rig = Rig()
        rig.paused()
        rig.p.objects["toolhead"] = object()
        with self.assertLogs(level="ERROR"):
            rig.run(700)


class ResumeTest(unittest.TestCase):
    def test_a_resume_lights_the_chamber_before_its_preparation(self):
        rig = Rig()
        rig.p.print_state = "paused"
        rig.resume_asked()
        self.assertTrue(rig.lit)
        self.assertEqual(rig.said, [])                                            # no screen wake of its own
        self.assertEqual(rig.p.gcode.scripts, [])

    def test_not_with_the_light_switched_off_and_not_outside_a_pause(self):
        for kw, state in (({"off": True}, "paused"), ({"switch": 0}, "paused"), ({}, "printing"), ({}, "standby")):
            with self.subTest(kw=kw, state=state):
                rig = Rig(**kw)
                rig.p.print_state = state
                rig.resume_asked()
                self.assertFalse(rig.lit)

    def test_a_resume_that_stops_half_way_does_not_leave_the_light_on_all_night(self):
        rig = Rig()
        rig.p.print_state = "paused"
        rig.resume_asked()
        rig.run(700)
        self.assertFalse(rig.lit)


class ManualModeTest(unittest.TestCase):
    """Light mode "Manual": the button is the user's, neither a pause nor a resume touches the lamp (owner, 12.12.2026)."""

    def test_a_pause_wakes_the_screen_and_leaves_the_lamp_as_it_is(self):
        for lamp in (0.0, 1.0):
            with self.subTest(lamp=lamp):
                rig = Rig(lamp=lamp)
                rig.p.smart.q2_manual = True
                rig.paused()
                self.assertEqual(rig.said, ["q2_wake_screen"])
                self.assertEqual(rig.p.pin.value, lamp)
                rig.run(3600)
                self.assertEqual(rig.p.pin.value, lamp)             # no timer of ours puts it out later

    def test_a_resume_leaves_it_as_it_is(self):
        rig = Rig()
        rig.p.smart.q2_manual = True
        rig.p.print_state = "paused"
        rig.resume_asked()
        self.assertFalse(rig.lit)


class WithThePictureTest(unittest.TestCase):
    def test_a_picture_in_progress_does_not_put_out_the_light_of_a_pause_or_a_resume(self):
        for what in ("pause", "resume"):
            with self.subTest(what):
                rig = Rig()
                photo = rig.photo()
                rig.p.print_state = "printing" if what == "pause" else "paused"
                photo(1)
                rig.state("paused") if what == "pause" else rig.resume_asked()
                photo(0)
                self.assertTrue(rig.lit)

    def test_a_picture_after_the_pause_light_leaves_it_on(self):
        rig = Rig()
        photo = rig.photo()
        rig.paused()
        photo(1)
        photo(0)
        self.assertTrue(rig.lit)


class ModuleTest(unittest.TestCase):
    def module(self):
        return json.loads((MODULE / "module.json").read_text(encoding="utf-8"))

    def test_every_install_gets_it(self):
        self.assertNotIn("default", self.module())

    def test_it_ships_the_extra_asks_klipper_to_load_it_and_hooks_the_resume(self):
        files = self.module()["files"]
        self.assertEqual(files["/home/qidi/klipper/klippy/extras/q2_pause_light.py"],
                         {"source": "files/q2_pause_light.py"})
        self.assertEqual(files["/home/qidi/printer_data/config/klipper-macros-qd/q2_pause_light.cfg"],
                         {"source": "files/q2_pause_light.cfg"})
        self.assertRegex((MODULE / "files" / "q2_pause_light.cfg").read_text(encoding="utf-8"),
                         r"(?m)^\[q2_pause_light\]$")
        ((find, new),) = files[MACROS]["edits"]
        self.assertTrue(find.startswith("[gcode_macro RESUME_PRINT]\n"))
        self.assertEqual(new, find + "    TWEAKED_PAUSE_LIGHT RESUME=1\n")

    def test_the_console_hides_the_wake_word(self):
        text = (ROOT / "modules" / "fluidd-console-filters" / "module.json").read_text(encoding="utf-8")
        self.assertIn("q2_wake_screen", text)


if __name__ == "__main__":
    unittest.main()
