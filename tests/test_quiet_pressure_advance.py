#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""quiet-pressure-advance: no console line for a pressure-advance change while a print runs (21.12.2026).

Klipper's SET_PRESSURE_ADVANCE answers every call with two lines ("pressure_advance: ..." and
"pressure_advance_smooth_time: ..."). With adaptive pressure advance that is a call every second or two for the whole
print; on the owner's printer 963 of the 1000 lines Moonraker keeps for the console were these two (36 a minute on average, up to 54),
so every real message was pushed out within 20 to 30 minutes. Fluidd's own filter only hides the lines from view, Moonraker
stores them all. The module drops the answer while a print is running (virtual_sdcard.is_active()). The pressure
advance itself is set exactly as before, the rollover info that Klipper writes to its log on a shutdown is still
written, and a call made when no print runs (or when there is no virtual_sdcard) still answers.

The test runs the source of the module's edit against a pretend extruder, and, when the unpacked stock extruder.py
is on this computer, the real command of the real patched file.
"""
import ast
import hashlib
import json
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTRUDER = "/home/qidi/klipper/klippy/kinematics/extruder.py"
STOCK = ROOT / "work" / "stock" / "files" / EXTRUDER.lstrip("/")
MODULE = "quiet-pressure-advance"
HEAD = ("    def cmd_SET_PRESSURE_ADVANCE(self, gcmd):\n"
        "        pressure_advance = gcmd.get_float('ADVANCE', self.pressure_advance, minval=0.)\n"
        "        smooth_time = gcmd.get_float('SMOOTH_TIME', self.pressure_advance_smooth_time, minval=0., maxval=.200)\n"
        "        self._set_pressure_advance(pressure_advance, smooth_time)\n"
        "        msg = (\"pressure_advance: %.6f\\n\"\n"
        "               \"pressure_advance_smooth_time: %.6f\"\n"
        "               % (pressure_advance, smooth_time))\n")


def module_json():
    return json.loads((ROOT / "modules" / MODULE / "module.json").read_text(encoding="utf-8"))


def edits():
    return module_json()["files"][EXTRUDER]["edits"]


class GCmd:
    def __init__(self, advance=0.045, smooth=0.03):
        self.advance, self.smooth, self.said = advance, smooth, []

    def get_float(self, name, default=0., **kw):
        return {"ADVANCE": self.advance, "SMOOTH_TIME": self.smooth}.get(name, default)

    def respond_info(self, text, log=True):
        self.said.append((text, log))


def extruder(method, printing=None):
    """A pretend ExtruderStepper. printing: True/False = a virtual_sdcard with that is_active(), None = no virtual_sdcard."""
    sets, rollover = [], []

    def lookup_object(name, default=None):
        if name == "virtual_sdcard" and printing is not None:
            return types.SimpleNamespace(is_active=lambda: printing)
        return default

    ns = {}
    exec(method, ns)
    obj = types.SimpleNamespace(
        name="extruder", pressure_advance=0.04, pressure_advance_smooth_time=0.03, sets=sets, rollover=rollover,
        _set_pressure_advance=lambda pa, st: sets.append((pa, st)),
        printer=types.SimpleNamespace(lookup_object=lookup_object,
                                      set_rollover_info=lambda n, t: rollover.append((n, t))))
    return obj, ns["ExtruderStepper"].cmd_SET_PRESSURE_ADVANCE


def fragment_method():
    """QIDI's command as far as the module touches it: its first lines, then the edit's new text."""
    (old, new), = edits()
    return "class ExtruderStepper:\n" + HEAD + new.replace("\r\n", "\n")


def stock_method():
    """The real command of the real extruder.py with the module's edit."""
    text = STOCK.read_bytes().decode("utf-8")
    (old, new), = edits()
    assert text.count(old) == 1, old
    text = text.replace(old, new).replace("\r\n", "\n")
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ExtruderStepper")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "cmd_SET_PRESSURE_ADVANCE")
    return "class ExtruderStepper:\n" + ast.get_source_segment(text, fn, padded=True)


