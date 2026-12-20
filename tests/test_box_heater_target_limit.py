#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""box-heater-target-limit: a Box heater gets the same upper limit as QIDI's chamber (20.12.2026).

QIDI's SET_HEATER_TEMPERATURE checks target_min_temp/target_max_temp only for "heater_generic chamber" (the chamber's own
branch); every other heater, the Box heaters included, is only checked against the physical min_temp/max_temp. QIDI's
box_config.py copies target_max_temp into every Box heater section, so the limit is in the configuration and was not
looked at. The guard sits in that command (a G-code error goes back to whoever sent it), not in Heater.set_temp: other
QIDI files (homing_heaters, verify_heater, the fans) call set_temp too, and an error raised there inside a timer would
stop Klipper.

No Box was at hand: the test runs the source of the module's edit against a pretend heater, and, when the unpacked stock
heaters.py is on this computer, the real command of the real patched file. The limit of a real Box is not known.
"""
import ast
import json
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEATERS = "/home/qidi/klipper/klippy/extras/heaters.py"
STOCK = ROOT / "work" / "stock" / "files" / HEATERS.lstrip("/")
MODULES = ("box-heater-keepalive", "heater-comm-loss-message", "box-heater-target-limit")
BOX, CHAMBER, BED = "heater_generic heater_box1", "heater_generic chamber", "heater_bed"


class CommandError(Exception):
    pass


def edits(module):
    spec = json.loads((ROOT / "modules" / module / "module.json").read_text(encoding="utf-8"))["files"][HEATERS]
    return spec["edits"]


class GCmd:
    def __init__(self, target):
        self.target = target

    def get_float(self, name, default=0., **kw):
        return self.target if name == "TARGET" else default

    def get_int(self, name, default=0, **kw):
        return default

    def respond_info(self, text):
        pass


def heater(method, name, target_max=999., max_temp=110., target_min=0., min_temp=0.):
    """A pretend heater around the given command; `calls` says where the command ended up."""
    calls = []
    pheaters = types.SimpleNamespace(set_temperature=lambda h, t, wait=False: calls.append(("set", t)),
                                     lookup_heater=lambda n: types.SimpleNamespace(target_temp=0.))
    ns = {"logging": types.SimpleNamespace(debug=lambda *a: None)}
    exec(method, ns)
    obj = types.SimpleNamespace(
        name=name, target_max_temp=target_max, max_temp=max_temp, target_min_temp=target_min, min_temp=min_temp,
        heat_with_heater_bed=False, heat_with_heater_bed_tem_add=0., can_wait=True, calls=calls,
        printer=types.SimpleNamespace(lookup_object=lambda n: pheaters, command_error=CommandError))
    return obj, ns["Heater"].cmd_SET_HEATER_TEMPERATURE


def fragment_method():
    """QIDI's command as far as the module touches it: its first two lines, the edited lines, a stand-in for the rest."""
    (old, new), = edits("box-heater-target-limit")
    new = new.replace("\r\n", "\n")
    return ("class Heater:\n    def cmd_SET_HEATER_TEMPERATURE(self, gcmd):\n"
            "        temp = gcmd.get_float('TARGET', 0.)\n" + new +
            "            self.calls.append(('chamber', temp))\n        else:\n"
            "            self.calls.append(('set', temp))\n")


def stock_method():
    """The real command of the real heaters.py with every edit of the modules that touch the file."""
    text = STOCK.read_bytes().decode("utf-8")
    for module in MODULES:
        for old, new in edits(module):
            assert text.count(old) == 1, (module, old)
            text = text.replace(old, new)
    text = text.replace("\r\n", "\n")
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Heater")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "cmd_SET_HEATER_TEMPERATURE")
    return "import logging\nclass Heater:\n" + ast.get_source_segment(text, fn, padded=True)


class Limit:
    """The same cases for the fragment and for the real file."""

    def run_cmd(self, name, target, **limits):
        obj, cmd = heater(self.method(), name, **limits)
        cmd(obj, GCmd(target))
        return obj.calls

    def refused(self, name, target, **limits):
        with self.assertRaisesRegex(CommandError, r"out of range") as ctx:
            self.run_cmd(name, target, **limits)
        return str(ctx.exception)

    def test_a_box_heater_above_its_limit_is_refused(self):
        text = self.refused(BOX, 70., target_max=65.)
        self.assertIn("70.0", text)
        self.assertIn("65.0", text)

    def test_a_box_heater_at_and_below_its_limit_is_set(self):
        for target in (65., 64.9, 30.):
            self.assertEqual(self.run_cmd(BOX, target, target_max=65.), [("set", target)])

    def test_off_is_always_allowed(self):
        self.assertEqual(self.run_cmd(BOX, 0., target_max=65.), [("set", 0.)])

    def test_every_box_heater_counts(self):
        for n in range(1, 5):
            self.refused("heater_generic heater_box%d" % n, 70., target_max=65.)

    def test_without_the_key_the_limit_is_the_physical_one(self):
        """No target_max_temp in the Box configuration: 999, so only max_temp counts, as before."""
        self.assertEqual(self.run_cmd(BOX, 100., target_max=999., max_temp=110.), [("set", 100.)])
        self.refused(BOX, 120., target_max=999., max_temp=110.)

    def test_the_physical_limit_still_wins_when_it_is_lower(self):
        self.refused(BOX, 90., target_max=120., max_temp=85.)

    def test_the_chamber_goes_its_own_way(self):
        calls = self.run_cmd(CHAMBER, 50., target_max=65.)  # the fragment ends in its stand-in, the real file in set_temperature
        self.assertEqual([t for _where, t in calls], [50.])

    def test_bed_and_nozzle_are_not_touched(self):
        for name in (BED, "extruder"):
            self.assertEqual(self.run_cmd(name, 70., target_max=65.), [("set", 70.)])


class FragmentTest(Limit, unittest.TestCase):
    def method(self):
        return fragment_method()

    def test_the_edit_is_a_text_replacement_with_windows_line_ends(self):
        (old, new), = edits("box-heater-target-limit")
        self.assertTrue(old.endswith("\r\n") and "\n" not in old.replace("\r\n", ""))
        self.assertNotIn("\r\n", new.replace("\r\n", ""))
        self.assertTrue(new.startswith(old.split("\r\n")[0] + "\r\n"))  # QIDI's own first line stays
        self.assertTrue(new.endswith(old.split("\r\n")[-2] + "\r\n"))  # and its last one
        self.assertIn("q2-box-heater-target-limit", new)

    def test_it_never_touches_set_temp(self):
        """set_temp is called from timers (homing_heaters, verify_heater): an error there would stop Klipper."""
        (old, new), = edits("box-heater-target-limit")
        self.assertNotIn("def set_temp", old + new)
        self.assertNotIn("set_temp(", new)


@unittest.skipUnless(STOCK.exists(), "the unpacked stock heaters.py is not on this computer")
class RealFileTest(Limit, unittest.TestCase):
    def method(self):
        return stock_method()

    def test_the_chamber_is_still_limited_by_qidis_own_check(self):
        self.refused(CHAMBER, 70., target_max=65.)

    def test_the_three_modules_edit_the_same_file_without_touching_each_other(self):
        text = STOCK.read_bytes().decode("utf-8")
        once = {}
        for module in MODULES:
            for old, new in edits(module):
                self.assertEqual(text.count(old), 1, module)
                once[module] = old
        olds = sorted(once.values(), key=text.index)
        for a, b in zip(olds, olds[1:]):
            self.assertLessEqual(text.index(a) + len(a), text.index(b))  # no overlap


if __name__ == "__main__":
    unittest.main()
