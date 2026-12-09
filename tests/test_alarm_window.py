#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""fluidd-alarm-window: a window in Fluidd with "Stop Printing" / "Continue Printing" for a print the AI has paused.

The Klipper side runs against a pretend Klipper (any system). The script that presses the button on the printer's screen
runs against a stand-in curl and is skipped on Windows: run it in WSL/Linux.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "fluidd-alarm-window"
FILES = MODULE / "files"
EXTRA = FILES / "q2_alarm_window.py"
PRESS = FILES / "q2_alarm_press.sh"
LISTEN = ROOT / "modules" / "phone-notifications" / "files" / "q2_notify_listen.sh"
FOREIGN = "foreign=1 status=1 time=1796115773"
NOODLE = "noodle=1 status=1 time=1796115999"
OFF = "foreign=0 status=0 time=1796115774"


class Reactor:
    def __init__(self):
        self.now, self.timers = 100.0, []

    def monotonic(self):
        return self.now

    def register_timer(self, callback, waketime):
        self.timers.append(callback)


class GCode:
    def __init__(self):
        self.commands, self.lines = {}, []

    def register_command(self, name, callback, desc=None):
        self.commands[name] = callback

    def respond_raw(self, line):
        self.lines.append(line)


class Variables:
    qdc_ai_error_code = ""


class Stats:
    state = "printing"

    def get_status(self, eventtime):
        return {"state": self.state}


class Printer:
    def __init__(self):
        self.reactor, self.gcode, self.saved, self.stats = Reactor(), GCode(), Variables(), Stats()
        self.handlers = {}

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=None):
        return {"gcode": self.gcode, "save_variables": self.saved, "print_stats": self.stats}.get(name, default)


class Config:
    def __init__(self, printer):
        self.printer = printer

    def get_printer(self):
        return self.printer


class Command:
    def __init__(self, **params):
        self.params, self.said = params, []

    def get(self, name, default=None):
        return self.params.get(name, default)

    def respond_info(self, text):
        self.said.append(text)


class WindowTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("q2_alarm_window", EXTRA)
        mod = importlib.util.module_from_spec(spec)
        sys.dont_write_bytecode = True
        spec.loader.exec_module(mod)
        self.printer = Printer()
        self.window = mod.load_config(Config(self.printer))
        self.started = []
        self.window.popen = lambda args, **kw: self.started.append(args)
        self.printer.handlers["klippy:ready"]()
        self.look()

    def look(self, seconds=0.25):
        self.printer.reactor.now += seconds
        self.printer.reactor.timers[0](self.printer.reactor.now)

    def alarm(self, text=FOREIGN, state="paused"):
        self.printer.saved.qdc_ai_error_code = text
        self.look()
        self.printer.stats.state = state
        self.look()

    def lines(self):
        return self.printer.gcode.lines

    def opened(self):
        return self.lines().count("// action:prompt_show")

    def closed(self):
        return self.lines().count("// action:prompt_end")

    def answer(self, action):
        cmd = Command(ACTION=action)
        self.printer.gcode.commands["TWEAKED_ALARM_ANSWER"](cmd)
        return cmd

    def test_a_paused_foreign_object_alarm_opens_the_window_once(self):
        self.alarm()
        self.look()
        self.look()
        self.assertEqual(self.opened(), 1)
        self.assertIn("// action:prompt_begin AI alarm: foreign object", self.lines())
        buttons = [l for l in self.lines() if "prompt_footer_button" in l]
        self.assertEqual(buttons, [
            "// action:prompt_footer_button Stop Printing|TWEAKED_ALARM_ANSWER ACTION=STOP|error",
            "// action:prompt_footer_button Continue Printing|TWEAKED_ALARM_ANSWER ACTION=CONTINUE|primary"])
        self.assertEqual(self.started, [], "nothing is pressed without a click")

    def test_spaghetti_has_its_own_title(self):
        self.alarm(NOODLE)
        self.assertIn("// action:prompt_begin AI alarm: spaghetti", self.lines())

    def test_the_stored_text_may_be_cleared_before_the_pause(self):
        self.printer.saved.qdc_ai_error_code = FOREIGN
        self.look()
        self.printer.saved.qdc_ai_error_code = OFF
        self.look(1.5)
        self.printer.stats.state = "paused"
        self.look()
        self.assertEqual(self.opened(), 1)

    def test_no_window_without_a_pause_or_for_an_old_alarm(self):
        self.printer.saved.qdc_ai_error_code = FOREIGN
        self.look()
        self.look(31)
        self.printer.stats.state = "paused"
        self.look()
        self.assertEqual(self.opened(), 0)

    def test_no_window_for_a_manual_pause(self):
        self.printer.stats.state = "paused"
        self.look()
        self.assertEqual(self.opened(), 0)

    def test_what_was_stored_before_the_start_does_not_count(self):
        spec = importlib.util.spec_from_file_location("q2_alarm_window", EXTRA)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        printer = Printer()
        printer.saved.qdc_ai_error_code = FOREIGN
        printer.stats.state = "paused"
        mod.load_config(Config(printer))
        printer.handlers["klippy:ready"]()
        printer.reactor.timers[0](101.0)
        self.assertEqual(printer.gcode.lines, [])

    def test_the_window_closes_when_the_print_is_answered_elsewhere(self):
        self.alarm()
        before = self.closed()
        self.printer.stats.state = "printing"
        self.look()
        self.look()
        self.assertEqual(self.closed(), before + 1)

    def test_a_click_closes_the_window_and_presses_that_button_once(self):
        for action, word in (("CONTINUE", "resume"), ("STOP", "cancel")):
            self.setUp()
            self.alarm()
            before = self.closed()
            self.answer(action)
            self.answer(action)
            self.assertEqual(self.closed(), before + 1)
            self.assertEqual(len(self.started), 1)
            self.assertEqual(self.started[0][0], "sh")
            self.assertEqual(Path(self.started[0][1]).name, "q2_alarm_press.sh")
            self.assertEqual(self.started[0][2], word)
            self.look()
            self.assertEqual(self.opened(), 1, "not shown again for the answered alarm")

    def test_a_click_without_a_waiting_alarm_does_nothing(self):
        self.printer.stats.state = "paused"
        cmd = self.answer("STOP")
        self.assertEqual(self.started, [])
        self.assertTrue(cmd.said)

    def test_a_click_just_after_the_print_went_on_does_nothing(self):
        self.alarm()
        self.printer.stats.state = "printing"
        self.answer("STOP")
        self.assertEqual(self.started, [])

    def test_an_unknown_action_leaves_the_window(self):
        self.alarm()
        before = self.closed()
        cmd = self.answer("EXPLODE")
        self.assertEqual((self.started, self.closed()), ([], before))
        self.assertTrue(cmd.said)

    def test_messages_are_safe_for_the_console(self):
        self.alarm()
        for line in self.lines():
            for bad in (";", "#", "toolhead", "print_stats", "save_variables", "virtual_sdcard"):
                self.assertNotIn(bad, line)


class ModuleTests(unittest.TestCase):
    def test_it_comes_with_every_install_and_needs_no_phone_notifications(self):
        meta = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        self.assertNotIn("default", meta)
        self.assertEqual(meta["restart"], ["klipper"])
        self.assertIn("[q2_alarm_window]", (FILES / "q2_alarm_window.cfg").read_text(encoding="utf-8"))
        self.assertNotIn("_TWEAKED_NOTIFY", EXTRA.read_text(encoding="utf-8") + PRESS.read_text(encoding="utf-8"))

    def test_the_buttons_are_pressed_at_the_same_places_as_from_the_phone(self):
        for text in ("resume) fx=0.6667", "*) fx=0.3333", '\\"y\\": 0.7353'):
            self.assertIn(text, LISTEN.read_text(encoding="utf-8"))
            self.assertIn(text, PRESS.read_text(encoding="utf-8"))