class Quiet:
    """The same cases for the fragment and for the real file."""

    def call(self, printing, advance=0.045, smooth=0.03):
        obj, cmd = extruder(self.method(), printing)
        gcmd = GCmd(advance, smooth)
        cmd(obj, gcmd)
        return obj, gcmd

    def test_during_a_print_there_is_no_answer(self):
        _obj, gcmd = self.call(True)
        self.assertEqual(gcmd.said, [])

    def test_during_a_print_the_pressure_advance_is_still_set(self):
        obj, _gcmd = self.call(True, advance=0.046, smooth=0.035)
        self.assertEqual(obj.sets, [(0.046, 0.035)])

    def test_during_a_print_the_log_info_is_still_written(self):
        """set_rollover_info ends up in Klipper's log on a shutdown: it stays."""
        obj, _gcmd = self.call(True, advance=0.046)
        self.assertEqual(len(obj.rollover), 1)
        self.assertIn("pressure_advance: 0.046000", obj.rollover[0][1])

    def test_without_a_print_it_answers_as_before(self):
        obj, gcmd = self.call(False, advance=0.05)
        self.assertEqual(obj.sets, [(0.05, 0.03)])
        self.assertEqual(gcmd.said, [("pressure_advance: 0.050000\npressure_advance_smooth_time: 0.030000", False)])

    def test_without_a_virtual_sdcard_it_answers_as_before(self):
        _obj, gcmd = self.call(None)
        self.assertEqual(len(gcmd.said), 1)

    def test_every_call_of_a_print_is_quiet(self):
        for pa in (0.040, 0.041, 0.046, 0.0):
            self.assertEqual(self.call(True, advance=pa)[1].said, [])


class FragmentTest(Quiet, unittest.TestCase):
    def method(self):
        return fragment_method()

    def test_the_edit_is_a_text_replacement_with_windows_line_ends(self):
        (old, new), = edits()
        self.assertTrue(old.endswith("\r\n") and "\n" not in old.replace("\r\n", ""))
        self.assertNotIn("\n", new.replace("\r\n", ""))
        self.assertTrue(new.startswith(old.split("\r\n")[0] + "\r\n"))  # Klipper's own first line stays
        self.assertIn("q2-quiet-pressure-advance", new)

    def test_it_only_wraps_the_answer(self):
        (old, new), = edits()
        self.assertIn("gcmd.respond_info(msg, log=False)", old)
        self.assertIn("gcmd.respond_info(msg, log=False)", new)  # same call, now inside a condition
        self.assertIn("is_active()", new)
        self.assertNotIn("_set_pressure_advance", old + new)  # the setting itself is not touched

    def test_the_module_says_what_it_needs(self):
        m = module_json()
        self.assertEqual(m["id"], MODULE)
        self.assertEqual(m["restart"], ["klipper"])
        self.assertEqual(list(m["files"]), [EXTRUDER])

    def test_no_other_module_edits_extruder_py(self):
        for path in (ROOT / "modules").glob("*/module.json"):
            if path.parent.name == MODULE:
                continue
            files = json.loads(path.read_text(encoding="utf-8")).get("files", {})
            self.assertNotIn(EXTRUDER, files, path.parent.name)


@unittest.skipUnless(STOCK.exists(), "the unpacked stock extruder.py is not on this computer")
class RealFileTest(Quiet, unittest.TestCase):
    def method(self):
        return stock_method()

    def test_the_stock_hash_in_the_module_is_the_real_one(self):
        self.assertEqual(module_json()["files"][EXTRUDER]["stock_sha256"], hashlib.sha256(STOCK.read_bytes()).hexdigest())

    def test_the_text_to_replace_is_there_exactly_once(self):
        (old, _new), = edits()
        self.assertEqual(STOCK.read_bytes().decode("utf-8").count(old), 1)

    def test_the_patched_file_is_valid_python(self):
        text = STOCK.read_bytes().decode("utf-8")
        (old, new), = edits()
        ast.parse(text.replace(old, new).replace("\r\n", "\n"))


if __name__ == "__main__":
    unittest.main()
