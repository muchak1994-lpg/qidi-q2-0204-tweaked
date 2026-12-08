#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""resume-idle-guard: the long time limit of a pause stays until the print really goes on.

QIDI's RESUME_PRINT puts the short idle limit (300 s) back before it heats and primes. A resume that breaks half way
then leaves a paused print with that short limit, and Klipper switches everything off. The module puts the limit back
after BASE_RESUME and watches the nozzle for a resume that never got there.

The macros run in a small stand-in for Klipper. QIDI's files are needed for the built macros; without them, or without
jinja2, those tests are skipped.
"""
import json
import re
import sys
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import firmware  # noqa: E402

MID = "resume-idle-guard"
MODULE = ROOT / "modules" / MID / "module.json"
CFG = "/home/qidi/printer_data/config/klipper-macros-qd/q2_resume_guard.cfg"
MACROS = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
GUARD = "_TWEAKED_RESUME_GUARD"
CHECK = "_TWEAKED_RESUME_GUARD_CHECK"
RESTORE = "SET_IDLE_TIMEOUT TIMEOUT={printer.configfile.settings.idle_timeout.timeout}"
LONG, SHORT = 259200, 300


def module():
    return json.loads(MODULE.read_text(encoding="utf-8"))


def new_file():
    return (MODULE.parent / module()["files"][CFG]["source"]).read_text(encoding="utf-8")


def sections(text):
    """{(kind, name): gcode template} of a Klipper config text."""
    found, current, in_gcode = {}, None, False
    for line in text.replace("\r\n", "\n").split("\n"):
        head = re.match(r"\[([a-z_]+) ?([^\]]*)\]", line)
        if head:
            current = found.setdefault((head.group(1), head.group(2)), [])
            in_gcode = False
        elif current is None or line.startswith("#"):
            continue
        elif line.startswith("gcode:"):
            in_gcode = True
        elif in_gcode and (not line.strip() or line[0] in " \t"):
            current.append(line.strip())
    return {key: "\n".join(lines) for key, lines in found.items()}


class Broken(Exception):
    pass


class Printer:
    """A paused print on a printer without a QIDI Box (box=True: with one, in the middle of a tool change)."""

    def __init__(self, text, box=False):
        self.sections = sections(text)
        self.paused, self.nozzle, self.bed, self.limit = True, 0, 60, LONG
        self.armed, self.ran, self.said, self.fail = 0, [], [], None
        self.box = box

    def status(self):
        variables = {"box_count": 1, "enable_box": 1, "is_tool_change": 1} if self.box else {"box_count": 0}
        out = {"pause_resume": {"is_paused": self.paused}, "save_variables": {"variables": variables},
               "configfile": {"settings": {"idle_timeout": {"timeout": SHORT}}},
               "extruder": {"target": self.nozzle, "can_extrude": self.nozzle > 170},
               "gcode_macro PRINTER_PARAM": {"clear_x_position": 90, "clear_y_position": 275}}
        if self.box:
            out["box_extras"] = {"here": True}
        return out

    def call(self, name, params=None, kind="gcode_macro"):
        env = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                                 variable_end_string="}")
        text = env.from_string(self.sections[(kind, name)]).render(
            printer=self.status(), params=params or {}, zhop=5, etemp=220, efan=100, echambertemp=0)
        for line in text.split("\n"):
            line = line.split("#")[0].strip()
            if line:
                self.run(line)

    def run(self, line):
        name = line.split()[0]
        params = dict(word.split("=", 1) for word in line.split()[1:] if "=" in word)
        if self.fail and line.startswith(self.fail):
            raise Broken(line)
        self.ran.append(line)
        if name == "SET_IDLE_TIMEOUT":
            self.limit = int(params["TIMEOUT"])
        elif name == "UPDATE_DELAYED_GCODE":
            assert ("delayed_gcode", params["ID"]) in self.sections, line
            self.armed = int(params["DURATION"])
        elif name in ("M104", "M109"):
            self.nozzle = int(line.split("S")[1])
        elif name == "BASE_RESUME":
            self.paused = False
        elif name == "M118":
            self.said.append(line[5:])
        elif name == CHECK:
            self.call(CHECK)

    def resume(self):
        self.call("RESUME_PRINT")

    def guard(self):
        """The delayed_gcode comes due."""
        if self.armed:
            self.armed = 0
            self.call(GUARD, kind="delayed_gcode")


class ModuleTests(unittest.TestCase):
    def test_it_comes_with_every_install(self):
        self.assertTrue(module().get("default", True))

    def test_the_window_of_the_installer_has_a_group_and_a_short_name(self):
        self.assertEqual(module()["group"], "Printing and movement")
        self.assertTrue(0 < len(module()["short"]) <= 48, module()["short"])

    def test_the_new_names_are_ours_and_have_no_digit(self):
        names = [name for kind, name in sections(new_file())]
        self.assertEqual(sorted(names), [GUARD, CHECK])
        for name in names:
            self.assertFalse(re.search(r"\d", name), name)

    def test_no_message_has_a_semicolon(self):
        for line in new_file().split("\n"):
            if "M118" in line:
                self.assertNotIn(";", line)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class GuardTests(unittest.TestCase):
    def printer(self, paused, nozzle):
        p = Printer(new_file())
        p.paused, p.nozzle, p.armed = paused, nozzle, SHORT
        p.guard()
        return p

    def test_a_pause_left_hot_gets_its_nozzle_heater_switched_off(self):
        p = self.printer(True, 220)
        self.assertEqual((p.nozzle, p.bed, p.limit, p.paused), (0, 60, LONG, True))
        self.assertTrue(p.said)

    def test_a_running_print_is_left_alone(self):
        p = self.printer(False, 220)
        self.assertEqual((p.nozzle, p.ran, p.said), (220, [CHECK], []))

    def test_a_cold_nozzle_gets_no_message(self):
        self.assertEqual(self.printer(True, 0).said, [])


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class BuiltMacroTests(unittest.TestCase):
    """RESUME_PRINT and PAUSE as the printer gets them."""

    @classmethod
    def setUpClass(cls):
        if not firmware.INDEX.is_file():
            raise unittest.SkipTest("QIDI's files are not here")
        chosen = [m for m in build.load_modules() if m.get("default", True) and not m.get("generate")
                  and MACROS in m.get("files", {})]
        stock = firmware.extract_many([MACROS])
        only = [dict(m, files={MACROS: m["files"][MACROS]}) for m in chosen]
        files, _ = build.build(only, stock_reader=stock.__getitem__, with_sources=False)
        cls.macros = files[MACROS].decode("utf-8").replace("\r\n", "\n")
        cls.text = cls.macros + "\n" + new_file()

    def body(self, name):
        part = self.macros.split("[gcode_macro %s]\n" % name, 1)[1]
        return re.split(r"\n\[", part, maxsplit=1)[0]

    def test_the_short_limit_comes_back_only_after_the_print_goes_on(self):
        lines = [line.split("#")[0].strip() for line in self.body("RESUME_PRINT").split("\n")]
        restores = [i for i, line in enumerate(lines) if line == RESTORE]
        resumes = [i for i, line in enumerate(lines) if line == "BASE_RESUME"]
        self.assertEqual((len(restores), len(resumes)), (2, 2))        # with a Box tool change and without
        self.assertEqual(restores, [i + 1 for i in resumes])

    def test_a_resume_that_works(self):
        for box in (False, True):
            p = Printer(self.text, box)
            p.resume()
            self.assertEqual((p.paused, p.limit, p.armed), (False, SHORT, SHORT), box)
            p.guard()
            self.assertEqual((p.nozzle, p.said), (220, []), box)

    def test_a_resume_that_breaks_keeps_the_pause_and_later_cools_the_nozzle(self):
        for box in (False, True):
            p = Printer(self.text, box)
            p.fail = "RESTORE_GCODE_STATE"
            with self.assertRaises(Broken):
                p.resume()
            self.assertEqual((p.paused, p.limit, p.nozzle, p.armed), (True, LONG, 220, SHORT), box)
            p.guard()
            self.assertEqual((p.nozzle, p.bed, p.limit), (0, 60, LONG), box)

    def test_a_new_pause_ends_the_watch_of_the_last_resume(self):
        pause = self.body("PAUSE")
        self.assertIn("UPDATE_DELAYED_GCODE ID=%s DURATION=0" % GUARD, pause)
        self.assertLess(pause.index("M104 S0"), pause.index("DURATION=0"))


if __name__ == "__main__":
    unittest.main()
