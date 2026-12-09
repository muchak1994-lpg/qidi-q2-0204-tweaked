#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The chamber light and the per-print spaghetti switch: what is switched during a print holds until its end. Light off
switches the detection off for the print, light on brings it back unless it was switched off by hand; the detection
switch alone leaves the light alone; every print end shows the chamber. q2_print_light.py runs against a pretend Klipper.
"""
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_photo import Obj, Pin, Reactor  # noqa: E402

MODULE = ROOT / "modules" / "dark-mode-light"
FILE = MODULE / "files" / "q2_print_light.py"
PIN_PY = "/home/qidi/klipper/klippy/extras/smart_output_pin.py"
CLIENT = "/home/qidi/QIDI_Client/bin/qidiclient"


class Timers(Reactor):
    def unregister_timer(self, timer):
        self.timers.remove(timer)


class Cmd:
    def __init__(self, value):
        self.value = value

    def get_float(self, name, default=None, **kw):
        return float(self.value)

    def get_int(self, name, default=None, **kw):
        return int(self.value)


class ActionCmd(Cmd):
    """A command with a text parameter (ACTION=...); error() is what Klipper's gcmd.error raises."""
    def __init__(self, action):
        super().__init__(0)
        self.action = action
        self.error = RuntimeError

    def get(self, name, default=None, **kw):
        return self.action


