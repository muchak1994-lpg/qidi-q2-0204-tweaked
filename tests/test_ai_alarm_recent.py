#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Phone notifications: q2_ai_alarm.py says whether a pause belongs to an alarm of the AI.

QIDI's AI program stores "foreign=N status=1" for a moment and overwrites it with "status=0" when it ends its check
(seen on the printer on 01.12.2026, 1-2 s later), while the window stays on the screen. The screen pauses the print
1-2 s after the last record (foreign object, 01.12.2026). Run against a pretend Klipper.
"""
import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILE = ROOT / "modules" / "phone-notifications" / "files" / "q2_ai_alarm.py"
ON = "foreign=1 status=1 time=1796115773"
OFF = "foreign=0 status=0 time=1796115774"


class Reactor:
    NOW = 0.0

    def __init__(self):
        self.now, self.timers = 100.0, []

    def monotonic(self):
        return self.now

    def register_timer(self, callback, waketime):
        self.timers.append((callback, waketime))


class Variables:
    def __init__(self, code):
        self.qdc_ai_error_code = code


class Printer:
    def __init__(self, saved):
        self.reactor, self.saved, self.handlers = Reactor(), saved, {}

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=None):
        return self.saved if name == "save_variables" and self.saved is not None else default


class Config:
    def __init__(self, printer):
        self.printer = printer

    def get_printer(self):
        return self.printer


def load():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("q2_ai_alarm_under_test", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecentAlarmTests(unittest.TestCase):
    def start(self, code=""):
        saved = None if code is None else Variables(code)
        printer = Printer(saved)
        alarm = load().load_config(Config(printer))
        printer.handlers["klippy:ready"]()
        self.assertEqual(len(printer.reactor.timers), 1)
        self.tick_callback = printer.reactor.timers[0][0]
        self.printer, self.saved, self.alarm = printer, saved, alarm
        self.state = "printing"
        self.tick()

    def tick(self, code=None, after=0.0):
        self.printer.reactor.now += after
        if code is not None:
            self.saved.qdc_ai_error_code = code
        return self.tick_callback(self.printer.reactor.now)

    def becomes(self, state, after=0.0):
        """Klipper's print_stats reports the change of state (also paused -> paused, as QIDI's note_pause does)."""
        self.printer.reactor.now += after
        self.printer.handlers["print_stats:printer_stats_changed"](self.state, state)
        self.state = state

    def recent(self):
        return self.alarm.get_status(self.printer.reactor.now)["recent"]

    def test_nothing_stored_means_no_alarm(self):
        self.start("")
        self.assertEqual(self.recent(), "")

    def test_an_alarm_is_remembered_after_the_ai_has_cleared_it(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(OFF, after=1)
        self.assertEqual(self.recent(), "foreign")
        self.tick(after=12)
        self.assertEqual(self.recent(), "foreign")

    def test_spaghetti_is_told_apart(self):
        self.start("")
        self.tick("'noodle=5 status=1 time=1796115773'", after=1)
        self.becomes("paused", after=2)
        self.assertEqual(self.recent(), "noodle")

    def test_without_a_pause_it_is_forgotten_after_a_quarter_of_a_minute(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(OFF, after=1)
        self.tick(after=16)
        self.assertEqual(self.recent(), "")

    def test_an_unchanged_stored_alarm_does_not_stay_recent_for_ever(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(after=31)
        self.assertEqual(self.recent(), "")

    def test_the_pause_of_an_alarm_keeps_it_however_late_it_is_read(self):
        # The notification macro looks only every 15 s, so the age of the alarm at that look says nothing.
        self.start("")
        self.tick(ON, after=1)
        self.tick(OFF, after=1)
        self.becomes("paused", after=12)
        self.tick(after=15)
        self.assertEqual(self.recent(), "foreign")
        self.tick(after=600)
        self.assertEqual(self.recent(), "foreign")

    def test_a_pause_long_after_the_alarm_is_not_its(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(OFF, after=1)
        self.tick(after=18)
        self.becomes("paused")
        self.assertEqual(self.recent(), "")

    def test_a_manual_pause_right_after_an_answered_alarm_is_not_an_alarm(self):
        self.start("")
        self.tick(ON, after=1)
        self.becomes("paused", after=2)
        self.becomes("printing", after=4)
        self.assertEqual(self.recent(), "")
        self.becomes("paused", after=3)
        self.assertEqual(self.recent(), "")

    def test_a_second_report_of_the_same_pause_changes_nothing(self):
        self.start("")
        self.tick(ON, after=1)
        self.becomes("paused", after=2)
        self.tick(after=60)
        self.becomes("paused")
        self.assertEqual(self.recent(), "foreign")

    def test_an_alarm_not_looked_at_yet_is_read_at_the_pause(self):
        self.start("")
        self.saved.qdc_ai_error_code = ON
        self.becomes("paused", after=0.1)
        self.assertEqual(self.recent(), "foreign")

    def test_an_alarm_that_comes_over_a_pause_belongs_to_it(self):
        self.start("")
        self.becomes("paused", after=1)
        self.tick(after=60)
        self.assertEqual(self.recent(), "")
        self.tick(ON, after=1)
        self.assertEqual(self.recent(), "foreign")
        self.becomes("printing", after=5)
        self.becomes("paused", after=1)
        self.assertEqual(self.recent(), "")

    def test_an_alarm_already_stored_when_klipper_starts_does_not_count(self):
        self.start(ON)
        self.assertEqual(self.recent(), "")

    def test_a_cleared_record_is_never_an_alarm(self):
        self.start("")
        for code in (OFF, "noodle=0 status=0 time=2", "foreign=0 status=1x", "other=1 status=1 time=3", ""):
            self.tick(code, after=1)
            self.assertEqual(self.recent(), "", code)

    def test_without_saved_variables_nothing_breaks(self):
        printer = Printer(None)
        alarm = load().load_config(Config(printer))
        printer.handlers["klippy:ready"]()
        callback = printer.reactor.timers[0][0]
        self.assertGreater(callback(101.0), 101.0)
        printer.handlers["print_stats:printer_stats_changed"]("printing", "paused")
        self.assertEqual(alarm.get_status(101.0)["recent"], "")

    def test_it_looks_again_within_half_a_second(self):
        self.start("")
        now = self.printer.reactor.now
        wake = self.tick()
        self.assertGreater(wake, now)
        self.assertLessEqual(wake, now + 0.5)


if __name__ == "__main__":
    unittest.main()
