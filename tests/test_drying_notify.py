#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Phone notifications about filament drying: started, halfway, finished or stopped (q2_drying_notify.py). Run against a
pretend Klipper with the state as 01.01.02.04 and as 03.x report it. The picture asked for from such a message:
test_notify_photo.py.
"""
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "phone-notifications"
FILE = MODULE / "files" / "q2_drying_notify.py"
EPOCH = 1800000000.0


def load():
    spec = importlib.util.spec_from_file_location("q2_drying_notify", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Controller:
    """multi_color_controller of either firmware: the drying ends at `end` (printer time) while `running`."""

    def __init__(self, printer, shape):
        self.printer, self.shape = printer, shape
        self.running, self.end, self.override = False, 0.0, None

    def get_status(self, eventtime):
        if self.override is not None:
            return self.override
        left = max(0.0, self.end - eventtime)
        if self.shape == "0204":
            value = EPOCH + self.end if self.running else 0
            return {"drying": {"extra": {"dry_state": int(self.running), "end_time": value}}}
        value = int((left + 59) // 60) if self.running else 0
        return {"filament_dry_extra": {"dry_state": int(self.running), "end_time": value}, "drying": {}}


class Reactor:
    def __init__(self):
        self.now, self.timers = 100.0, []

    def monotonic(self):
        return self.now

    def register_timer(self, callback, waketime):
        self.timers.append(callback)


class Printer:
    def __init__(self, shape):
        self.reactor, self.handlers = Reactor(), {}
        self.objects = {"multi_color_controller": Controller(self, shape)}

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)


class Config:
    def __init__(self, printer):
        self.printer = printer

    def get_printer(self):
        return self.printer


class Done:
    def poll(self):
        return 0


class Rig:
    def __init__(self, shape):
        self.printer = Printer(shape)
        self.dry = self.printer.objects["multi_color_controller"]
        self.sent = []
        self.object = load().load_config(Config(self.printer))
        self.object.popen = lambda args, **kw: (self.sent.append(args), Done())[1]
        self.object.clock = lambda: EPOCH + self.printer.reactor.now
        self.printer.handlers["klippy:ready"]()
        (self.look,) = self.printer.reactor.timers

    def wait(self, seconds):
        until = self.printer.reactor.now + seconds
        while self.printer.reactor.now < until:
            self.printer.reactor.now += 5
            self.look(self.printer.reactor.now)

    def start(self, hours):
        self.dry.running, self.dry.end = True, self.printer.reactor.now + hours * 3600

    def stop(self):
        self.dry.running = False

    def run_out(self):
        self.wait(self.dry.end - self.printer.reactor.now - 5)
        self.printer.reactor.now = self.dry.end
        self.stop()
        self.wait(30)

    def titles(self):
        return [a[2] for a in self.sent]


class DryingTest(unittest.TestCase):
    shapes = ("0204", "03x")

    def each(self):
        for shape in self.shapes:
            with self.subTest(shape):
                rig = Rig(shape)
                rig.wait(20)
                yield rig

    def test_a_whole_drying_gives_start_halfway_and_finished(self):
        for rig in self.each():
            rig.start(8)
            rig.wait(10)
            self.assertEqual(rig.titles(), ["Filament drying started"])
            self.assertRegex(rig.sent[0][3], r"^8h 00m, done at @@\+(2879\d|288[0-5]\d)@@$")
            rig.wait(4 * 3600 - 60)
            self.assertEqual(len(rig.sent), 1)
            rig.wait(120)
            self.assertEqual(rig.titles()[1], "Filament drying halfway")
            self.assertRegex(rig.sent[1][3], r"^(3h 59m|4h 00m) left, done at @@\+\d+@@$")
            rig.run_out()
            self.assertEqual(rig.titles(), ["Filament drying started", "Filament drying halfway", "Filament drying finished"])
            self.assertEqual(rig.sent[2][3], "Drying time: 8h 00m")

    def test_start_and_end_offer_a_picture_halfway_is_quiet_and_has_no_button(self):
        # ntfy priority 2 = delivered without sound or vibration (halfway often falls in the night).
        for rig in self.each():
            rig.start(1)
            rig.wait(10)
            rig.run_out()
            started, halfway, finished = rig.sent
            for args in (started, finished):
                self.assertEqual(args[0], "sh")
                self.assertEqual(args[args.index("--prio") + 1], "3")
                self.assertEqual(args[args.index("--action") + 1], "Get a photo=photo drying")
            self.assertEqual(halfway[2], "Filament drying halfway")
            self.assertEqual(halfway[halfway.index("--prio") + 1], "2")
            self.assertNotIn("--action", halfway)

    def test_a_drying_stopped_early_says_so(self):
        for rig in self.each():
            rig.start(6)
            rig.wait(3600)
            rig.stop()
            rig.wait(30)
            self.assertEqual(rig.titles(), ["Filament drying started", "Filament drying stopped"])
            self.assertRegex(rig.sent[1][3], r"^Stopped before its time, (4h 59m|5h 00m|5h 01m) were left\.$")

    def test_one_odd_reading_ends_nothing(self):
        for rig in self.each():
            rig.start(2)
            rig.wait(60)
            rig.stop()
            rig.wait(5)
            rig.dry.running = True
            rig.wait(60)
            self.assertEqual(rig.titles(), ["Filament drying started"])

    def test_a_silent_controller_changes_nothing(self):
        for rig in self.each():
            rig.start(2)
            rig.wait(60)
            rig.dry.override = {}
            rig.wait(600)
            rig.dry.override = None
            self.assertEqual(rig.titles(), ["Filament drying started"])

    def test_a_longer_time_set_during_the_drying_is_followed(self):
        for rig in self.each():
            rig.start(2)
            rig.wait(60)
            rig.dry.end += 2 * 3600
            rig.wait(3600)
            self.assertEqual(rig.titles(), ["Filament drying started"])        # halfway is now at two hours
            rig.wait(3700)
            self.assertEqual(rig.titles()[1], "Filament drying halfway")
            rig.run_out()
            self.assertEqual(rig.titles()[2], "Filament drying finished")

    def test_a_drying_found_running_at_the_first_look_only_gets_its_end(self):
        for shape in self.shapes:
            with self.subTest(shape):
                rig = Rig(shape)
                rig.start(2)
                rig.wait(3 * 600)
                self.assertEqual(rig.sent, [])
                rig.run_out()
                self.assertEqual(rig.titles(), ["Filament drying finished"])

    def test_no_end_time_still_gives_a_start_and_an_end(self):
        rig = Rig("03x")
        rig.wait(20)
        rig.dry.override = {"filament_dry_extra": {"dry_state": 1, "end_time": 0}}
        rig.wait(60)
        rig.dry.override = {"filament_dry_extra": {"dry_state": 0, "end_time": 0}}
        rig.wait(30)
        self.assertEqual(rig.titles(), ["Filament drying started", "Filament drying ended"])

    def test_the_drying_of_a_box_is_not_announced(self):
        for rig in self.each():
            rig.dry.override = {"drying": {"box1": {"dry_state": 1, "end_time": 0}}}
            rig.wait(600)
            self.assertEqual(rig.sent, [])

    def test_a_printer_without_the_controller_stays_quiet_and_nothing_raises(self):
        rig = Rig("03x")
        del rig.printer.objects["multi_color_controller"]
        rig.wait(60)
        rig.printer.objects["multi_color_controller"] = object()          # no get_status: logged once, never raised
        with self.assertLogs(level="ERROR") as logs:
            rig.wait(60)
        self.assertEqual((len(logs.records), rig.sent), (1, []))

    def test_the_module_ships_the_file_and_asks_klipper_to_load_it(self):
        module = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(module["files"]["/home/qidi/klipper/klippy/extras/q2_drying_notify.py"],
                         {"source": "files/q2_drying_notify.py"})
        self.assertRegex((MODULE / "files" / "q2_notify.cfg").read_text(encoding="utf-8"), r"(?m)^\[q2_drying_notify\]$")


if __name__ == "__main__":
    unittest.main()
