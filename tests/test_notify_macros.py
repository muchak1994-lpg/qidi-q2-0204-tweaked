#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Phone notifications: the Klipper side (q2_notify.cfg), rendered the way Klipper renders a macro.

The tick (delayed_gcode) is rendered with jinja2 using Klipper's delimiters ({% %} blocks, { } variables) against a
fake `printer` object; the G-code it prints is read back: SET_GCODE_VARIABLE lines update the macro state (like Klipper
does) and RUN_SHELL_COMMAND lines are decoded the way Klipper and gcode_shell_command decode them (two rounds of shlex).
Skipped when jinja2 is not installed (the printer has it; on Windows: pip install jinja2).
"""
import ast
import copy
import re
import shlex
import unittest
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
CFG = ROOT / "modules" / "phone-notifications" / "files" / "q2_notify.cfg"
TAB = "\t"


def sections(text):
    """{'gcode_macro _X': {'variable_a': '1', 'gcode': '...'}}: Klipper config sections, continuation lines joined."""
    out, cur, key = {}, None, None
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("#") and not line.startswith(" "):
            continue
        m = re.match(r"^\[(.+)\]\s*$", line)
        if m:
            cur, key = out.setdefault(m.group(1), {}), None
            continue
        if cur is None:
            continue
        if line[:1] in (" ", "\t") and key:
            cur[key] += "\n" + line
            continue
        m = re.match(r"^([A-Za-z0-9_]+)\s*[:=]\s*(.*)$", line)
        if m:
            key = m.group(1)
            cur[key] = m.group(2)
    return out


def dedent(body):
    lines = [l for l in body.split("\n")]
    pad = min((len(l) - len(l.lstrip()) for l in lines[1:] if l.strip()), default=0)
    return "\n".join([lines[0]] + [l[pad:] for l in lines[1:]])


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class NotifyMacroTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = sections(CFG.read_text(encoding="utf-8"))
        cls.env = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                                     variable_end_string="}", extensions=["jinja2.ext.do"], undefined=jinja2.Undefined)
        cls.tick = cls.env.from_string(dedent(cls.cfg["delayed_gcode _TWEAKED_NOTIFY_TICK"]["gcode"]))
        cls.defaults = {k[len("variable_"):]: ast.literal_eval(v)
                        for k, v in cls.cfg["gcode_macro _TWEAKED_NOTIFY"].items() if k.startswith("variable_")}

    def setUp(self):
        self.state = copy.deepcopy(self.defaults)
        self.printer = {
            "print_stats": {"state": "standby", "filename": "hdd500.gcode", "print_duration": 0,
                            "info": {"current_layer": 0, "total_layer": 100}},
            "display_status": {"progress": 0.0},
            "save_variables": {"variables": {"qdc_ai_error_code": ""}},
            "filament_switch_sensor filament_switch_sensor": {"filament_detected": True},
            "q2_print_start": {"job": 0, "name": ""},
        }
        self.sent = []   # decoded tsv field lists, one per RUN_SHELL_COMMAND
        self.all_gcode = []

    def run_tick(self):
        self.printer["gcode_macro _TWEAKED_NOTIFY"] = self.state
        text = self.tick.render(printer=self.printer)
        for line in [l.strip() for l in text.split("\n") if l.strip()]:
            self.all_gcode.append(line)
            if line.startswith("SET_GCODE_VARIABLE MACRO=_TWEAKED_NOTIFY"):
                p = dict(a.split("=", 1) for a in shlex.split(line)[1:])
                self.state[p["VARIABLE"]] = ast.literal_eval(p["VALUE"])
            elif line.startswith("RUN_SHELL_COMMAND"):
                p = dict(a.split("=", 1) for a in shlex.split(line)[1:])        # Klipper's own parsing of the line
                self.assertEqual(p["CMD"], "q2_notify")
                args = shlex.split(p["PARAMS"])                                    # gcode_shell_command's parsing
                self.assertEqual(args[0], "--tsv")
                self.assertEqual(len(args), 2, line)
                self.sent.append(args[1].split(TAB))
        return text

    def ai_alarm(self, kind):
        # what the printer showed on 01.12.2026: the AI has already cleared its record, q2_ai_alarm still remembers it
        self.printer["save_variables"]["variables"]["qdc_ai_error_code"] = "%s=0 status=0 time=1796115774" % kind
        self.printer["q2_ai_alarm"] = {"recent": kind}

    def pause(self, **kw):
        self.printer["print_stats"].update(state="paused", info={"current_layer": 12, "total_layer": 100}, **kw)

    def test_pause_reason_each_of_five(self):
        cases = [
            ("AI spaghetti", lambda: self.ai_alarm("noodle")),
            ("AI foreign object", lambda: self.ai_alarm("foreign")),
            ("filament runout", lambda: self.printer["filament_switch_sensor filament_switch_sensor"].update(
                filament_detected=False)),
            ("M0/M25 in G-code", lambda: self.state.update(reason="M0")),
            ("motor driver too hot", lambda: self.state.update(reason="driver")),
            ("manual", lambda: None),
        ]
        for expected, arrange in cases:
            with self.subTest(expected):
                self.setUp()
                arrange()
                self.pause()
                self.run_tick()
                self.assertEqual(len(self.sent), 1)
                self.assertEqual(self.sent[0][0], "Print paused: " + expected)

    def test_pause_message_has_picture_and_buttons_and_high_priority(self):
        self.printer["q2_print_start"]["job"] = 1796000123      # the number of the print: its start second
        self.pause()
        self.run_tick()
        f = self.sent[0]
        self.assertEqual(f[1], "hdd500.gcode\\nLayer 12/100")        # \n as two characters: the sender converts it
        self.assertEqual(f[2], "5")
        self.assertEqual(f[5], "http://127.0.0.1/webcam/?action=snapshot")
        self.assertEqual(f[6:9], ["Resume=resume 1796000123", "Cancel=cancel 1796000123", "Get a photo=photo"])

    def test_the_foreign_object_pause_has_the_buttons_of_the_screen_window(self):
        # 30.11.2026: the names in ntfy must be the names of the buttons in the printer's window (the listener still gets resume/cancel).
        # 01.12.2026: and in the same order, Stop on the left.
        self.printer["q2_print_start"]["job"] = 1796000123
        self.ai_alarm("foreign")
        self.pause()
        self.run_tick()
        f = self.sent[0]
        self.assertEqual(f[0], "Print paused: AI foreign object")
        self.assertEqual(f[6:9], ["Stop Printing=cancel 1796000123", "Continue Printing=resume 1796000123", "Get a photo=photo"])

    def test_the_spaghetti_pause_has_the_same_buttons(self):
        self.printer["q2_print_start"]["job"] = 1796000123
        self.ai_alarm("noodle")
        self.pause()
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print paused: AI spaghetti")
        self.assertEqual(self.sent[0][6:9], ["Stop Printing=cancel 1796000123", "Continue Printing=resume 1796000123", "Get a photo=photo"])

    def test_light_is_switched_on_and_given_time_before_the_picture(self):
        self.pause()
        self.run_tick()
        g = self.all_gcode
        i_light = g.index("TWEAKED_PHOTO_LIGHT ON=1")
        i_wait = next(i for i, l in enumerate(g) if l.startswith("G4 P"))
        i_send = next(i for i, l in enumerate(g) if l.startswith("RUN_SHELL_COMMAND"))
        self.assertLess(i_light, i_wait)
        self.assertLess(i_wait, i_send)

    def test_a_lamp_the_pause_has_only_just_lit_gets_the_cameras_time_too(self):
        self.printer["output_pin caselight"] = {"value": 1.0}
        self.printer["q2_pause_light"] = {"fresh": True}
        self.pause()
        self.run_tick()
        self.assertTrue(any(l.startswith("G4 P") for l in self.all_gcode))

    def test_a_lamp_that_has_been_on_for_a_while_is_photographed_at_once(self):
        self.printer["output_pin caselight"] = {"value": 1.0}
        self.printer["q2_pause_light"] = {"fresh": False}
        self.pause()
        self.run_tick()
        self.assertFalse(any(l.startswith("G4 P") for l in self.all_gcode))

    def test_light_goes_back_off_after_the_picture_when_it_was_off(self):
        self.printer["output_pin caselight"] = {"value": 0.0}
        self.pause()
        self.run_tick()
        self.assertIn("TWEAKED_PHOTO_LIGHT ON=1", self.all_gcode)
        self.assertIn("UPDATE_DELAYED_GCODE ID=_TWEAKED_NOTIFY_LIGHT_OFF DURATION=15", self.all_gcode)
        off = self.env.from_string(dedent(self.cfg["delayed_gcode _TWEAKED_NOTIFY_LIGHT_OFF"]["gcode"]))
        for state in ("paused", "printing"):         # what to leave alone is decided by q2_photo_light.py
            self.printer["print_stats"]["state"] = state
            self.assertIn("TWEAKED_PHOTO_LIGHT ON=0", off.render(printer=self.printer))

    def test_the_lamp_of_a_picture_is_never_switched_with_set_pin(self):
        # SET_PIN is the user's switch: "off" during a print or a pause turns the dark mode on (spaghetti detection off)
        for name, section in self.cfg.items():
            self.assertNotRegex(section.get("gcode", ""), r"(?m)^\s*SET_PIN PIN=caselight", name)

    def test_light_that_was_already_on_is_left_alone(self):
        self.printer["output_pin caselight"] = {"value": 1.0}
        self.pause()
        self.run_tick()
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("TWEAKED_PHOTO_LIGHT ON=1", self.all_gcode)
        self.assertFalse([l for l in self.all_gcode if "LIGHT_OFF" in l])

    def test_in_manual_mode_the_end_picture_waits_for_the_print_to_give_the_lamp_back(self):
        # the print hands the lamp back at its end (q2_print_light): the lamp is read when the picture asks for it
        self.printer["gcode_macro SMART_STATUS"] = {"led_mode": 0}
        self.printer["output_pin caselight"] = {"value": 1.0}                # not handed back yet
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.all_gcode.clear()
        self.printer["print_stats"].update(state="complete", print_duration=3600)
        self.run_tick()
        g = self.all_gcode
        self.assertLess(g.index("M400"), g.index("TWEAKED_PHOTO_LIGHT ON=1"))
        self.assertTrue(any(l.startswith("G4 P") for l in g))
        self.assertIn("UPDATE_DELAYED_GCODE ID=_TWEAKED_NOTIFY_LIGHT_OFF DURATION=15", g)

    def test_light_is_not_touched_by_other_messages(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printer["print_stats"].update(state="cancelled", print_duration=3600)
        self.run_tick()
        self.assertEqual([f[0] for f in self.sent], ["Print cancelled"])
        self.assertNotIn("TWEAKED_PHOTO_LIGHT ON=1", self.all_gcode)

    def test_pause_sent_once_and_again_after_resume(self):
        self.state.update(started=1, next=50)       # a print in progress
        self.pause()
        for _ in range(3):
            self.run_tick()
        self.assertEqual(len(self.sent), 1)
        self.printer["print_stats"]["state"] = "printing"
        self.run_tick()
        self.assertEqual(self.state["paused_sent"], 0)
        self.pause()
        self.run_tick()
        self.assertEqual([f[0] for f in self.sent], ["Print paused: manual"] * 2)

    def test_pause_does_not_touch_heaters(self):
        for state in ("printing", "paused", "complete", "standby"):
            self.printer["print_stats"]["state"] = state
            self.run_tick()
        text = "\n".join(self.all_gcode)
        for forbidden in ("M104", "M109", "M140", "M190", "M141", "M191", "SET_HEATER_TEMPERATURE", "TEMPERATURE_WAIT"):
            self.assertNotIn(forbidden, text)

    def test_a_manual_pause_after_the_ai_rewrote_its_record_is_manual(self):
        # The AI writes "status=0" records of its own during a print; that alone must never make a pause an AI alarm,
        # because the listener would then press the printer's screen.
        self.printer["print_stats"]["state"] = "printing"
        self.run_tick()
        self.printer["save_variables"]["variables"]["qdc_ai_error_code"] = "foreign=0 status=0 time=1796115774"
        self.printer["q2_ai_alarm"] = {"recent": ""}
        self.pause()
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print paused: manual")
        self.assertEqual(self.state["ai_pause"], 0)

    def test_a_cleared_spaghetti_record_does_not_rename_a_foreign_object_alarm(self):
        # 01.12.2026, 10:15: the record read "noodle=0 status=0" when the notification looked, and it said "AI spaghetti".
        self.ai_alarm("foreign")
        self.printer["save_variables"]["variables"]["qdc_ai_error_code"] = "noodle=0 status=0 time=1796116517"
        self.pause()
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print paused: AI foreign object")

    def test_an_ai_pause_is_marked_for_the_listener(self):
        self.ai_alarm("foreign")
        self.pause()
        self.run_tick()
        self.assertEqual(self.state["ai_pause"], 1)

    def test_the_config_loads_the_alarm_memory(self):
        self.assertIn("q2_ai_alarm", self.cfg)

    def test_stale_ai_code_from_an_earlier_print_is_not_reported(self):
        self.printer["save_variables"]["variables"]["qdc_ai_error_code"] = "noodle=1 status=1 time=1"
        self.run_tick()                       # standby: the old code is taken as seen
        self.pause()
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print paused: manual")

    def test_reason_is_used_once(self):
        self.state["reason"] = "M25"
        self.pause()
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print paused: M0/M25 in G-code")
        self.assertEqual(self.state["reason"], "")

    def test_nasty_file_name_stays_one_argument(self):
        self.pause(filename='Wieża 12mm "v2" | a\\b #1; x*y\'s.gcode.3mf')
        self.run_tick()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.sent[0][1].startswith("Wieża 12mm v2 | ab 1 xys"), self.sent[0][1])
        for line in self.all_gcode:
            if line.startswith("RUN_SHELL_COMMAND"):
                self.assertFalse(re.search(r"[#;*]", line), line)   # Klipper would cut the line there

    # ---- 25/50/75 %, end ----
    # "Print started" is sent by q2_print_start.py the moment the printer takes the file (the tick may wait minutes behind
    # PRINT_START); the tick only follows the print that object reports.
    def accept(self, name="hdd500.gcode"):
        """The printer takes a new print file: what q2_print_start.py then reports."""
        self.printer["q2_print_start"] = {"job": self.printer["q2_print_start"]["job"] + 1, "name": name}

    def printing(self, layer, progress, duration):
        self.printer["print_stats"].update(state="printing", print_duration=duration,
                                           info={"current_layer": layer, "total_layer": 100})
        self.printer["display_status"]["progress"] = progress

    def begin(self, layer, progress, duration):
        self.accept()
        self.printing(layer, progress, duration)

    def test_the_tick_never_sends_a_start_message(self):
        self.begin(0, 0.0, 0)                # heating
        self.run_tick()
        self.printing(1, 0.0, 60)
        self.run_tick()
        self.printing(0, 0.03, 130)
        self.run_tick()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.state["started"], 1)

    def test_a_new_print_is_followed_from_the_first_tick_on(self):
        self.begin(0, 0.0, 0)
        self.run_tick()
        self.assertEqual((self.state["started"], self.state["job"], self.state["last_name"]), (1, 1, "hdd500.gcode"))
        self.assertEqual(self.all_gcode.count("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=1"), 1)
        self.run_tick()
        self.assertEqual(self.all_gcode.count("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=1"), 1)

    def test_cancelled_during_the_plate_check_says_so(self):
        for end in ("cancelled", "standby"):
            with self.subTest(end):
                self.setUp()
                self.begin(0, 0.0, 0)
                self.printer["print_stats"]["info"] = {"current_layer": None, "total_layer": None}
                self.run_tick()
                if end == "standby":
                    self.printer["print_stats"].update(**self.END_WIPED)
                else:
                    self.printer["print_stats"]["state"] = end
                self.run_tick()
                self.run_tick()
                self.assertEqual(len(self.sent), 1)
                if end == "standby":
                    self.assertEqual(self.sent[0][:2], ["@@END@@", "hdd500.gcode||hdd500.gcode\\nstopped before the first layer"])
                else:
                    self.assertEqual(self.sent[0][:2], ["Print cancelled", "hdd500.gcode\\nstopped before the first layer"])

    def test_cancelled_before_the_tick_ever_saw_the_print(self):
        # PRINT_START held the G-code queue the whole time: the first tick after the cancel sees only the ended print
        for end in ("cancelled", "standby"):
            with self.subTest(end):
                self.setUp()
                self.accept("test tube.gcode")
                self.printer["print_stats"].update(**self.END_WIPED)
                self.printer["print_stats"]["state"] = end
                self.run_tick()
                self.run_tick()
                self.assertEqual(len(self.sent), 1)
                self.assertEqual(self.sent[0][0], "@@END@@" if end == "standby" else "Print cancelled")
                self.assertTrue(self.sent[0][1].endswith("test tube.gcode\\nstopped before the first layer"), self.sent[0][1])
                self.assertEqual((self.state["started"], self.state["job"]), (0, 1))
                flags = [l for l in self.all_gcode if "q2_notify_printing" in l]
                self.assertEqual(flags, ["SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=1",
                                         "SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=0"])

    def test_the_end_is_still_reported_while_the_next_file_is_being_unpacked(self):
        # cancelled and sent again from the slicer at once: the printer unpacks the new .3mf when the tick looks
        self.begin(0, 0.0, 0)
        self.run_tick()
        self.printer["print_stats"].update(**self.END_WIPED)
        self.printer["print_stats"]["state"] = "extracting"
        self.run_tick()
        self.assertEqual([f[:2] for f in self.sent], [["@@END@@", "hdd500.gcode||hdd500.gcode\\nstopped before the first layer"]])
        self.run_tick()
        self.assertEqual(len(self.sent), 1)

    def test_nothing_of_an_earlier_print_leaks_into_the_next_one(self):
        self.state.update(started=1, job=0, next=75, tl_on=1, paused_sent=1, ai_pause=1, last_name="old.gcode",
                          last_at="at layer 90/100", last_el=5000, last_fu=900)
        self.accept("new.gcode")
        self.printer["print_stats"].update(**self.END_WIPED)
        self.run_tick()
        self.assertEqual(self.sent, [["@@END@@", "new.gcode||new.gcode\\nstopped before the first layer", "3",
                                      "", "", "http://127.0.0.1/webcam/?action=snapshot", "", "", ""]])
        self.assertEqual((self.state["paused_sent"], self.state["ai_pause"]), (0, 0))

    def test_a_new_print_paused_at_once_is_announced_although_an_old_pause_was_never_closed(self):
        self.state.update(started=1, paused_sent=1)
        self.accept()
        self.ai_alarm("foreign")
        self.pause()
        self.run_tick()
        self.assertEqual([f[0] for f in self.sent], ["Print paused: AI foreign object"])
        self.assertEqual((self.state["paused_sent"], self.state["ai_pause"], self.state["started"]), (1, 1, 1))

    def test_milestones_are_set_up_at_the_first_layer(self):
        self.begin(0, 1.0, 0)                  # a leftover progress value during heating must not skip the milestones
        self.run_tick()
        self.printing(1, 0.0, 60)
        self.run_tick()
        self.assertEqual(self.state["next"], 25)
        self.printing(30, 0.26, 900)
        self.run_tick()
        self.assertEqual([f[0] for f in self.sent], ["Print 25%"])

    def test_milestones_without_layer_info_after_two_minutes(self):
        self.begin(0, 0.0, 60)                 # a file from a slicer that sends no layer numbers
        self.run_tick()
        self.assertEqual(self.state["next"], 0)
        self.printing(0, 0.03, 130)
        self.run_tick()
        self.assertEqual(self.state["next"], 25)

    def test_milestones_25_50_75_once_each(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        for progress, expected in ((0.10, None), (0.25, "Print 25%"), (0.26, None), (0.50, "Print 50%"),
                                   (0.75, "Print 75%"), (0.80, None), (0.99, None)):
            before = len(self.sent)
            self.printing(30, progress, 600)
            self.run_tick()
            self.run_tick()
            got = [f[0] for f in self.sent[before:]]
            self.assertEqual(got, [expected] if expected else [], (progress, got))

    def test_milestones_already_passed_are_not_resent(self):
        self.begin(60, 0.60, 2400)             # going on after a power cut: 60 % already done
        self.run_tick()
        self.run_tick()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.state["next"], 75)

    def test_eta_matches_printer_screen(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printing(50, 0.57, 2434)           # screen: -30m on a 1h1m print
        self.state["next"] = 50
        self.run_tick()
        title, message = self.sent[-1][0], self.sent[-1][1]
        self.assertEqual(title, "Print 50%")
        self.assertEqual(message, "hdd500.gcode\\nelapsed 40 min, 30 min left, done at @@+1836@@")

    def test_eta_up_to_50_percent_asks_for_the_slicer_estimate(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printing(20, 0.25, 900)            # screen up to 50 %: slicer estimate minus print time; fallback = extrapolation
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print 25%")
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nelapsed 15 min, @@ETA:900:2700@@")

    def test_time_format_over_an_hour(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printing(70, 0.75, 11000)          # 3 h 03 min elapsed, a third of that left = 1 h 01 min (above 50 %: extrapolated)
        self.run_tick()
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nelapsed 3h 03m, 1h 01m left, done at @@+3666@@")

    def test_finished_message_asks_for_the_filament_weight(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printer["print_stats"].update(state="complete", print_duration=3600, filament_used=12345.6)
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print finished")
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nprinted in 1h 00m, filament @@FIL:12345@@")

    def test_finished_message_without_filament_info_is_unchanged(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printer["print_stats"].update(state="complete", print_duration=3600)
        self.run_tick()
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nprinted in 1h 00m")

    def test_milestones_have_the_photo_button(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printing(20, 0.25, 900)
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print 25%")
        self.assertEqual(self.sent[-1][6:9], ["Get a photo=photo", "Stop print=stop 1", ""])

    def test_milestones_stop_button_names_the_print_it_was_sent_for(self):
        self.printer["q2_print_start"]["job"] = 4        # the fifth print since Klipper started
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.printing(20, 0.25, 900)
        self.run_tick()
        self.assertEqual(self.sent[-1][6:9], ["Get a photo=photo", "Stop print=stop 5", ""])

    def test_milestones_have_no_stop_button_without_the_print_start_object(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        del self.printer["q2_print_start"]
        self.printing(20, 0.25, 900)
        self.run_tick()
        self.assertEqual(self.sent[-1][6:9], ["Get a photo=photo", "", ""])

    def test_complete_and_cancelled(self):
        for end, title in (("complete", "Print finished"), ("cancelled", "Print cancelled")):
            with self.subTest(end):
                self.setUp()
                self.begin(1, 0.0, 60)
                self.run_tick()
                self.printer["print_stats"].update(state=end, print_duration=3600)
                self.run_tick()
                self.run_tick()
                self.assertEqual([f[0] for f in self.sent], [title])
                self.assertEqual(self.sent[-1][6:9], [""] * 3)       # no buttons (the timelapse button comes in Task 5)
                self.assertEqual(self.state["started"], 0)

    def test_a_finished_print_comes_with_a_picture_a_cancelled_one_without(self):
        for end, attached in (("complete", True), ("standby", True), ("cancelled", False)):
            with self.subTest(end):
                self.setUp()
                self.printer["output_pin caselight"] = {"value": 0.0}
                self.begin(1, 0.0, 60)
                self.run_tick()
                del self.all_gcode[:]
                self.printer["print_stats"].update(state=end, print_duration=3600)
                self.run_tick()
                self.assertEqual("snapshot" in self.sent[-1][5], attached)
                lit = [l for l in self.all_gcode if l.startswith(("TWEAKED_PHOTO_LIGHT ON=1", "G4"))]
                self.assertEqual(lit, ["TWEAKED_PHOTO_LIGHT ON=1", "G4 P5000"] if attached else [])

    def test_nothing_is_sent_for_a_print_that_never_started(self):
        for end in ("complete", "cancelled", "standby", "error"):
            self.printer["print_stats"]["state"] = end
            self.run_tick()
        self.assertEqual(self.sent, [])

    def test_timelapse_flag_is_remembered_at_the_first_layer(self):
        self.printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.assertEqual(self.state["tl_on"], 1)

    def test_interrupted_print_is_reported_once_after_start(self):
        self.printer["save_variables"]["variables"]["q2_notify_printing"] = 1
        self.run_tick()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "Print interrupted")
        self.assertIn("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=0", self.all_gcode)
        self.run_tick()                         # the flag is cleared in the real printer; the tick must not repeat anyway
        self.assertEqual(len(self.sent), 1)

    def test_no_interrupted_message_after_a_clean_start(self):
        self.printer["save_variables"]["variables"]["q2_notify_printing"] = 0
        self.run_tick()
        self.assertEqual(self.sent, [])

    def test_a_print_taken_before_the_first_tick_after_a_restart_keeps_its_flag(self):
        self.printer["save_variables"]["variables"]["q2_notify_printing"] = 1
        self.begin(0, 0.0, 0)
        self.run_tick()
        flags = [l for l in self.all_gcode if "q2_notify_printing" in l]
        self.assertEqual(flags[-1], "SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=1")
        self.assertEqual(self.sent, [])

    def test_print_flag_is_saved_at_start_and_cleared_at_the_end(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.assertIn("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=1", self.all_gcode)
        self.printer["print_stats"].update(state="complete", print_duration=3600)
        self.run_tick()
        self.assertIn("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=0", self.all_gcode)

    def test_finish_message_has_timelapse_button_only_when_timelapse_was_on(self):
        for tl_on, expected in ((1, "Get a timelapse=video hdd500.gcode"), (0, "")):
            with self.subTest(tl_on=tl_on):
                self.setUp()
                self.state.update(started=1, next=50, tl_on=tl_on)
                self.printer["print_stats"].update(state="complete", print_duration=3600)
                self.run_tick()
                self.assertEqual(self.sent[-1][0], "Print finished")
                self.assertEqual(self.sent[-1][6], expected)

    def test_cancelled_never_has_a_timelapse_button(self):
        self.state.update(started=1, next=50, tl_on=1)
        self.printer["print_stats"].update(state="cancelled", print_duration=600)
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print cancelled")
        self.assertEqual(self.sent[-1][6], "")

    # ---- no icons, honest layer text (owner, 22.11.2026) ----
    def test_no_message_carries_tags_so_the_phone_shows_no_icons(self):
        self.state.update(started=1, next=25, tl_on=1)
        self.pause()
        self.run_tick()                                                      # pause
        self.printing(30, 0.26, 1200)
        self.run_tick()                                                      # 25 %
        self.printer["print_stats"].update(state="complete", print_duration=3000)
        self.state.update(started=1, tl_on=1)
        self.run_tick()                                                      # finished
        self.state.update(started=1)
        self.printer["print_stats"].update(state="cancelled", print_duration=600)
        self.run_tick()                                                      # cancelled
        self.assertGreaterEqual(len(self.sent), 4)
        for f in self.sent:
            self.assertEqual(f[3], "", f)

    def test_interrupted_message_has_no_tags(self):
        self.state.update(boot_checked=0)
        self.printer["save_variables"]["variables"]["q2_notify_printing"] = 1
        self.printer["print_stats"].update(state="standby")
        self.run_tick()
        self.assertEqual(self.sent[0][0], "Print interrupted")
        self.assertEqual(self.sent[0][3], "")

    def test_pause_before_the_first_layer_does_not_say_layer_0_of_0(self):
        self.printer["print_stats"].update(state="paused", info={"current_layer": 0, "total_layer": 0})
        self.run_tick()
        self.assertEqual(self.sent[0][1], "hdd500.gcode\\nBefore the first layer")
        self.assertNotIn("0/0", self.sent[0][1])

    def test_pause_with_layer_info_names_layer_and_progress(self):
        self.pause()
        self.printer["display_status"]["progress"] = 0.12
        self.run_tick()
        self.assertEqual(self.sent[0][1], "hdd500.gcode\\nLayer 12/100, 12%")

    def test_pause_with_layer_but_no_total_says_just_the_layer(self):
        self.printer["print_stats"].update(state="paused", info={"current_layer": 7, "total_layer": 0})
        self.run_tick()
        self.assertEqual(self.sent[0][1], "hdd500.gcode\\nLayer 7")

    def test_cancel_before_the_first_layer_says_so(self):
        self.state.update(started=1, next=25)
        self.printer["print_stats"].update(state="cancelled", print_duration=300, info={"current_layer": 0, "total_layer": 0})
        self.run_tick()
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nstopped before the first layer after 5 min")

    # ---- the end of a print on the QIDI printer (22.11.2026): print_stats jumps to "standby" and is wiped (no file name, no
    # layers, no time, no filament), and a finished print looks like a cancelled one. The truth is in Moonraker's history; the
    # macro sends both texts, from what it remembered while the print ran, and the sender picks one ----
    END_WIPED = dict(state="standby", filename="", print_duration=0.0, filament_used=0.0,
                     info={"current_layer": None, "total_layer": None})

    def test_standby_after_a_print_is_decided_by_the_sender_from_the_history(self):
        self.begin(98, 0.98, 3600)
        self.printer["print_stats"].update(filament_used=12345.6)
        self.run_tick()                                                      # remembers the numbers
        self.printer["print_stats"].update(**self.END_WIPED)
        self.run_tick()
        self.assertEqual(self.sent[-1], ["@@END@@",
                                         "hdd500.gcode\\nprinted in 1h 00m, filament @@FIL:12345@@||hdd500.gcode\\nstopped at layer 98/100 after 1h 00m",
                                         "3", "", "", "http://127.0.0.1/webcam/?action=snapshot", "", "", ""])
        self.assertEqual((self.state["started"], self.state["next"]), (0, 0))
        self.assertIn("SAVE_VARIABLE VARIABLE=q2_notify_printing VALUE=0", self.all_gcode)

    def test_standby_end_keeps_the_timelapse_button_with_the_remembered_file_name(self):
        self.printer["gcode_macro TIMELAPSE_TAKE_FRAME"] = {"enable": True}
        self.begin(5, 0.05, 300)
        self.run_tick()
        self.printer["print_stats"].update(**self.END_WIPED)
        self.run_tick()
        self.assertEqual(self.sent[-1][6], "Get a timelapse=video hdd500.gcode")

    def test_a_pause_that_ends_in_standby_remembers_the_paused_numbers(self):
        self.begin(1, 0.0, 60)
        self.run_tick()
        self.pause(print_duration=1500)                                      # layer 12/100
        self.run_tick()
        self.printer["print_stats"].update(**self.END_WIPED)
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "@@END@@")
        self.assertIn("||hdd500.gcode\\nstopped at layer 12/100 after 25 min", self.sent[-1][1])

    def test_a_wiped_complete_state_also_uses_the_remembered_numbers(self):
        self.begin(99, 0.99, 7200)
        self.run_tick()
        self.printer["print_stats"].update(state="complete", filename="", print_duration=0.0, info={"current_layer": 0, "total_layer": 0})
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print finished")
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nprinted in 2h 00m")

    def test_a_wiped_cancelled_state_also_uses_the_remembered_numbers(self):
        self.begin(40, 0.4, 1800)
        self.run_tick()
        self.printer["print_stats"].update(state="cancelled", filename="", print_duration=0.0, info={"current_layer": 0, "total_layer": 0})
        self.run_tick()
        self.assertEqual(self.sent[-1][0], "Print cancelled")
        self.assertEqual(self.sent[-1][1], "hdd500.gcode\\nstopped at layer 40/100 after 30 min")

    def test_folder_in_the_file_name_is_dropped(self):
        self.pause(filename="models/hdd500.gcode")
        self.run_tick()
        self.assertTrue(self.sent[0][1].startswith("hdd500.gcode\\nLayer"), self.sent[0][1])

    def test_config_survives_klippers_comment_stripping(self):
        # Klipper (configfile.py) cuts every config line at the first # or ; anywhere in it, even inside quotes
        for n, line in enumerate(CFG.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            self.assertEqual(re.sub("[#;].*$", "", line), line, "line %d would be cut by Klipper: %s" % (n, line))

    def test_tick_reschedules_itself(self):
        text = self.run_tick()
        self.assertIn("UPDATE_DELAYED_GCODE ID=_TWEAKED_NOTIFY_TICK DURATION=15", text)

    def test_sender_is_a_shell_command_and_tick_starts_after_boot(self):
        self.assertEqual(self.cfg["gcode_shell_command q2_notify"]["command"], "setsid -f sh /home/qidi/q2-notify/q2_notify_send.sh")
        self.assertEqual(self.cfg["delayed_gcode _TWEAKED_NOTIFY_TICK"]["initial_duration"], "15")


if __name__ == "__main__":
    unittest.main()
