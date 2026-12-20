#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""idle-timeout-drying: a print started from Fluidd or a slicer is refused while filament is being dried in the chamber.

The spool lies on the plate then, and QIDI's drying timer (multi_color_controller, every 300 s) switches the bed and the
chamber off when the drying time is over, also when a print runs by then: it does not look at the print (QIDI's own
module run against stand-ins on a printer, 20.12.2026). QIDI's screen greys out its Print button during a
drying (bit 0x200 of its state, set from extra.dry_state; read from the program), but nothing stopped a start from Fluidd
or a slicer. So SDCARD_PRINT_FILE, the one command behind every start, is refused before it touches anything.

Our idle timeout (_QIDI_DRY_IDLE_SYNC) asks for more: "drying" AND a heater that is on, because it only guards the heat.
The refusal goes by QIDI's state alone: with the heaters switched off by hand the idle timeout is back at 5 minutes, but
QIDI's timer still runs. That cannot lock the printer: the end of a drying and its Stop clear the state, and QIDI keeps
it in memory only - the module starts with none and reads none back (constructor and klippy:ready, same stand-ins).

The test runs the source of the module's own edit in a pretend virtual_sdcard.
"""
import json
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from test_drying_light import jinja2, macro, render  # noqa: E402

MODULE = ROOT / "modules" / "idle-timeout-drying" / "module.json"
SD = "/home/qidi/klipper/klippy/extras/virtual_sdcard.py"
STOCK = ROOT / "work" / "stock" / "files" / SD.lstrip("/")
START = "    def cmd_SDCARD_PRINT_FILE(self, gcmd):\n"


class Refused(Exception):
    pass


class GCmd:
    error = Refused


def edits():
    spec = json.loads(MODULE.read_text(encoding="utf-8"))["files"].get(SD, {})
    return [(old.replace("\r\n", "\n"), new.replace("\r\n", "\n")) for old, new in spec.get("edits", [])]


def sdcard(controller, busy=False):
    """QIDI's class with the edited start; the rest of the command only writes down that it was reached."""
    (_old, new), = edits()
    ns = {}
    exec("class SD:\n" + new + "        self.reached.append('start')\n", ns)
    sd = ns["SD"]()
    sd.reached, sd.work_timer = [], object() if busy else None
    sd.reactor = types.SimpleNamespace(monotonic=lambda: 5.0)
    objects = {} if controller is None else {"multi_color_controller": controller}
    sd.printer = types.SimpleNamespace(lookup_object=lambda name, default: objects.get(name, default))
    return sd


def says(status):
    return types.SimpleNamespace(get_status=lambda eventtime: status)


class NoPrintWhileDryingTest(unittest.TestCase):
    def start(self, controller, **kw):
        sd = sdcard(controller, **kw)
        sd.cmd_SDCARD_PRINT_FILE(GCmd())
        return sd.reached

    def test_a_start_is_refused_while_the_chamber_dries(self):
        sd = sdcard(says({"drying": {"extra": {"dry_state": 1, "end_time": 1797791834.7}}}))
        with self.assertRaises(Refused) as caught:
            sd.cmd_SDCARD_PRINT_FILE(GCmd())
        self.assertEqual(sd.reached, [])                      # the loaded file, the statistics: nothing was touched
        self.assertIn("drying", str(caught.exception))
        self.assertIn("plate", str(caught.exception))         # why: something lies there

    def test_every_other_state_starts_as_before(self):
        for status in ({"drying": {}},                                               # nothing has dried since the start
                       {"drying": {"extra": {"dry_state": 0, "end_time": 0}}},       # over
                       {"drying": {"box1": {"dry_state": 1, "end_time": 9}}},        # a QIDI Box dries: stays as QIDI made it
                       {"drying": None}, {}, None, {"drying": {"extra": {"dry_state": "?"}}}):
            self.assertEqual(self.start(says(status)), ["start"], status)

    def test_a_controller_that_is_missing_or_fails_never_stops_a_print(self):
        def broken(eventtime):
            raise RuntimeError("no status")
        self.assertEqual(self.start(None), ["start"])
        self.assertEqual(self.start(types.SimpleNamespace(get_status=broken)), ["start"])

    def test_a_running_print_is_still_answered_by_klipper(self):
        with self.assertRaises(Refused) as caught:
            self.start(says({"drying": {}}), busy=True)
        self.assertEqual(str(caught.exception), "SD busy")

    @unittest.skipUnless(STOCK.is_file(), "QIDI's file is not here (CI)")
    def test_the_refusal_stands_before_the_file_is_reset(self):
        text = STOCK.read_bytes().decode("utf-8").replace("\r\n", "\n")
        (old, new), = edits()
        self.assertEqual(text.count(old), 1)
        body = text.replace(old, new).split(START, 1)[1].split("\n    cmd_", 1)[0]
        self.assertLess(body.index("_q2_no_print_while_drying"), body.index("self._reset_file()"))


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class HeatersSwitchedOffByHandTest(unittest.TestCase):
    """The drying still stands in QIDI's state, nothing heats any more."""

    def test_the_idle_timeout_goes_back_to_five_minutes(self):
        out = render(macro("gcode_macro _QIDI_DRY_IDLE_SYNC"), dry=1, heating=False, saved=0)   # saved: our marker is on
        self.assertIn("SET_IDLE_TIMEOUT TIMEOUT=300", out)

    def test_while_it_heats_the_idle_timeout_covers_the_whole_drying(self):
        out = render(macro("gcode_macro _QIDI_DRY_IDLE_SYNC"), dry=1, heating=True, params={"END_TIME": "28800"})
        self.assertIn("SET_IDLE_TIMEOUT TIMEOUT=29400", out)

    def test_the_stop_the_refusal_asks_for_reaches_qidi(self):
        out = render(macro("gcode_macro SET_FILAMENT_DRY"), dry=1, heating=False,
                     params={"END_TIME": "0", "BED_TEMP": "0", "CHAMBER_TEMP": "0"})
        self.assertTrue([line for line in out if line.startswith("QIDI_BASE_SET_FILAMENT_DRY")], out)


if __name__ == "__main__":
    unittest.main()