FAKE_CURL = r"""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
url = a[-1]
def note(**kw):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps(kw) + "\n")
def read(key, default):
    path = os.environ[key]
    return open(path).read().strip() if os.path.exists(path) else default
if ":8082/" in url:
    mode = os.environ.get("FAKE_TOUCH", "acts")
    action = url.split("action=")[1]
    body = a[a.index("-d") + 1] if "-d" in a else ""
    note(touch=action, body=body, header="X-Q2-Touch: 1" in a)
    if mode == "missing":
        sys.exit(7)
    if action == "tap":
        if mode == "dark_first" and read("FAKE_SCREEN", "1") == "0":
            open(os.environ["FAKE_SCREEN"], "w").write("1")
        elif mode != "ignores":
            stop = json.loads(body)["x"] < 0.5
            open(os.environ["FAKE_STATE"], "w").write("cancelled" if stop else "printing")
elif "gcode/script" in url:
    script = url.split("script=", 1)[1].replace("%20", " ").replace("%3D", "=")
    note(script=script)
    if script.startswith("TWEAKED_ALARM_TAP"):
        tap = os.environ.get("FAKE_TAP", "ignores")
        if tap == "missing":
            sys.exit(7)
        if tap == "acts":       # the screen program presses its own button: the print goes on, or ends
            open(os.environ["FAKE_STATE"], "w").write("cancelled" if script.endswith("cancel") else "printing")
elif "SMART_STATUS" in url:
    print(json.dumps({"result": {"status": {"gcode_macro SMART_STATUS": {"ui_screen_active": int(read("FAKE_SCREEN", "1"))}}}}))
elif "/printer/objects/query" in url:
    print(json.dumps({"result": {"status": {"print_stats": {"state": read("FAKE_STATE", "paused")}}}}))
elif "/printer/print/" in url:
    note(post=url.rsplit("/", 1)[1])
"""


@unittest.skipIf(sys.platform == "win32", "shell script for the printer; run in WSL/Linux")
class PressTests(unittest.TestCase):
    def press(self, word, state="paused", screen="1", touch="acts", tap="ignores"):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "curl.py").write_text(FAKE_CURL)
            (d / "state").write_text(state)
            (d / "screen").write_text(screen)
            env = dict(os.environ, Q2_ALARM_CURL="python3 %s" % (d / "curl.py"), Q2_ALARM_STEP="0",
                       Q2_ALARM_WAIT_TRIES="3", FAKE_LOG=str(d / "log"), FAKE_STATE=str(d / "state"),
                       FAKE_SCREEN=str(d / "screen"), FAKE_TOUCH=touch, FAKE_TAP=tap,
                       Q2_ALARM_TAP_TRIES="3")
            r = subprocess.run(["sh", str(PRESS), word], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            return [json.loads(l) for l in (d / "log").read_text().splitlines()] if (d / "log").exists() else []

    @staticmethod
    def of(calls, key):
        return [c[key] for c in calls if key in c]

    def test_the_screen_program_presses_its_own_button_first_and_nothing_touches_the_screen(self):
        for word in ("resume", "cancel"):
            calls = self.press(word, screen="0", tap="acts")
            self.assertEqual(self.of(calls, "script"), ["TWEAKED_ALARM_TAP ACTION=%s" % word])
            self.assertEqual(self.of(calls, "touch"), [])
            self.assertEqual(self.of(calls, "post"), [])

    def test_no_answer_from_the_screen_program_goes_on_with_the_touch(self):
        for tap in ("ignores", "missing"):
            calls = self.press("cancel", tap=tap)
            self.assertEqual(self.of(calls, "script")[0], "TWEAKED_ALARM_TAP ACTION=cancel")
            self.assertEqual(self.of(calls, "touch"), ["arm", "tap", "disarm"])

    def test_awake_screen_one_tap_on_the_asked_button(self):
        for word, x in (("resume", 0.6667), ("cancel", 0.3333)):
            calls = self.press(word)
            self.assertEqual(self.of(calls, "touch"), ["arm", "tap", "disarm"])
            self.assertEqual(json.loads([c for c in calls if c.get("touch") == "tap"][0]["body"]), {"x": x, "y": 0.7353})
            self.assertEqual(self.of(calls, "post"), [])

    def test_dark_screen_wakes_then_the_button_and_the_light_is_told(self):
        calls = self.press("resume", screen="0", touch="dark_first")
        self.assertEqual(self.of(calls, "touch"), ["arm", "tap", "tap", "disarm"])
        self.assertEqual(self.of(calls, "script"), ["TWEAKED_ALARM_TAP ACTION=resume", "TWEAKED_PHONE_TAP ON=1"])

    def test_without_the_touch_service_the_print_is_answered_directly(self):
        calls = self.press("cancel", touch="missing")
        self.assertEqual(self.of(calls, "post"), ["cancel"])

    def test_a_screen_that_ignores_the_tap_ends_with_the_direct_answer(self):
        calls = self.press("resume", touch="ignores")
        self.assertEqual(self.of(calls, "post"), ["resume"])

    def test_nothing_when_not_paused_or_for_another_word(self):
        self.assertEqual(self.press("resume", state="printing"), [])
        self.assertEqual(self.press("reboot"), [])


if __name__ == "__main__":
    unittest.main()
