#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""short-start-purge: a shorter purge at the print start, only when the same filament is surely still in the nozzle.

The macros of the module run here in a small stand-in for Klipper: every macro is rendered with jinja2 at the moment it
is called, as Klipper does it. QIDI's files are needed only for the last class; without them it is skipped, and so is
everything that renders when jinja2 is not installed.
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

MID = "short-start-purge"
MODULE = ROOT / "modules" / MID / "module.json"
CFG = "/home/qidi/printer_data/config/klipper-macros-qd/q2_short_purge.cfg"
MACROS = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
SENSOR = "filament_switch_sensor filament_switch_sensor"
WATCH = "_TWEAKED_PURGE_WATCH"


def module():
    return json.loads(MODULE.read_text(encoding="utf-8"))


def new_file():
    return (MODULE.parent / module()["files"][CFG]["source"]).read_text(encoding="utf-8")


def sections(text):
    """{(kind, name): {"gcode": template, "variables": {name: number}}} of a Klipper config text."""
    found, current, in_gcode = {}, None, False
    for line in text.replace("\r\n", "\n").split("\n"):
        head = re.match(r"\[(gcode_macro|delayed_gcode) ([^\]]+)\]", line)
        if head:
            current = found.setdefault((head.group(1), head.group(2)), {"gcode": [], "variables": {}})
            in_gcode = False
        elif current is None or line.startswith("#"):
            continue
        elif line.startswith("gcode:"):
            in_gcode = True
        elif line.startswith("variable_"):
            name, value = line[len("variable_"):].split(":", 1)
            current["variables"][name] = int(value)
        elif in_gcode and (not line or line[0] in " \t"):
            current["gcode"].append(line.strip())
    for section in found.values():
        section["gcode"] = "\n".join(section["gcode"])
    return found


def environment():
    return jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                              variable_end_string="}")


