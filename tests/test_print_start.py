#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Phone notifications: q2_print_start.py sends "Print started" the moment the printer takes a print file.

The macros cannot: QIDI's PRINT_START holds the G-code queue for minutes and the notification tick waits behind it
(printer, 01.12.2026: file started 16:45:33, message 16:52:40). Run against a pretend Klipper; the last test also runs
the real sender script (sh: skipped on Windows).
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "phone-notifications"
FILE = MODULE / "files" / "q2_print_start.py"
SEND = MODULE / "files" / "q2_notify_send.sh"
SENDER_ON_PRINTER = "/home/qidi/q2-notify/q2_notify_send.sh"


class Reactor:
    NOW = 0.0

    def __init__(self):
        self.now, self.timers = 100.0, []

    def monotonic(self):
        return self.now

    def register_timer(self, callback, waketime):
        self.timers.append((callback, waketime))


class PrintStats:
    def __init__(self):
        self.state, self.filename = "standby", ""

    def get_status(self, eventtime):
        return {"state": self.state, "filename": self.filename}


class SDCard:
    _printer_off_power_resume = None


class Printer:
    def __init__(self):
        self.reactor, self.handlers = Reactor(), {}
        self.objects = {"print_stats": PrintStats(), "virtual_sdcard": SDCard()}

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=KeyError):
        if name in self.objects:
            return self.objects[name]
        if default is KeyError:
            raise KeyError(name)
        return default


class Config:
    def __init__(self, printer):
        self.printer = printer

    def get_printer(self):
        return self.printer


class Sender:
    """A started program that is still running. Waiting for it would freeze Klipper, so every way to wait fails."""

    def __init__(self):
        self.done, self.polled = False, 0

    def poll(self):
        self.polled += 1
        return 0 if self.done else None

    def wait(self, *a, **k):
        raise AssertionError("Klipper must never wait for the sender")

    communicate = wait


