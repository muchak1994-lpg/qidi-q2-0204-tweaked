#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""ai-fixes: a Stop ends like every stock Stop, whoever sends it (screen, ntfy, Fluidd).

Decision of the owner (30.11.2026): Stop of the waiting foreign-object check = cancel the check, then QIDI's CANCEL_PRINT
once. One exception: while a filament drying runs and nothing prints, a web Stop does nothing, because the stock macro would
switch the heaters off. Every other Stop is QIDI's.
The test runs the source of the module's own edits (ai_func_manager.py, pause_resume.py, gcode.py) with a pretend printer.
"""
import json
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "ai-fixes" / "module.json"
AI = "/home/qidi/klipper/klippy/extras/ai_func_manager.py"
PR = "/home/qidi/klipper/klippy/extras/pause_resume.py"
GC = "/home/qidi/klipper/klippy/gcode.py"


def edit(path, needle):
    edits = json.loads(MODULE.read_text(encoding="utf-8"))["files"][path]["edits"]
    return next(new for _old, new in edits if needle in new).replace("\r\n", "\n")


class Gcode:
    def __init__(self, world):
        self.world, self.messages = world, []

    def respond_info(self, text):
        self.messages.append(text)

    def create_gcode_command(self, *a):
        return a

    def run_script(self, text):
        self.world.run(text)


class World:
    """Klipper in miniature: what the stock macro CANCEL_PRINT would do is written down, not simulated."""

    def __init__(self, state="printing", waiting=False, homed="xyz", drying=None, marker=0):
        self.log, self.state, self.homed = [], state, homed
        self.sd = types.SimpleNamespace(current_file=object() if waiting else None, active=False, canceled=0,
                                        work_timer=None, must_pause_work=False, do_resume=lambda: None)
        self.sd.is_active = lambda: self.sd.active
        self.sd.do_cancel = self.sd_cancel
        self.sd._reset_file = lambda: self.log.append("reset_file")
        self.pause = types.SimpleNamespace(is_paused=False, sd_paused=False, pause_command_sent=False)
        self.stats = types.SimpleNamespace(get_status=lambda t: {"state": self.state})
        self.saved = types.SimpleNamespace(cmd_SAVE_VARIABLE=lambda c: None)
        # the live printer reports "drying": {} when nothing has dried
        self.drying = {} if drying is None else drying
        mcc = types.SimpleNamespace(get_status=lambda t: {"drying": self.drying})
        idle = types.SimpleNamespace(get_status=lambda t: {"active": marker})
        objects = {"virtual_sdcard": self.sd, "pause_resume": self.pause, "print_stats": self.stats, "save_variables": self.saved,
                   "multi_color_controller": mcc, "gcode_macro _Q2_DRY_IDLE": idle}
        self.objects = objects
        self.printer = types.SimpleNamespace(lookup_object=lambda n, *a: objects.get(n, a[0]) if a else objects[n],
                                             get_reactor=lambda: types.SimpleNamespace(monotonic=lambda: 0.0))
        self.gcode = Gcode(self)
        ns = {}
        exec("class AI:\n" + edit(AI, "def foreign_preflight_command"), ns)
        self.ai = ns["AI"]()
        self.ai.printer, self.ai.gcode = self.printer, self.gcode
        self.ai.ai_error_type, self.ai.save_variables = None, self.saved
        self.ai._foreign_preflight = None
        self.ai._foreign_check_sd = None
        objects["ai_func_manager"] = self.ai
        if waiting:
            self.ai._foreign_preflight = {"sd": self.sd, "file": self.sd.current_file, "phase": "held", "notice": None}
            self.ai._foreign_check_sd = self.sd
            self.pause.is_paused = self.pause.sd_paused = True
            self.state = "paused"
        # pause_resume.py: the webhook handler
        ns2 = {}
        # The edit ends at the stock line "if ...:"; what follows is stock code, here a stand-in that records what stock does.
        stock_rest = "            self.v_sd.do_cancel()\n        self.gcode.run_script(\"CANCEL_PRINT\")\n"
        exec("class PR:\n" + edit(PR, "def _handle_cancel_request") + stock_rest, ns2)
        self.pr = ns2["PR"]()
        self.pr.printer, self.pr.gcode, self.pr.v_sd = self.printer, self.gcode, self.sd
        self.pr.is_sd_active = lambda: self.sd.active
        self.pr.sd_paused = False

    def sd_cancel(self):
        self.log.append("sd.do_cancel")
        self.sd.current_file = None
        self.sd.active = False

    def run(self, text):
        # a G-code command goes through Klipper's loop with the module's hook in it (gcode.py edit)
        self.command(text)

    def command(self, cmd):
        self.run_hooked(cmd)

    def run_hooked(self, cmd):
        src = edit(GC, "foreign_preflight_command")
        lines = src.rstrip("\n").split("\n")
        # lines are inside "for ...:" in Klipper (the continue); wrap them the same way
        # (the edit is the body of Klipper's "try:"; the stock "except" below it is stood in for here)
        code = ("def hooked(self, cmd, gcmd, handler):\n    for _ in [0]:\n" + "\n".join(lines) +
                "\n            except Exception:\n                raise\n")
        ns = {}
        exec(code, ns)
        gcmd = types.SimpleNamespace(ack=lambda: self.log.append("ack"))
        ns["hooked"](types.SimpleNamespace(printer=self.printer), cmd, gcmd, lambda g: self.handler(cmd))

    def handler(self, cmd):
        # what the stock command does: the macro CANCEL_PRINT lowers the bed, parks and switches the motors off, once
        if cmd == "CANCEL_PRINT":
            self.log.append("MACRO CANCEL_PRINT" + (" (bed down to Z100)" if "xyz" in self.homed else " (no move)"))
            self.state = "cancelled"
            self.homed = ""                                          # M84 at the end of the macro
        else:
            self.log.append("handler " + cmd)

    def webhook_cancel(self):
        self.pr._handle_cancel_request(None)

    def macros(self):
        return [x for x in self.log if x.startswith("MACRO")]


class StopOfTheWaitingCheck(unittest.TestCase):
    def test_a_stop_of_the_waiting_check_runs_the_stock_stop_once(self):
        w = World(waiting=True)
        w.webhook_cancel()
        self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (bed down to Z100)"])
        self.assertIsNone(w.ai._foreign_preflight)
        self.assertIn("sd.do_cancel", w.log)

    def test_the_check_is_cancelled_before_the_stock_stop(self):
        w = World(waiting=True)
        w.webhook_cancel()
        self.assertLess(w.log.index("sd.do_cancel"), w.log.index("MACRO CANCEL_PRINT (bed down to Z100)"))

    def test_the_same_stop_typed_as_gcode_runs_the_macro_once(self):
        w = World(waiting=True)
        w.command("CANCEL_PRINT")
        self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (bed down to Z100)"])
        self.assertNotIn("ack", w.log)

    def test_without_homed_axes_the_stock_stop_does_not_move(self):
        w = World(waiting=True, homed="")
        w.webhook_cancel()
        self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (no move)"])

    def test_continue_is_not_a_stop(self):
        w = World(waiting=True)
        w.command("RESUME")
        self.assertEqual(w.macros(), [])


DRYING = {"extra": {"dry_state": 1}}
IDLE_STATES = ("standby", "cancelled", "complete", "error")
KEPT = "Filament drying is running: nothing stopped. Stop the drying on the drying screen."


class StopWhileDrying(unittest.TestCase):
    # owner, 30.11.2026: Stop should look and work like QIDI's, but must not break a filament drying.
    def test_a_stop_with_no_print_leaves_the_drying_alone_in_every_idle_state(self):
        for state in IDLE_STATES:
            with self.subTest(state):
                w = World(state=state, drying=DRYING)
                w.webhook_cancel()
                self.assertEqual(w.macros(), [])
                self.assertEqual(w.gcode.messages, [KEPT])

    def test_a_box_unit_that_dries_counts_too(self):
        w = World(state="standby", drying={"extra": {"dry_state": 0}, "box1": {"dry_state": 1}})
        w.webhook_cancel()
        self.assertEqual(w.macros(), [])

    def test_the_marker_of_the_drying_idle_timeout_counts_too(self):
        w = World(state="standby", marker=1)
        w.webhook_cancel()
        self.assertEqual(w.macros(), [])

    def test_a_stop_during_a_print_is_stock_whatever_the_drying_status_says(self):
        w = World(state="printing", drying=DRYING)
        w.sd.active = True
        w.webhook_cancel()
        self.assertEqual(len(w.macros()), 1)

    def test_a_stop_during_a_pause_is_stock_whatever_the_drying_status_says(self):
        w = World(state="paused", drying=DRYING)
        w.pr.sd_paused = True
        w.webhook_cancel()
        self.assertEqual(len(w.macros()), 1)

    def test_the_macro_typed_during_a_drying_still_works_like_stock(self):
        w = World(state="standby", drying=DRYING)
        w.command("CANCEL_PRINT")                 # typed on purpose: the exception is only for the stop buttons
        self.assertEqual(len(w.macros()), 1)


class StopWithoutDryingIsStock(unittest.TestCase):
    def test_a_stop_with_no_print_and_no_drying_runs_the_stock_stop(self):
        for state in IDLE_STATES:
            with self.subTest(state):
                w = World(state=state)
                w.webhook_cancel()
                self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (bed down to Z100)"])
                self.assertEqual(w.gcode.messages, [])

    def test_a_second_stop_after_the_first_moves_nothing(self):
        w = World(waiting=True)
        w.webhook_cancel()
        w.webhook_cancel()
        self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (bed down to Z100)", "MACRO CANCEL_PRINT (no move)"])

    def test_an_unknown_drying_status_is_treated_as_not_drying(self):
        for drying in ({"extra": None}, {"extra": {"dry_state": "?"}}, "?", None):
            with self.subTest(str(drying)):
                w = World(state="standby")
                w.drying = drying
                w.webhook_cancel()
                self.assertEqual(len(w.macros()), 1)

    def test_missing_status_objects_leave_the_stock_stop(self):
        w = World(state="standby")
        del w.objects["multi_color_controller"], w.objects["gcode_macro _Q2_DRY_IDLE"]
        w.webhook_cancel()
        self.assertEqual(len(w.macros()), 1)


class NormalPrintIsStock(unittest.TestCase):
    def test_a_stop_during_a_print_still_reaches_the_stock_path(self):
        w = World(state="printing")
        w.sd.active = True
        w.webhook_cancel()
        self.assertIn("sd.do_cancel", w.log)
        self.assertEqual(w.macros(), ["MACRO CANCEL_PRINT (bed down to Z100)"])

    def test_a_stop_during_a_stock_pause_still_reaches_the_stock_path(self):
        w = World(state="paused")
        w.pr.sd_paused = True
        w.webhook_cancel()
        self.assertEqual(len(w.macros()), 1)

    def test_the_macro_typed_with_no_print_still_works_like_stock(self):
        w = World(state="standby")
        w.command("CANCEL_PRINT")                 # typed in the console: the guard is only on the web stop
        self.assertEqual(len(w.macros()), 1)


if __name__ == "__main__":
    unittest.main()
