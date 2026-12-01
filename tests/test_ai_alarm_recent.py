#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Phone notifications: q2_ai_alarm.py remembers for a short time that the AI has just raised an alarm.

QIDI's AI program stores "foreign=N status=1" for a moment and overwrites it with "status=0" when it ends its check
(seen on the printer on 01.12.2026, 1-2 s later), while the window stays on the screen. Run against a pretend Klipper.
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
        self.tick()

    def tick(self, code=None, after=0.0):
        self.printer.reactor.now += after
        if code is not None:
            self.saved.qdc_ai_error_code = code
        return self.tick_callback(self.printer.reactor.now)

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
        self.tick(after=15)
        self.assertEqual(self.recent(), "foreign")

    def test_spaghetti_is_told_apart(self):
        self.start("")
        self.tick("'noodle=5 status=1 time=1796115773'", after=1)
        self.assertEqual(self.recent(), "noodle")

    def test_it_is_forgotten_after_half_a_minute(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(OFF, after=1)
        self.tick(after=31)
        self.assertEqual(self.recent(), "")

    def test_an_unchanged_stored_alarm_does_not_stay_recent_for_ever(self):
        self.start("")
        self.tick(ON, after=1)
        self.tick(after=31)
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
        self.assertEqual(alarm.get_status(101.0)["recent"], "")

    def test_it_looks_again_within_half_a_second(self):
        self.start("")
        now = self.printer.reactor.now
        wake = self.tick()
        self.assertGreater(wake, now)
        self.assertLessEqual(wake, now + 0.5)


if __name__ == "__main__":
    unittest.main()