def load():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("q2_print_start_under_test", FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


T0 = 1796000000      # the clock of the tests (seconds since 1970): the number of a print is the second it started


class PrintStartTests(unittest.TestCase):
    def setUp(self):
        self.printer = Printer()
        self.module = load()
        self.watch = self.module.load_config(Config(self.printer))
        self.now = T0
        self.watch.clock = lambda: self.now
        self.calls, self.senders = [], []
        self.watch.popen = self.popen
        self.printer.handlers["klippy:ready"]()
        self.assertEqual(len(self.printer.reactor.timers), 1)
        self.callback = self.printer.reactor.timers[0][0]
        self.stats = self.printer.objects["print_stats"]

    def popen(self, args, **kw):
        self.calls.append((args, kw))
        self.senders.append(Sender())
        return self.senders[-1]

    def look(self, state=None, filename=None):
        self.printer.reactor.now += 0.25
        if state is not None:
            self.stats.state = state
        if filename is not None:
            self.stats.filename = filename
        return self.callback(self.printer.reactor.now)

    def status(self):
        return self.watch.get_status(self.printer.reactor.now)

    def test_nothing_before_a_print(self):
        for state in ("standby", "extracting", "standby", "complete", "cancelled", "error"):
            self.look(state)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.status(), {"job": 0, "name": ""})

    def test_the_message_goes_out_when_the_print_file_is_taken(self):
        self.look("extracting")
        self.look("printing", "hdd500.gcode.3mf")
        (args, kw), = self.calls
        self.assertEqual(args, ["sh", SENDER_ON_PRINTER, "Print started", "hdd500.gcode.3mf\n@@LAYERS@@\n@@EST:0@@",
                                "--prio", "3", "--action", "Get a photo=photo", "--action", "Stop print=stop %d" % T0])
        self.assertEqual(self.status(), {"job": T0, "name": "hdd500.gcode.3mf"})

    def test_the_number_of_a_print_is_the_second_it_started_and_no_counter(self):
        # the owner, 18.12.2026: nothing to count; after a restart of Klipper a counter began at 1 again, so an old button
        # of the phone ("stop 1") would have fitted the first print of the new run. A second does not repeat.
        self.now = T0 + 90
        self.look("printing", "a.gcode")
        self.assertEqual(self.status()["job"], T0 + 90)
        self.look("cancelled")
        self.look("standby", "")
        self.now = T0 + 5000
        self.look("printing", "b.gcode")
        self.assertEqual(self.status()["job"], T0 + 5000)

    def test_two_prints_in_one_second_or_a_clock_that_goes_back_still_get_different_numbers(self):
        self.look("printing", "a.gcode")
        self.look("cancelled")
        self.look("standby", "")
        self.look("printing", "b.gcode")
        self.look("cancelled")
        self.look("standby", "")
        self.now = T0 - 3600                  # the clock was set back (time sync after the start of the printer)
        self.look("printing", "c.gcode")
        self.assertEqual(self.status()["job"], T0 + 2)

    def test_a_restart_of_klipper_does_not_bring_the_old_number_back(self):
        self.look("printing", "a.gcode")
        first = self.status()["job"]
        self.now = T0 + 600                   # Klipper started again: a new object, its memory is empty
        printer = Printer()
        watch = load().load_config(Config(printer))
        watch.clock = lambda: self.now
        watch.popen = self.popen
        printer.handlers["klippy:ready"]()
        printer.objects["print_stats"].state, printer.objects["print_stats"].filename = "printing", "a.gcode"
        printer.reactor.timers[0][0](101.0)
        self.assertNotEqual(watch.get_status(0)["job"], first)
        self.assertEqual(watch.get_status(0)["job"], T0 + 600)

    def test_the_sender_runs_by_itself_and_cannot_block_klipper(self):
        self.look("printing", "a.gcode")
        _, kw = self.calls[0]
        for stream in ("stdin", "stdout", "stderr"):
            self.assertEqual(kw[stream], subprocess.DEVNULL, stream)      # a pipe nobody reads would stop the sender
        self.look()                                                        # it is still running: Klipper only asks
        self.assertGreaterEqual(self.senders[0].polled, 1)

    def titles(self):
        return [c[0][2] for c in self.calls]

    def test_one_start_message_for_a_print_and_one_for_every_resume(self):
        self.look("printing", "a.gcode")
        for state in ("printing", "paused", "paused", "printing", "paused", "printing", "printing"):
            self.look(state)
        self.assertEqual(self.titles(), ["Print started", "Print resumed", "Print resumed"])
        self.assertEqual(self.status()["job"], T0)

    def test_the_resume_message_names_the_print_offers_a_picture_and_brings_none(self):
        # the owner, 12.12.2026: to be sure that the print really goes on; the lamp flashes only if a picture is asked for
        self.look("printing", "a.gcode")
        self.look("paused")
        self.look("printing")
        args, kw = self.calls[-1]
        self.assertEqual(args, ["sh", SENDER_ON_PRINTER, "Print resumed", "a.gcode", "--prio", "3",
                                "--action", "Get a photo=photo", "--action", "Stop print=stop %d" % T0])
        self.assertEqual(kw["stdout"], subprocess.DEVNULL)

    def test_the_stop_button_carries_the_number_of_its_print(self):
        # it only counts for this print: a later print has another number (the listener compares it)
        self.look("printing", "a.gcode")
        self.look("cancelled")
        self.look("standby", "")
        self.look("printing", "b.gcode")
        self.look("paused")
        self.look("printing")
        self.assertEqual([c[0][-1] for c in self.calls],
                         ["Stop print=stop %d" % T0, "Stop print=stop %d" % (T0 + 1), "Stop print=stop %d" % (T0 + 1)])

    def test_a_print_ended_from_its_pause_is_not_announced_as_resumed(self):
        self.look("printing", "a.gcode")
        self.look("paused")
        self.look("cancelled")
        self.look("standby", "")
        self.assertEqual(self.titles(), ["Print started"])

    def test_every_new_print_gets_its_own_message(self):
        self.look("printing", "a.gcode")
        self.look("cancelled")
        self.look("standby", "")
        self.look("printing", "b.gcode")
        self.assertEqual([c[0][3].split("\n")[0] for c in self.calls], ["a.gcode", "b.gcode"])
        self.assertEqual(self.status(), {"job": T0 + 1, "name": "b.gcode"})

    def test_the_name_is_kept_after_the_printer_has_wiped_it(self):
        self.look("printing", "a.gcode")
        self.look("standby", "")
        self.assertEqual(self.status(), {"job": T0, "name": "a.gcode"})

    def test_a_print_first_seen_paused_counts_once(self):
        self.look("paused", "a.gcode")
        self.look("printing")
        self.assertEqual(self.titles(), ["Print started", "Print resumed"])

    def test_going_on_after_a_power_cut_is_the_same_print(self):
        # QIDI's resume starts the file again; its "Print started" went out before the power cut. The macros still follow it.
        self.printer.objects["virtual_sdcard"]._printer_off_power_resume = lambda: None
        self.look("printing", "a.gcode")
        self.printer.objects["virtual_sdcard"]._printer_off_power_resume = None
        self.assertEqual(self.calls, [])
        self.look("paused")
        self.look("printing")
        self.assertEqual(self.titles(), ["Print resumed"])
        self.assertEqual(self.status(), {"job": T0, "name": "a.gcode"})

    def test_a_name_that_would_break_the_macros_is_cleaned(self):
        self.look("printing", "models/Wieża \"v2\" #1; x*y's a\\b\t.gcode")
        self.assertEqual(self.status()["name"], "Wieża v2 1 xys ab.gcode")
        self.assertTrue(self.calls[0][0][3].startswith("Wieża v2 1 xys ab.gcode\n"))

    def test_an_empty_name_still_says_something(self):
        self.look("printing", "")
        self.assertEqual(self.status()["name"], "print")

    def test_a_sender_that_cannot_start_never_disturbs_klipper_and_is_not_repeated(self):
        attempts = []

        def broken(args, **kw):
            attempts.append(args)
            raise OSError("Cannot allocate memory")
        self.watch.popen = broken
        with self.assertLogs(level="ERROR"):
            wake = self.look("printing", "a.gcode")
        self.assertGreater(wake, self.printer.reactor.now)
        self.look()
        self.assertEqual(len(attempts), 1)
        self.assertEqual(self.status()["job"], T0)

    def test_a_missing_printer_object_is_logged_once_and_never_raised(self):
        del self.printer.objects["print_stats"]
        with self.assertLogs(level="ERROR") as logged:
            for _ in range(5):
                self.assertGreater(self.look(), self.printer.reactor.now)
        self.assertEqual(len(logged.records), 1)

    def test_finished_senders_are_collected(self):
        self.look("printing", "a.gcode")
        self.senders[0].done = True
        self.look()
        polled = self.senders[0].polled
        self.look()
        self.assertEqual(self.senders[0].polled, polled)      # forgotten after it ended

    def test_it_looks_again_within_half_a_second(self):
        wake = self.look()
        self.assertGreater(wake, self.printer.reactor.now)
        self.assertLessEqual(wake, self.printer.reactor.now + 0.5)

    def test_the_module_installs_and_loads_it(self):
        manifest = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["files"]["/home/qidi/klipper/klippy/extras/q2_print_start.py"],
                         {"source": "files/q2_print_start.py"})
        self.assertIn("\n[q2_print_start]\n", (MODULE / "files" / "q2_notify.cfg").read_text(encoding="utf-8"))
        self.assertIn("klipper", manifest["restart"])