class Printer:
    """The part of Klipper the module's macros use. restart() forgets what Klipper forgets."""

    def __init__(self, saved=None):
        self.sections = sections(new_file())
        self.saved = dict(saved or {})
        self.filament = True
        self.jam = False
        self.hot = True
        self.pushed = []
        self.restart()

    def restart(self):
        """A restart of Klipper or the printer switched off and on: only the saved variables stay."""
        found = re.search(r"\[delayed_gcode %s\]\ninitial_duration: (\d+)" % WATCH, new_file())
        self.armed, self.said, self.nozzle = int(found.group(1)) if found else 0, [], []

    def status(self):
        return {"save_variables": {"variables": dict(self.saved)}, SENSOR: {"filament_detected": self.filament},
                "extruder": {"can_extrude": self.hot, "target": 220}}

    def run(self, line):
        name = line.split()[0]
        params = dict(word.split("=", 1) for word in line.split()[1:] if "=" in word)
        if name in ("G90", "G91"):
            pass
        elif name == "G1":
            self.pushed.append(line)
        elif name == "M118":
            self.said.append(line[5:])
        elif name == "SAVE_VARIABLE":
            self.saved[params["VARIABLE"]] = int(params["VALUE"])
        elif name == "UPDATE_DELAYED_GCODE":
            assert ("delayed_gcode", params["ID"]) in self.sections, line
            self.armed = int(params["DURATION"])
        elif name == "CLEAR_NOZZLE":
            if self.jam:
                raise Broken(line)
            self.nozzle.append(params)
        else:
            self.call(name, params)

    def call(self, name, params=None, kind="gcode_macro"):
        text = environment().from_string(self.sections[(kind, name)]["gcode"]).render(
            printer=self.status(), params=params or {})
        for line in text.split("\n"):
            if line.strip() and not line.strip().startswith("#"):
                self.run(line.strip())

    # what happens on the printer
    def start(self, hotend=220):
        self.call("_TWEAKED_START_PURGE", {"HOTEND": str(hotend)})
        return self.nozzle[-1].get("PURGE")

    def seconds(self, total):
        for _ in range(total // 5):
            if not self.armed:
                return
            self.armed = 0
            self.call(WATCH, kind="delayed_gcode")

    def resume(self, e=150):
        """What goes into the chute when a paused print goes on, in mm."""
        before = len(self.pushed)
        self.call("_TWEAKED_RESUME_PURGE", {"E": str(e)})
        added = self.pushed[before:]
        return int(re.search(r"E(\d+)", added[0]).group(1)) if added else None

    def printed(self, hotend=220):
        purge = self.start(hotend)
        self.seconds(60)
        return purge


class Broken(Exception):
    pass


class ModuleTests(unittest.TestCase):
    def test_it_comes_with_every_install_and_is_off_until_switched_on(self):
        # The owner, 5.12.2026: no picking of modules. What it does is chosen with TWEAKED_SHORT_PURGE, off at first.
        self.assertTrue(module().get("default", True))

    def test_the_window_of_the_installer_has_a_group_and_a_short_name(self):
        self.assertEqual(module()["group"], "Printing and movement")
        self.assertTrue(0 < len(module()["short"]) <= 48, module()["short"])

    def test_every_new_command_is_ours(self):
        names = [name for kind, name in sections(new_file())]
        self.assertTrue(names)
        for name in names:
            self.assertTrue(name.startswith(("TWEAKED_", "_TWEAKED_")), name)
            self.assertFalse(re.search(r"\d", name), name)      # Klipper reads a name with a digit as a shorter command

    def test_no_message_has_a_semicolon(self):
        for line in new_file().split("\n"):
            if "M118" in line or "MSG=" in line:
                self.assertNotIn(";", line)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class PurgeLineTests(unittest.TestCase):
    def purge(self, params):
        edits = module()["files"][MACROS]["edits"]
        head = next(new for old, new in edits if old.startswith("[gcode_macro CLEAR_NOZZLE]"))
        push = next(new for old, new in edits if "G1 E80 F300" in old)
        text = head.split("gcode:\n", 1)[1] + push
        out = environment().from_string(text).render(params=params)
        return [line.strip() for line in out.split("\n") if line.strip().startswith(("G1", "G92"))]

    def test_without_the_parameter_the_nozzle_gets_what_qidi_gives_it(self):
        self.assertEqual(self.purge({}), ["G1 E5 F80", "G92 E0", "G1 E80 F300"])

    def test_the_parameter_shortens_only_the_long_push(self):
        self.assertEqual(self.purge({"PURGE": "30"}), ["G1 E5 F80", "G92 E0", "G1 E30 F300"])

    def test_a_value_out_of_range_means_the_full_purge(self):
        for value in ("0", "5", "19", "81", "500", "-30", "abc"):
            self.assertEqual(self.purge({"PURGE": value})[-1], "G1 E80 F300", value)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class DecisionTests(unittest.TestCase):
    """The owner, 3.12.2026: full only after a change of filament, with a Box and after a load from the screen.
    No time limit: some people print once a week."""

    def on(self, mm=40, **saved):
        return Printer(dict({"q2_short_purge": mm}, **saved))

    def second(self, p, hotend=220):
        """A first print, then the next start: what that start purges (None: the full 80 mm)."""
        self.assertIsNone(p.printed())
        return p.start(hotend)

    def test_installed_but_never_switched_on_changes_nothing(self):
        p = Printer()
        for _ in range(3):
            self.assertIsNone(p.printed())
        self.assertEqual((p.armed, p.said, p.saved), (0, [], {}))

    def test_the_second_print_with_the_same_filament_is_short(self):
        p = self.on()
        self.assertEqual(self.second(p), "40")
        self.assertEqual(p.nozzle[-1]["HOTEND"], "220")

    def test_a_series_of_prints_stays_short(self):
        p = self.on(30)
        self.assertEqual([p.printed() for _ in range(4)], [None, "30", "30", "30"])

    def test_there_is_no_time_limit(self):
        p = self.on()
        p.printed()
        p.seconds(3600)
        self.assertTrue(p.armed)
        self.assertEqual(p.start(), "40")
        self.assertNotIn("86400", new_file())

    def test_the_printer_switched_off_between_prints_stays_short(self):
        p = self.on()
        p.printed()
        p.restart()
        p.seconds(60)
        self.assertTrue(p.armed)                       # the watch is back after the restart
        self.assertEqual(p.start(), "40")

    def test_a_cancelled_print_is_no_change_of_filament(self):
        p = self.on()
        p.start()                                      # cancelled right after: nothing else runs
        self.assertEqual(p.start(), "40")

    def test_a_purge_that_did_not_get_through_means_the_full_purge(self):
        p = self.on()
        p.printed()
        p.jam = True
        with self.assertRaises(Broken):
            p.start()
        p.jam = False
        self.assertIsNone(p.start())

    def test_a_small_difference_in_temperature_is_the_same_material(self):
        self.assertEqual(self.second(self.on(), 225), "40")
        self.assertEqual(self.second(self.on(), 215), "40")

    def test_another_temperature_means_the_full_purge(self):
        for hotend in (214, 226, 250):
            self.assertIsNone(self.second(self.on(), hotend), hotend)

    def test_load_and_unload_mean_the_full_purge(self):
        p = self.on()
        p.printed()
        p.call("_TWEAKED_PURGE_FORGET")                # what M603 and M604 call
        p.restart()
        self.assertIsNone(p.start())

    def test_filament_taken_out_between_prints_is_noticed_even_when_it_is_back(self):
        p = self.on()
        p.printed()
        p.filament = False
        p.seconds(10)
        p.filament = True
        p.seconds(600)
        self.assertIsNone(p.start())

    def test_filament_taken_out_while_the_printer_was_off_and_still_missing_is_noticed(self):
        p = self.on()
        p.printed()
        p.filament = False
        p.restart()
        p.seconds(30)
        p.filament = True
        self.assertIsNone(p.start())

    def test_a_runout_during_the_print_means_the_full_purge_next_time(self):
        p = self.on()
        p.start()
        p.filament = False
        p.seconds(10)
        p.filament = True                              # another spool, the print goes on
        p.seconds(600)
        self.assertIsNone(p.start())

    def test_no_filament_at_the_start_means_the_full_purge(self):
        p = self.on()
        p.printed()
        p.filament = False                             # the start comes before the watch has looked again
        self.assertIsNone(p.start())

    def test_the_watch_stops_when_there_is_nothing_to_watch(self):
        p = self.on()
        p.printed()
        self.assertTrue(p.armed)
        p.filament = False
        p.seconds(10)
        self.assertEqual(p.armed, 0)

    def test_with_a_qidi_box_the_purge_is_always_full(self):
        p = self.on(box_count=1)
        for _ in range(3):
            self.assertIsNone(p.printed())
        self.assertEqual(p.armed, 0)
        self.assertNotIn("q2_purge_known", p.saved)

    def test_a_saved_value_out_of_range_is_off(self):
        for mm in (5, 19, 80, 200):
            self.assertIsNone(self.second(self.on(mm)), mm)

    def test_the_console_says_which_purge_it_is(self):
        p = self.on()
        p.printed()
        self.assertIn("full", p.said[-1].lower())
        p.start()
        self.assertIn("40 mm", p.said[-1])


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class ResumeTests(unittest.TestCase):
    """The owner, 10.12.2026: 150 mm after every pause is far too much. 40 mm with the same filament, 80 mm after
    a change, QIDI's amount with a Box and for whoever has not switched the short purge on."""

    def paused(self, mm=40, **saved):
        """A print that has started and is paused."""
        p = Printer(dict({"q2_short_purge": mm}, **saved))
        p.start()
        p.seconds(60)
        return p

    def test_the_same_filament_gets_the_short_amount(self):
        p = self.paused()
        self.assertEqual([p.resume(), p.resume()], [40, 40])
        self.assertEqual(p.pushed[-1], "G1 E40 F300")
        self.assertIn("40 mm", p.said[-1])

    def test_a_load_or_unload_in_the_pause_gets_the_full_amount_once(self):
        p = self.paused()
        p.call("_TWEAKED_PURGE_FORGET")                # what M603 and M604 call
        self.assertEqual([p.resume(), p.resume()], [80, 40])

    def test_a_runout_gets_the_full_amount(self):
        p = self.paused()
        p.filament = False
        p.seconds(10)
        p.filament = True
        self.assertEqual(p.resume(), 80)
        self.assertTrue(p.armed)                       # the new filament is watched again

    def test_the_next_start_after_a_change_in_a_pause_is_short(self):
        p = self.paused()
        p.call("_TWEAKED_PURGE_FORGET")
        p.resume()
        self.assertEqual(p.start(), "40")

    def test_switched_off_it_is_what_qidi_pushes(self):
        for saved in ({}, {"q2_short_purge": 0}, {"q2_short_purge": 200}):
            p = Printer(saved)
            self.assertEqual(p.resume(), 150, saved)
            self.assertEqual((p.said, p.saved), ([], saved))

    def test_with_a_qidi_box_it_is_what_qidi_pushes(self):
        p = self.paused(box_count=1)
        self.assertEqual(p.resume(), 150)

    def test_an_amount_somebody_asked_for_is_left_alone(self):
        for e in (20, 100, 300):
            self.assertEqual(self.paused().resume(e), e)

    def test_a_cold_nozzle_gets_nothing_and_remembers_nothing(self):
        p = self.paused()
        p.call("_TWEAKED_PURGE_FORGET")
        p.hot = False
        self.assertIsNone(p.resume())
        self.assertEqual(p.saved["q2_purge_known"], 0)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class CommandTests(unittest.TestCase):
    def test_switching_on_and_off(self):
        p = Printer()
        p.call("TWEAKED_SHORT_PURGE", {"MM": "40"})
        self.assertEqual(p.saved["q2_short_purge"], 40)
        p.printed()
        p.call("TWEAKED_SHORT_PURGE", {"MM": "0"})
        self.assertEqual((p.saved["q2_short_purge"], p.saved["q2_purge_known"]), (0, 0))
        self.assertIsNone(p.start())

    def test_the_stock_amount_switches_it_off(self):
        p = Printer({"q2_short_purge": 40})
        p.call("TWEAKED_SHORT_PURGE", {"MM": "80"})
        self.assertEqual(p.saved["q2_short_purge"], 0)

    def test_a_value_out_of_range_changes_nothing(self):
        for value in ("1", "19", "81", "-5"):
            p = Printer({"q2_short_purge": 40})
            p.call("TWEAKED_SHORT_PURGE", {"MM": value})
            self.assertEqual(p.saved["q2_short_purge"], 40, value)
            self.assertTrue(p.said)

    def test_the_suggested_amount_is_heavy_enough_to_drop(self):
        # the author's printer, 12.12.2026: 40 mm dropped late and was dragged by the head
        text = new_file()
        self.assertIn("Switch it on with TWEAKED_SHORT_PURGE MM=60", text)
        self.assertNotIn("MM=40", text)

    def test_without_a_value_it_only_says_how_it_is(self):
        for saved, word in (({}, "off"), ({"q2_short_purge": 30}, "30 mm")):
            p = Printer(saved)
            p.call("TWEAKED_SHORT_PURGE")
            self.assertEqual(p.saved, saved)
            self.assertIn(word, p.said[-1])


def built(without=()):
    mods = build.load_modules()
    chosen = [m for m in mods if (m.get("default", True) or m["id"] == MID) and not m.get("generate")
              and m["id"] not in without and MACROS in m.get("files", {})]
    stock = firmware.extract_many([MACROS])
    only = [dict(m, files={MACROS: m["files"][MACROS]}) for m in chosen]
    files, _ = build.build(only, stock_reader=stock.__getitem__, with_sources=False)
    return files[MACROS].decode("utf-8").replace("\r\n", "\n")


def macro(text, name):
    body = text.split("[gcode_macro %s]\n" % name, 1)[1]
    return re.split(r"\n\[", body, maxsplit=1)[0]


class BuiltFileTests(unittest.TestCase):
    """The hooks in the file as the printer gets it, with and without the module that edits the same macros."""

    def setUp(self):
        if not firmware.INDEX.is_file():
            self.skipTest("QIDI's files are not here")

    def test_every_hook_lands_in_its_macro(self):
        for without in ((), ("load-temp-memory",)):
            text = built(without)
            with self.subTest(without=without):
                start = macro(text, "PRINT_START")
                self.assertEqual(start.count("_TWEAKED_START_PURGE HOTEND={hotendtemp}"), 1)
                self.assertNotIn("\n    CLEAR_NOZZLE HOTEND", start)
                self.assertLess(start.index("_TWEAKED_START_PURGE"), start.index("CUT_FILAMENT_1"))
                for name in ("M603", "M604"):
                    self.assertEqual(macro(text, name).count("_TWEAKED_PURGE_FORGET"), 1, name)
                for name in ("PRINT_END", "CANCEL_PRINT"):
                    self.assertNotIn("_TWEAKED_PURGE", macro(text, name), name)
                self.assertIn("G1 E{purge} F300", macro(text, "CLEAR_NOZZLE"))

    def test_the_resume_goes_through_the_purge_of_this_module(self):
        prime = macro(built(), "_QIDI_RESUME_PRIME")
        self.assertIn("_TWEAKED_RESUME_PURGE E={e}", prime)
        self.assertNotIn("G1  E{e}", prime)

    def test_the_other_callers_of_the_purge_keep_the_full_amount(self):
        text = built()
        for name in ("M4029", "M4032"):
            self.assertIn("CLEAR_NOZZLE HOTEND=260\n", macro(text, name), name)
        self.assertNotIn("PURGE=", macro(text, "M4029") + macro(text, "M4032"))


if __name__ == "__main__":
    unittest.main()