class Rig:
    def __init__(self, state="printing", noodle=1, plate=0, lamp=1.0):
        spec = importlib.util.spec_from_file_location("q2_print_light", FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.said, self.commands, self.added = [], {}, {}
        self.reactor, self.pin = Timers(), Pin()
        self.pin.value = lamp
        self.ps = Obj(state=state)
        self.ai = Obj(_foreign_check_sd=None)
        self.saved = {"enable_noodle_detection": noodle, "enable_pre_print_model_check": plate}
        objects = {"print_stats": self.ps, "ai_func_manager": self.ai}
        printer = Obj(lookup_object=lambda name, default=None: objects.get(name, default),
                      get_reactor=lambda: self.reactor, add_object=self.added.__setitem__)
        gcode = Obj(mux_commands={"SET_PIN": ("PIN", {"caselight": lambda g: self.pin._set_pin(0, g.value)})},
                    respond_info=self.said.append,
                    register_command=lambda name, func, **kw: self.commands.__setitem__(name, func))

        class Smart(module.Q2PrintLight):
            pass

        s = self.smart = Smart()
        s.printer, s.gcode, s.short_name, s.is_active, s.is_enabled = printer, gcode, "caselight", True, 1
        s.outputpin, s.save_variables = self.pin, Obj(allVariables=self.saved)
        s.toolhead = Obj(register_lookahead_callback=lambda f: f(1.0))
        s.q2_init()
        s.q2_hook_set_pin()

    def button(self, value):                    # SET_PIN PIN=caselight: screen, LED_ON/LED_OFF, Fluidd, a print file
        self.smart.gcode.mux_commands["SET_PIN"][1]["caselight"](Cmd(value))

    def phone(self, on):
        self.commands["TWEAKED_PHONE_TAP"](Cmd(on))

    def spaghetti(self, value):
        self.commands["TWEAKED_SPAGHETTI"](Cmd(value))

    def alarm_tap(self, action):
        self.commands["TWEAKED_ALARM_TAP"](ActionCmd(action))

    @property
    def tap(self):
        return self.added["q2_spaghetti"].get_status(0)["tap"]

    @property
    def switch(self):
        status = self.added["q2_spaghetti"].get_status(0)
        return {"available": status["available"], "on": status["on"]}

    @property
    def count(self):
        return self.added["q2_spaghetti"].get_status(0)["n"]

    def screen(self, awake, timelapse=0, mode=1):
        """The screen's report. Where our file does not handle it, QIDI's own rule is played (as in its class)."""
        event = {"mode": mode, "screen": awake, "timelapse": timelapse}
        if self.smart.q2_ui(event) or mode == 0:
            return
        on = bool(awake) or (self.ps.state == "printing" and bool(timelapse))
        self.pin.value = 1.0 if on else 0.0

    def state(self, new):
        """The print changes state; then the caselight class as built: our method, else "a print goes on: light"."""
        old, self.ps.state = self.ps.state, new
        if self.smart.q2_stats(old, new):
            return
        if new == "printing":
            self.pin.value = 1.0

    def run(self, seconds):
        self.reactor.run(seconds)

    @property
    def lit(self):
        return self.pin.value > 0

    @property
    def blind(self):                            # what q2_dark_marker reads
        return self.smart.q2_ai_off

    def text(self):
        return "\n".join(self.said)


def dark(**kw):
    rig = Rig(**kw)
    rig.button(0)
    return rig


class LightAndDetectionTest(unittest.TestCase):
    def test_light_off_switches_the_detection_off_and_light_on_brings_it_back(self):
        for state in ("printing", "paused"):
            with self.subTest(state=state):
                rig = Rig(state=state)
                self.assertEqual(rig.switch, {"available": 1, "on": 1})
                rig.button(0)
                self.assertFalse(rig.lit)
                self.assertTrue(rig.blind)
                self.assertEqual(rig.switch, {"available": 1, "on": 0})
                rig.button(1)
                self.assertTrue(rig.lit)
                self.assertFalse(rig.blind)
                self.assertEqual(rig.switch["on"], 1)

    def test_switched_off_by_hand_the_detection_does_not_come_back_with_the_light(self):
        rig = Rig()
        rig.spaghetti(0)
        rig.button(0)
        rig.button(1)
        self.assertTrue(rig.blind)
        self.assertIn("stays off", rig.said[-1])

    def test_a_second_off_in_a_look_inside_forgets_nothing(self):
        rig = dark()
        rig.screen(0)
        rig.screen(1)
        rig.button(0)
        rig.button(1)
        self.assertFalse(rig.blind)

    def test_the_detection_switch_alone_leaves_the_light(self):
        rig = Rig()
        rig.spaghetti(0)
        self.assertTrue(rig.lit)
        self.assertTrue(rig.blind)
        self.assertIn("light stays on", rig.text())
        rig.screen(0)
        self.assertTrue(rig.lit)                     # the printer is set to watch: only the detection was switched off

    def test_switching_the_detection_on_in_the_dark_lights_the_chamber(self):
        rig = dark()
        rig.spaghetti(1)
        self.assertTrue(rig.lit)
        self.assertFalse(rig.blind)
        self.assertFalse(rig.smart.q2_lamp_off)

    def test_switched_off_in_the_settings_it_cannot_be_switched_on(self):
        rig = Rig(noodle=0)
        self.assertEqual(rig.switch, {"available": 0, "on": 0})
        rig.spaghetti(1)
        self.assertEqual(rig.switch["on"], 0)
        self.assertIn("settings", rig.text())

    def test_outside_a_print_nothing_is_switched(self):
        for state in ("standby", "complete", "cancelled", "error"):
            with self.subTest(state=state):
                rig = Rig(state=state)
                rig.button(0)
                rig.spaghetti(0)
                self.assertFalse(rig.blind)
                self.assertFalse(rig.smart.q2_lamp_off)
                self.assertEqual(rig.switch, {"available": 0, "on": 1})    # unusable, showing the saved setting

    def test_outside_a_print_the_switch_shows_the_saved_setting(self):
        """Unusable there, but it says what the next print will start with (the author, 5.12.2026)."""
        for noodle in (0, 1):
            self.assertEqual(Rig(state="standby", noodle=noodle).switch, {"available": 0, "on": noodle})
        rig = dark()
        rig.state("complete")                                              # what was switched for that print is gone
        self.assertEqual(rig.switch, {"available": 0, "on": 1})

    def test_no_saved_setting_changes(self):
        rig = dark()
        rig.spaghetti(1)
        rig.spaghetti(0)
        self.assertEqual(rig.saved, {"enable_noodle_detection": 1, "enable_pre_print_model_check": 0})

    def test_it_says_it_once_per_print(self):
        rig = dark()
        rig.button(1)
        rig.button(0)
        self.assertEqual(rig.text().count("Light off for this print"), 1)

    def test_every_use_of_the_switch_is_counted_also_a_refused_one(self):
        """The screen and Fluidd draw the switch anew from this: a touch that changed nothing must show too."""
        rig = Rig()
        self.assertEqual(rig.count, 0)
        rig.spaghetti(0)
        rig.spaghetti(0)
        self.assertEqual(rig.count, 2)
        rig.state("complete")
        rig.spaghetti(1)
        self.assertEqual(rig.count, 3)
        rig.state("printing")
        self.assertEqual(rig.count, 3)             # never back: a lower number could look like "nothing happened"

    def test_a_light_off_during_the_plate_check_is_said(self):
        rig = Rig(plate=1)
        rig.ai._foreign_check_sd = object()
        rig.button(0)
        self.assertIn("plate check", rig.text())


class SleepingScreenTest(unittest.TestCase):
    def lit_asleep(self, rig, **kw):
        rig.screen(0, **kw)
        return rig.lit

    def test_what_keeps_the_light_with_a_sleeping_screen(self):
        self.assertTrue(self.lit_asleep(Rig(noodle=1)))
        self.assertTrue(self.lit_asleep(Rig(noodle=0), timelapse=1))
        self.assertFalse(self.lit_asleep(Rig(noodle=0)))
        self.assertFalse(self.lit_asleep(Rig(noodle=0, plate=1)))        # the check is long over

    def test_while_the_plate_check_runs_the_light_stays(self):
        rig = Rig(noodle=0, plate=1)
        rig.ai._foreign_check_sd = object()
        self.assertTrue(self.lit_asleep(rig))

    def test_the_phones_answer_to_an_alarm_window_is_a_new_number_only_in_a_pause(self):
        rig = Rig(state="paused")
        self.assertEqual(rig.tap, 0)
        rig.alarm_tap("resume")
        first = rig.tap
        self.assertEqual(first % 4, 1)                       # Continue
        rig.alarm_tap("cancel")
        second = rig.tap
        self.assertEqual(second % 4, 2)                      # Stop
        self.assertGreater(second // 4, first // 4)         # always a new number, also twice in one second
        rig.alarm_tap("RESUME")
        self.assertEqual(rig.tap % 4, 1)
        self.assertGreater(rig.tap // 4, second // 4)

    def test_no_pause_no_answer_and_a_wrong_action_is_refused(self):
        for state in ("printing", "standby", "complete", "cancelled", "error"):
            rig = Rig(state=state)
            rig.alarm_tap("resume")
            rig.alarm_tap("cancel")
            self.assertEqual(rig.tap, 0, state)
            self.assertEqual(len(rig.said), 2)
        rig = Rig(state="paused")
        with self.assertRaises(RuntimeError):
            rig.alarm_tap("pause")
        self.assertEqual(rig.tap, 0)

    def test_the_number_survives_a_state_change_and_is_not_sent_by_a_broken_status(self):
        rig = Rig(state="paused")
        rig.alarm_tap("cancel")
        number = rig.tap
        rig.state("printing")
        rig.state("complete")
        self.assertEqual(rig.tap, number)                    # nothing but a request changes it
        rig.smart.save_variables = None                      # the status cannot be made: no number at all
        status = rig.added["q2_spaghetti"].get_status(0)
        self.assertEqual(status, {"available": 0, "on": 0, "n": 0})

    def test_a_light_switched_on_in_the_print_stays(self):
        rig = Rig(noodle=0)
        rig.button(1)
        self.assertTrue(self.lit_asleep(rig))
        rig.screen(1)
        self.assertTrue(self.lit_asleep(rig))

    def test_a_switched_off_light_is_looked_into_by_a_touch(self):
        rig = dark()
        rig.screen(0)
        rig.screen(1)
        self.assertTrue(rig.lit)
        self.assertTrue(rig.blind)                   # a look inside switches nothing
        rig.screen(0)
        self.assertFalse(rig.lit)

    def test_a_screen_that_was_already_awake_does_not_bring_the_light_back(self):
        rig = Rig()
        rig.screen(1)
        rig.button(0)
        rig.screen(1)
        self.assertFalse(rig.lit)

    def test_in_a_pause_the_light_goes_out_with_the_screen(self):
        rig = Rig()
        rig.button(1)
        rig.state("paused")
        self.assertFalse(self.lit_asleep(rig))


class PauseAndResumeTest(unittest.TestCase):
    def test_a_resume_leaves_a_switched_off_light_alone(self):
        rig = dark()
        rig.screen(0)
        rig.state("paused")
        rig.screen(1)                                # woken by the pause: a look
        rig.state("printing")
        self.assertTrue(rig.lit)                     # goes out with the screen
        rig.screen(0)
        self.assertFalse(rig.lit)
        rig.state("paused")
        rig.state("printing")
        self.assertFalse(rig.lit)

    def test_a_resume_with_a_sleeping_screen_lights_only_where_the_light_would_stay(self):
        for kw, timelapse, lit in (({"noodle": 1}, 0, True), ({"noodle": 0}, 1, True), ({"noodle": 0}, 0, False)):
            with self.subTest(kw=kw, timelapse=timelapse):
                rig = Rig(**kw)
                rig.state("paused")
                rig.screen(0, timelapse=timelapse)
                self.assertEqual(rig.smart.q2_resume_dark(), not lit)
                rig.state("printing")
                self.assertEqual(rig.lit, lit)

    def test_a_light_switched_on_in_the_print_comes_back_at_a_resume(self):
        rig = Rig(noodle=0)
        rig.button(1)
        rig.state("paused")
        rig.screen(0)
        rig.state("printing")
        self.assertTrue(rig.lit)

    def test_a_resume_with_the_screen_awake_lights(self):
        rig = Rig(noodle=0)
        rig.screen(1)
        rig.state("paused")
        rig.pin.value = 0.0
        rig.state("printing")
        self.assertTrue(rig.lit)

    def test_a_screen_that_never_sleeps_keeps_the_light_of_a_pause_for_8_minutes(self):
        rig = dark()
        rig.screen(1)
        rig.state("paused")
        rig.pin.value = 1.0                          # lit by the pause (q2_pause_light)
        rig.run(479)
        self.assertTrue(rig.lit)
        rig.run(2)
        self.assertFalse(rig.lit)


class PhoneTapTest(unittest.TestCase):
    """The phone answers an AI alarm by a touch of the alarm window: that touch must not light a switched-off chamber."""

    def asleep_and_dark(self):
        rig = dark()
        rig.state("paused")
        rig.screen(0)
        return rig

    def test_the_waking_by_the_phone_is_no_look_inside(self):
        rig = self.asleep_and_dark()
        rig.phone(1)
        rig.screen(1)
        self.assertFalse(rig.lit)
        rig.state("printing")
        self.assertFalse(rig.lit)

    def test_only_that_one_waking(self):
        rig = self.asleep_and_dark()
        rig.phone(1)
        rig.screen(1)
        rig.screen(0)
        rig.screen(1)
        self.assertTrue(rig.lit)

    def test_taken_back_the_next_touch_looks_inside(self):
        rig = self.asleep_and_dark()
        rig.phone(1)
        rig.phone(0)
        rig.screen(1)
        self.assertTrue(rig.lit)

    def test_nothing_is_marked_at_an_awake_screen(self):
        rig = dark()
        rig.screen(1)
        rig.phone(1)
        rig.screen(0)
        rig.screen(1)
        self.assertTrue(rig.lit)

    def test_the_button_and_the_end_forget_it(self):
        rig = self.asleep_and_dark()
        rig.phone(1)
        rig.button(1)
        rig.button(0)
        rig.screen(1)
        self.assertTrue(rig.lit)
        rig = self.asleep_and_dark()
        rig.phone(1)
        rig.state("cancelled")
        rig.screen(1)
        self.assertTrue(rig.lit)

    def test_with_the_light_not_switched_off_the_waking_lights_as_always(self):
        rig = Rig(state="paused")
        rig.screen(0)
        rig.phone(1)
        rig.screen(1)
        self.assertTrue(rig.lit)


class StartAndEndTest(unittest.TestCase):
    def test_a_new_print_starts_lit_with_nothing_remembered(self):
        rig = dark()
        rig.spaghetti(0)
        rig.state("complete")
        rig.state("standby")
        rig.pin.value = 0.0
        rig.state("printing")
        self.assertTrue(rig.lit)
        self.assertFalse(rig.blind)
        self.assertEqual(rig.switch, {"available": 1, "on": 1})

    def test_every_end_shows_the_chamber(self):
        for end in ("complete", "cancelled", "error"):
            with self.subTest(end=end, screen="awake"):
                rig = dark()
                rig.screen(1)
                rig.state(end)
                self.assertTrue(rig.lit)
            with self.subTest(end=end, screen="asleep, then woken"):
                rig = dark()
                rig.screen(0)
                rig.state(end)
                rig.screen(1)
                self.assertTrue(rig.lit)
                self.assertFalse(rig.smart.q2_lamp_off)

    def test_the_screen_is_asked_to_wake_for_an_error(self):
        rig = Rig()
        rig.state("error")
        self.assertIn("q2_wake_screen", rig.said)

    def test_after_a_switched_off_print_a_screen_that_never_sleeps_keeps_the_light_for_8_minutes(self):
        rig = dark()
        rig.screen(1)
        rig.state("complete")
        rig.run(479)
        self.assertTrue(rig.lit)
        rig.run(2)
        self.assertFalse(rig.lit)

    def test_the_button_ends_that_limit(self):
        rig = dark()
        rig.screen(1)
        rig.state("complete")
        rig.button(1)
        rig.run(7200)
        self.assertTrue(rig.lit)

    def test_light_mode_manual_is_the_buttons_alone(self):
        rig = Rig()
        rig.screen(1, mode=0)
        rig.button(0)
        rig.state("complete")
        self.assertFalse(rig.lit)


class AutomationTest(unittest.TestCase):
    def test_the_printers_own_lighting_is_no_switching_of_the_user(self):
        rig = Rig(noodle=0, lamp=0.0)
        rig.smart.q2_auto_light()
        self.assertTrue(rig.lit)
        rig.screen(0)
        self.assertFalse(rig.lit)


class PlateCheckTest(unittest.TestCase):
    """The plate check looks with the chamber lit - also a switched-off one, for as long as it runs (the author, 5.12.2026)."""

    def checking(self, rig):
        rig.ai._foreign_check_sd = object()
        return rig.smart.q2_auto_light(dark=not rig.lit)

    def over(self, rig, held=False):
        rig.ai._foreign_check_sd = None
        rig.smart.q2_after_check(held=held)

    def test_a_switched_off_light_is_borrowed_and_given_back(self):
        rig = dark(plate=1)
        self.assertTrue(self.checking(rig))
        self.assertTrue(rig.lit)
        rig.screen(0)
        self.assertTrue(rig.lit)                     # a screen that goes to sleep does not take it from the check
        self.over(rig)
        self.assertFalse(rig.lit)
        self.assertTrue(rig.smart.q2_lamp_off)       # nothing was switched
        self.assertTrue(rig.blind)

    def test_a_look_inside_keeps_what_it_lit(self):
        rig = dark(plate=1)
        rig.screen(0)
        self.checking(rig)
        rig.screen(1)
        self.over(rig)
        self.assertTrue(rig.lit)
        rig.screen(0)
        self.assertFalse(rig.lit)

    def test_a_check_that_waits_for_the_user_keeps_the_plate_lit(self):
        rig = dark(plate=1)
        self.checking(rig)
        self.over(rig, held=True)
        self.assertTrue(rig.lit)
        rig.screen(0)
        self.assertFalse(rig.lit)

    def test_a_manual_light_mode_gets_its_darkness_back(self):
        rig = Rig(plate=1)
        rig.screen(1, mode=0)
        rig.button(0)
        self.checking(rig)
        self.over(rig)
        self.assertFalse(rig.lit)

    def test_afterwards_a_sleeping_screen_decides_again(self):
        for kw, timelapse, lit in (({"noodle": 0}, 0, False), ({"noodle": 1}, 0, True), ({"noodle": 0}, 1, True)):
            with self.subTest(kw=kw, timelapse=timelapse):
                rig = Rig(plate=1, lamp=0.0, **kw)
                self.assertFalse(self.checking(rig))             # nothing borrowed: the user switched nothing
                rig.screen(0, timelapse=timelapse)
                self.assertTrue(rig.lit)
                self.over(rig)
                self.assertEqual(rig.lit, lit)

    def test_afterwards_an_awake_screen_or_a_light_switched_on_stays_lit(self):
        rig = Rig(noodle=0, plate=1)
        rig.screen(1)
        self.checking(rig)
        self.over(rig)
        self.assertTrue(rig.lit)
        rig = Rig(noodle=0, plate=1)
        rig.screen(0)
        self.checking(rig)
        rig.button(1)
        self.over(rig)
        self.assertTrue(rig.lit)

    def test_a_light_off_pressed_during_the_check_stays_off(self):
        rig = Rig(plate=1)
        self.checking(rig)
        rig.button(0)
        self.over(rig)
        self.assertFalse(rig.lit)

    def test_a_cancelled_check_leaves_the_light_of_the_end(self):
        rig = dark(plate=1)
        self.checking(rig)
        rig.state("cancelled")
        self.over(rig, held=False)
        self.assertTrue(rig.lit)


class SafetyTest(unittest.TestCase):
    def test_nothing_gets_out_of_the_button_the_switch_or_the_timer(self):
        rig = Rig()
        rig.smart.save_variables = None
        with self.assertLogs(level="ERROR"):
            rig.button(0)
        rig = Rig()
        rig.smart.toolhead = None
        with self.assertLogs(level="ERROR"):
            rig.spaghetti(1)
        rig = dark()
        rig.state("paused")
        rig.smart.toolhead = None
        with self.assertLogs(level="ERROR"):
            rig.run(481)


class WiringTest(unittest.TestCase):
    def files(self):
        return json.loads((MODULE / "module.json").read_text(encoding="utf-8"))["files"]

    def test_the_printers_lamp_file_only_calls_into_our_file(self):
        new = "".join(edit[1] for edit in self.files()[PIN_PY]["edits"])
        for needed in ("from .q2_print_light import Q2PrintLight", "CaselightOutputPin(Q2PrintLight, BaseSmartOutputPin)",
                       "self.q2_init()", "self.q2_hook_set_pin()", "self.q2_ui(event_data)",
                       "self.q2_stats(old_status, new_status)"):
            self.assertIn(needed, new)
        self.assertEqual(self.files()["/home/qidi/klipper/klippy/extras/q2_print_light.py"],
                         {"source": "files/q2_print_light.py"})

    def test_a_print_that_goes_on_lights_by_our_own_rule(self):
        new = "".join(edit[1] for edit in self.files()[PIN_PY]["edits"])
        old = "".join(edit[0] for edit in self.files()[PIN_PY]["edits"])
        self.assertIn("getattr(status_macro, 'timelapse_enable', 1)", old)        # QIDI's condition, always true
        self.assertNotIn("timelapse_enable", new)
        self.assertIn("if new_status == 'printing':", new)
        # the screen's report reaches our file before the light mode "Manual" ends QIDI's method
        self.assertLess(new.index("self.q2_ui(event_data)"), new.index("if mode == 0:"))

    def test_the_plate_check_lights_without_the_users_switch(self):
        ai = (ROOT / "modules" / "ai-fixes" / "module.json").read_text(encoding="utf-8")
        self.assertIn("q2_auto_light", ai)

    def test_the_screen_never_asks_and_shows_the_real_lamp(self):
        # both light switches (Control page, home page): "ask when printing" becomes "go straight to the switch"
        self.assertEqual(self.files()[CLIENT]["byte_edits"],
                         [[0xf5464, "c0000054", "06000014"], [0x124c94, "c0000054", "06000014"]])


if __name__ == "__main__":
    unittest.main()