FAKE_CURL = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_CURL_OUT"], "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
"""

FAKE_ETA = """#!/bin/sh
case "$1" in --layers) echo 192 ;; *) echo 3586 ;; esac
"""


@unittest.skipIf(sys.platform == "win32", "runs the printer's sh sender; run in WSL/Linux")
class PrintStartWithTheRealSenderTests(unittest.TestCase):
    def test_the_phone_gets_name_layers_estimate_and_the_photo_button(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "curl.py").write_text(FAKE_CURL)
            (d / "eta.sh").write_text(FAKE_ETA)
            (d / "conf").write_text("ENABLED=1\nNTFY_SERVER=https://ntfy.example\nEVENTS_TOPIC=ev\nCMD_TOPIC=cmd\n")
            env = {"Q2_NOTIFY_CONF": str(d / "conf"), "Q2_NOTIFY_CURL": "python3 %s" % (d / "curl.py"),
                   "Q2_NOTIFY_ETA": "sh %s" % (d / "eta.sh"), "FAKE_CURL_OUT": str(d / "out"), "TZ": "UTC",
                   "Q2_NOTIFY_NOW": "1000000000"}
            printer = Printer()
            module = load()
            module.SEND = str(SEND)
            watch = module.load_config(Config(printer))
            watch.clock = lambda: T0
            printer.handlers["klippy:ready"]()
            printer.objects["print_stats"].state = "printing"
            printer.objects["print_stats"].filename = "Wieża 12mm | v2.gcode.3mf"
            with mock.patch.dict(os.environ, env):
                printer.reactor.timers[0][0](101.0)
                watch.senders[0].wait(timeout=30)
            (call,) = [json.loads(l) for l in (d / "out").read_text().splitlines()]
            body = json.loads(call[call.index("-d") + 1])
        self.assertEqual(body["title"], "Print started")
        self.assertEqual(body["message"], "Wieża 12mm | v2.gcode.3mf\n192 layers\n"
                                          "estimated 59 min + preparing, done after 02:46")
        self.assertEqual([(a["label"], a["body"]) for a in body["actions"]],
                         [("Get a photo", "photo"), ("Stop print", "stop %d" % T0)])
        self.assertEqual([a["clear"] for a in body["actions"]], [False, False])    # the question comes in a second message


if __name__ == "__main__":
    unittest.main()
