#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Dark mode really blinds the spaghetti detection: Klipper keeps a mark fresh while dark mode lasts
(dark-mode-light, q2_dark_marker.py) and the gate inside the AI service (algo-app-gate) shows the models a grey frame
as long as the mark is fresh, however bright the chamber is. A stale mark blinds nothing.
"""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:  # the gate needs numpy (the AI service has it)
    np = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_notify_photo import Obj, Reactor  # noqa: E402

DARK = ROOT / "modules" / "dark-mode-light"
MARKER = DARK / "files" / "q2_dark_marker.py"
GATE = ROOT / "modules" / "algo-app-gate" / "files" / "q2gate" / "__init__.py"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Klipper:
    def __init__(self, path):
        self.reactor, self.handlers = Reactor(), {}
        self.smart = Obj(q2_night=False, q2_ai_off=False)
        self.ai = Obj(_foreign_check_sd=None)
        self.objects = {"smart_output_pin caselight": self.smart, "ai_func_manager": self.ai}
        self.module = load(MARKER, "q2_dark_marker")
        self.module.PATH = str(path)
        self.extra = self.module.load_config(Obj(get_printer=lambda: self))

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def ready(self):
        self.handlers["klippy:ready"]()

    def run(self, seconds=3):
        self.reactor.run(seconds)


class MarkerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "q2_dark_mode"

    def test_the_mark_is_there_exactly_while_the_detection_is_to_be_off(self):
        k = Klipper(self.path)
        k.ready()
        k.run()
        self.assertFalse(self.path.exists())
        k.smart.q2_ai_off = True
        k.run()
        self.assertTrue(self.path.exists())
        k.smart.q2_ai_off = False
        k.run()
        self.assertFalse(self.path.exists())

    def test_the_mark_is_kept_fresh(self):
        k = Klipper(self.path)
        k.ready()
        k.smart.q2_ai_off = True
        k.run()
        os.utime(self.path, (time.time() - 500,) * 2)
        k.run()
        self.assertLess(abs(time.time() - self.path.stat().st_mtime), 10)

    def test_never_while_the_plate_check_runs(self):
        k = Klipper(self.path)
        k.ready()
        k.smart.q2_ai_off = True
        k.run()
        k.ai._foreign_check_sd = object()
        k.run()
        self.assertFalse(self.path.exists())          # a grey picture would always pass the check

    def test_a_mark_left_over_is_removed_at_the_start(self):
        self.path.write_text("")
        k = Klipper(self.path)
        k.ready()
        self.assertFalse(self.path.exists())

    def test_nothing_gets_out_of_the_timer(self):
        k = Klipper(self.path / "no such folder" / "mark")
        k.ready()
        k.smart.q2_ai_off = True
        with self.assertLogs(level="ERROR"):
            k.run()
        k.run()
        del k.objects["smart_output_pin caselight"], k.objects["ai_func_manager"]
        k.run()

    def test_the_module_ships_it_and_the_dark_mode_has_the_flag_it_reads(self):
        module = json.loads((DARK / "module.json").read_text(encoding="utf-8"))
        files = module["files"]
        self.assertEqual(files["/home/qidi/klipper/klippy/extras/q2_dark_marker.py"],
                         {"source": "files/q2_dark_marker.py"})
        self.assertEqual(files["/home/qidi/printer_data/config/klipper-macros-qd/q2_dark_marker.cfg"],
                         {"source": "files/q2_dark_marker.cfg"})
        self.assertRegex((DARK / "files" / "q2_dark_marker.cfg").read_text(encoding="utf-8"),
                         r"(?m)^\[q2_dark_marker\]$")
        self.assertIn("self.q2_ai_off = not on", json.dumps(files).replace("\\r\\n", "\n"))

    def test_both_sides_mean_the_same_file_and_the_mark_outlives_several_beats(self):
        marker, gate = load(MARKER, "q2_dark_marker"), load(GATE, "q2gate_for_marker")
        self.assertEqual(marker.PATH, gate.DARK_MARK)
        self.assertGreaterEqual(gate.DARK_MAX_AGE, 5 * marker.BEAT)


@unittest.skipIf(np is None, "numpy not installed")
class GateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "q2_dark_mode"
        self.q2gate = load(GATE, "q2gate_dark")
        self.lines = []
        logger = Obj(info=lambda text, *a: self.lines.append(text % a), warning=lambda text, *a: self.lines.append(text % a))
        settings = self.q2gate.Settings({"Q2_GATE_CONF": str(self.path) + ".conf"})
        self.gate = self.q2gate.Gate(settings, logger)
        self.gate.dark_mark = str(self.path)
        self.bright = np.full((120, 160, 3), 200, dtype=np.uint8)

    def seen(self):
        ok, frame = self.gate.apply((True, self.bright))
        return int(frame.mean())

    def test_a_lit_chamber_is_not_shown_while_the_mark_is_fresh(self):
        self.assertEqual(self.seen(), 200)
        self.path.write_text("")
        self.assertEqual(self.seen(), 19)
        self.assertEqual(int(self.bright.mean()), 200)        # the caller's own picture is not damaged
        self.path.unlink()
        self.assertEqual(self.seen(), 200)

    def test_a_stale_mark_blinds_nothing(self):
        self.path.write_text("")
        for age in (61, -61):                                  # also when the clock was set back
            os.utime(self.path, (time.time() - age,) * 2)
            self.assertEqual(self.seen(), 200, age)

    def test_the_buffer_the_caller_passed_is_filled(self):
        self.path.write_text("")
        ok, frame = self.gate.apply((True, self.bright), self.bright)
        self.assertIs(frame, self.bright)
        self.assertEqual(int(frame.mean()), 19)

    def test_the_log_says_when_it_begins_and_ends_not_at_every_frame(self):
        self.path.write_text("")
        for _ in range(5):
            self.seen()
        self.path.unlink()
        for _ in range(5):
            self.seen()
        mine = [line for line in self.lines if "dark mode" in line]
        self.assertEqual(len(mine), 2, mine)

    def test_a_gate_switched_off_by_hand_stays_off(self):
        conf = Path(str(self.path) + ".conf")
        conf.write_text("off")
        self.gate.settings.refresh(force=True)
        self.path.write_text("")
        self.assertEqual(self.seen(), 200)


if __name__ == "__main__":
    unittest.main()
