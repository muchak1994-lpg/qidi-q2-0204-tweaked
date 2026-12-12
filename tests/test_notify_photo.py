#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The picture asked for from the phone, whenever it is asked for: a dark chamber is lit, the camera gets its time, the
picture is taken, the light goes out again. And the lamp is switched by TWEAKED_PHOTO_LIGHT (q2_photo_light.py), not by
SET_PIN: SET_PIN counts as the user's own switch and, during a print, "off" keeps the light off for the whole print (spaghetti detection
off until the print ends). The extra runs against a pretend Klipper; the listener script against a pretend curl (sh:
skipped on Windows).
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "modules" / "phone-notifications"
FILE = MODULE / "files" / "q2_photo_light.py"
LISTEN = MODULE / "files" / "q2_notify_listen.sh"
SEND = MODULE / "files" / "q2_notify_send.sh"


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Pin:
    def __init__(self):
        self.value = 0.0

    def get_status(self, eventtime):
        return {"value": self.value}

    def _set_pin(self, print_time, value):
        self.value = float(value)


class Reactor:
    NEVER = 9e15

    def __init__(self):
        self.now, self.timers = 100.0, []

    def monotonic(self):
        return self.now

    def register_timer(self, callback, waketime=NEVER):
        timer = Obj(callback=callback, waketime=waketime)
        self.timers.append(timer)
        return timer

    def update_timer(self, timer, waketime):
        timer.waketime = waketime

    def run(self, seconds):
        self.now += seconds
        for t in self.timers:
            if t.waketime <= self.now:
                t.waketime = t.callback(self.now)


class GCode:
    def __init__(self):
        self.commands, self.scripts = {}, []

    def register_command(self, name, callback, desc=None):
        self.commands[name] = callback

    def run_script_from_command(self, script):
        self.scripts.append(script)


class Printer:
    def __init__(self):
        self.reactor, self.gcode, self.pin = Reactor(), GCode(), Pin()
        self.print_state, self.screen = "standby", 0
        self.smart = Obj(is_enabled=1, q2_lamp_off=False)
        self.objects = {
            "gcode": self.gcode, "output_pin caselight": self.pin, "smart_output_pin caselight": self.smart,
            "toolhead": Obj(register_lookahead_callback=lambda f: f(1.0)),
            "print_stats": Obj(get_status=lambda t: {"state": self.print_state}),
            "gcode_macro SMART_STATUS": Obj(get_status=lambda t: {"ui_screen_active": self.screen}),
        }
        self.handlers = {}

    def get_reactor(self):
        return self.reactor

    def register_event_handler(self, name, callback):
        self.handlers[name] = callback

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)


class Lamp:
    def __init__(self):
        spec = importlib.util.spec_from_file_location("q2_photo_light", FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.p = Printer()
        module.load_config(Obj(get_printer=lambda: self.p))

    def command(self, on):
        self.p.gcode.commands["TWEAKED_PHOTO_LIGHT"](Obj(get_int=lambda name, *a, **kw: on))

    def on(self):
        self.command(1)

    def off(self):
        self.command(0)

    @property
    def lit(self):
        return self.p.pin.value > 0


class PhotoLightTest(unittest.TestCase):
    def test_a_dark_chamber_is_lit_and_put_out_again_whatever_the_printer_does(self):
        for state in ("standby", "printing", "paused", "complete"):
            for off, switch in ((False, 1), (True, 1), (False, 0)):
                with self.subTest(state=state, off=off, switch=switch):
                    lamp = Lamp()
                    lamp.p.print_state, lamp.p.smart.q2_lamp_off, lamp.p.smart.is_enabled = state, off, switch
                    lamp.on()
                    self.assertTrue(lamp.lit)
                    lamp.off()
                    self.assertFalse(lamp.lit)
                    self.assertEqual(lamp.p.gcode.scripts, [])            # never through SET_PIN
                    self.assertEqual((lamp.p.smart.q2_lamp_off, lamp.p.smart.is_enabled), (off, switch))

    def test_a_lamp_that_is_already_on_is_never_put_out(self):
        lamp = Lamp()
        lamp.p.pin.value = 1.0
        lamp.on()
        lamp.off()
        lamp.p.reactor.run(600)
        self.assertTrue(lamp.lit)

    def test_off_without_on_does_nothing(self):
        lamp = Lamp()
        lamp.p.pin.value = 1.0
        lamp.off()
        self.assertTrue(lamp.lit)

    def test_a_second_request_does_not_forget_that_the_chamber_was_dark(self):
        lamp = Lamp()
        lamp.on()
        lamp.on()
        lamp.off()
        self.assertFalse(lamp.lit)

    def test_a_screen_that_woke_meanwhile_keeps_its_light(self):
        lamp = Lamp()
        lamp.on()
        lamp.p.screen = 1
        lamp.off()
        self.assertTrue(lamp.lit)

    def test_in_light_mode_manual_the_lamp_is_always_given_back(self):
        # Nothing would put it out later: in "Manual" a sleeping screen leaves the lamp alone (owner, 12.12.2026).
        for screen, before, after in ((1, "complete", "complete"), (0, "paused", "printing")):
            with self.subTest(screen=screen, after=after):
                lamp = Lamp()
                lamp.p.smart.q2_manual = True
                lamp.p.print_state = before
                lamp.on()
                lamp.p.screen, lamp.p.print_state = screen, after
                lamp.off()
                self.assertFalse(lamp.lit)

    def test_a_screen_that_woke_with_the_light_switch_off_still_goes_dark(self):
        lamp = Lamp()
        lamp.p.smart.is_enabled = 0
        lamp.on()
        lamp.p.screen = 1
        lamp.off()
        self.assertFalse(lamp.lit)

    def test_a_screen_that_was_awake_all_along_does_not_keep_it(self):
        lamp = Lamp()
        lamp.p.screen = 1                      # awake, but the light was dark: somebody switched it off
        lamp.on()
        lamp.off()
        self.assertFalse(lamp.lit)

    def test_a_print_that_started_or_resumed_meanwhile_keeps_the_light(self):
        for before in ("standby", "paused"):
            with self.subTest(before):
                lamp = Lamp()
                lamp.p.print_state = before
                lamp.on()
                lamp.p.print_state = "printing"
                lamp.off()
                self.assertTrue(lamp.lit)

    def test_resumed_meanwhile_with_the_light_or_the_light_logic_switched_off_goes_dark(self):
        for off, switch in ((True, 1), (False, 0)):
            with self.subTest(off=off, switch=switch):
                lamp = Lamp()
                lamp.p.print_state, lamp.p.smart.q2_lamp_off, lamp.p.smart.is_enabled = "paused", off, switch
                lamp.on()
                lamp.p.print_state = "printing"
                lamp.off()
                self.assertFalse(lamp.lit)

    def test_a_screen_that_woke_meanwhile_does_not_keep_a_switched_off_light_on(self):
        lamp = Lamp()
        lamp.p.print_state, lamp.p.smart.q2_lamp_off = "complete", True
        lamp.on()
        lamp.p.screen = 1                       # the end of the print wakes the screen
        lamp.off()
        self.assertFalse(lamp.lit)

    def test_a_switch_off_that_never_comes_is_done_after_a_minute(self):
        lamp = Lamp()
        lamp.on()
        lamp.p.reactor.run(59)
        self.assertTrue(lamp.lit)
        lamp.p.reactor.run(2)
        self.assertFalse(lamp.lit)

    def test_a_printer_without_that_lamp_or_light_logic_is_no_error(self):
        lamp = Lamp()
        del lamp.p.objects["output_pin caselight"]
        lamp.on()
        lamp.off()
        lamp = Lamp()
        del lamp.p.objects["smart_output_pin caselight"], lamp.p.objects["gcode_macro SMART_STATUS"]
        lamp.on()
        lamp.off()
        self.assertFalse(lamp.lit)

    def test_the_timer_never_lets_an_exception_out(self):
        lamp = Lamp()
        lamp.on()
        lamp.p.objects["toolhead"] = object()
        with self.assertLogs(level="ERROR"):
            lamp.p.reactor.run(61)                # an exception in a timer would shut Klipper down

    def test_the_module_ships_the_file_and_asks_klipper_to_load_it(self):
        module = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(module["files"]["/home/qidi/klipper/klippy/extras/q2_photo_light.py"],
                         {"source": "files/q2_photo_light.py"})
        self.assertRegex((MODULE / "files" / "q2_notify.cfg").read_text(encoding="utf-8"), r"(?m)^\[q2_photo_light\]$")

    def test_every_picture_waits_as_long_as_the_ai_does_for_its_camera(self):
        ai = (ROOT / "modules" / "ai-fixes" / "module.json").read_text(encoding="utf-8")
        seconds = int(re.search(r"waiting (\d+) s for the camera to settle", ai).group(1))
        self.assertIn('LIGHT_WAIT="${Q2_NOTIFY_LIGHT_WAIT:-%d}"' % seconds, LISTEN.read_text(encoding="utf-8"))
        cfg = (MODULE / "files" / "q2_notify.cfg").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^ +G4 P(\d+)$", cfg), [str(seconds * 1000)] * 2)       # the pause and the end picture


FAKE_CURL = r"""#!/usr/bin/env python3
import json, os, sys, time
a = sys.argv[1:]
url = a[-1]
d = os.environ["FAKE_DIR"]
def note(**kw):
    with open(os.path.join(d, "log"), "a") as f:
        f.write(json.dumps(kw) + "\n")
def read(name, default):
    path = os.path.join(d, name)
    return open(path).read() if os.path.exists(path) else default
def write(name, text):
    open(os.path.join(d, name), "w").write(text)
if url.endswith("/raw"):
    sys.stdout.write(read("stream", ""))
elif "output_pin%20caselight" in url:
    left = int(read("late", "0"))
    if left:
        write("late", str(left - 1))
        if left == 1:
            write("lamp", "1.0")
    print(json.dumps({"result": {"status": {"output_pin caselight": {"value": float(read("lamp", "0.0"))}}}}))
elif "/printer/gcode/script" in url:
    script = url.split("script=")[1]
    note(gcode=script, at=time.time())
    how = os.environ["FAKE_LAMP"]
    if script.endswith("ON%3D1"):
        write("before", read("lamp", "0.0"))
        if how == "at once":
            write("lamp", "1.0")
        elif how == "late":
            write("late", "3")
    else:
        write("lamp", read("before", "0.0"))
elif "print_stats" in url:
    print(json.dumps({"result": {"status": {"print_stats": {"filename": os.environ["FAKE_FILE"], "state": os.environ["FAKE_STATE"]}}}},
                     ensure_ascii=False))                                   # Moonraker sends names as they are
elif "snapshot" in url:
    note(snapshot=float(read("lamp", "0.0")), at=time.time())
    if os.environ["FAKE_CAMERA"] == "1":
        open(a[a.index("-o") + 1], "wb").write(b"JPEG")
"""

FAKE_SEND = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
pic = args[args.index("--attach") + 1] if "--attach" in args else ""
with open(os.path.join(os.environ["FAKE_DIR"], "log"), "a") as f:
    f.write(json.dumps({"send": args, "picture": open(pic).read() if pic else None}) + "\\n")
"""

ASKED = (("photo", "hdd500.gcode", "photo"), ("photo drying", "Filament drying", "photo drying"))


@unittest.skipIf(sys.platform == "win32", "shell script for the printer; run in WSL/Linux")
class ShotTest(unittest.TestCase):
    def ask(self, lines=("photo",), light="0.0", state="standby", camera="1", lamp="at once", name="hdd500.gcode",
            wait="0", stale_lock=False):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "curl.py").write_text(FAKE_CURL)
            (d / "send.py").write_text(FAKE_SEND)
            (d / "conf").write_text("ENABLED=1\nNTFY_SERVER=https://ntfy.example\nEVENTS_TOPIC=ev\nCMD_TOPIC=cmd\n")
            (d / "stream").write_text("".join(l + "\n" for l in lines))
            (d / "lamp").write_text(light)
            if stale_lock:
                (d / "q2_notify_photo.lock").mkdir()
            env = dict(os.environ, Q2_NOTIFY_CONF=str(d / "conf"), Q2_NOTIFY_CURL="python3 %s" % (d / "curl.py"),
                       Q2_NOTIFY_SEND="python3 %s" % (d / "send.py"), Q2_NOTIFY_LOOPS="1", Q2_NOTIFY_RETRY="0",
                       Q2_NOTIFY_LIGHT_WAIT=wait, Q2_NOTIFY_STEP="0", Q2_NOTIFY_LIGHT_TRIES="5", Q2_NOTIFY_TMP=tmp,
                       FAKE_DIR=tmp, FAKE_LAMP=lamp, FAKE_FILE=name, FAKE_STATE=state, FAKE_CAMERA=camera)
            r = subprocess.run(["sh", str(LISTEN)], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            log, calls, quiet = d / "log", [], time.time() + 15
            while time.time() < quiet:                              # the picture is taken in the background
                calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
                if any("send" in c for c in calls) and not list(d.glob("q2_notify_photo.*")):
                    break
                time.sleep(0.05)
            time.sleep(0.3)
            calls = [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
            self.assertEqual(list(d.glob("q2_notify_photo.*")), [])          # the picture and the lock are gone
            return calls

    @staticmethod
    def steps(calls):
        out = []
        for c in calls:
            if "gcode" in c:
                out.append(c["gcode"].replace("%20", " ").replace("%3D", "="))
            elif "snapshot" in c:
                out.append("picture, lamp %s" % ("on" if c["snapshot"] else "off"))
            else:
                out.append("send")
        return out

    @staticmethod
    def sent(calls):
        (one,) = [c for c in calls if "send" in c]
        return one

    def test_a_dark_chamber_is_lit_for_the_picture_whenever_it_is_asked_for(self):
        for line, _, _ in ASKED:
            for state in ("standby", "printing", "paused"):
                with self.subTest(line=line, state=state):
                    self.assertEqual(self.steps(self.ask((line,), state=state)),
                                     ["TWEAKED_PHOTO_LIGHT ON=1", "picture, lamp on", "TWEAKED_PHOTO_LIGHT ON=0", "send"])

    def test_a_chamber_that_is_lit_is_left_alone(self):
        self.assertEqual(self.steps(self.ask(light="1.0")), ["picture, lamp on", "send"])

    def test_the_camera_gets_its_time_after_the_light(self):
        calls = self.ask(wait="1")
        on, shot = [c["at"] for c in calls if "gcode" in c or "snapshot" in c][:2]
        self.assertGreaterEqual(shot - on, 1.0)

    def test_a_light_that_waits_its_turn_is_waited_for(self):
        self.assertIn("picture, lamp on", self.steps(self.ask(lamp="late")))

    def test_a_light_that_does_not_come_on_is_said_and_still_switched_back(self):
        calls = self.ask(lamp="never")
        self.assertEqual(self.steps(calls),
                         ["TWEAKED_PHOTO_LIGHT ON=1", "picture, lamp off", "TWEAKED_PHOTO_LIGHT ON=0", "send"])
        self.assertIn("the light did not come on", self.sent(calls)["send"][1])

    def test_the_message_names_the_print_or_the_drying_and_offers_another(self):
        for line, text, body in ASKED:
            with self.subTest(line):
                one = self.sent(self.ask((line,)))
                self.assertEqual(one["send"][:2], ["Camera", text])
                self.assertEqual(one["picture"], "JPEG")
                self.assertEqual(one["send"][one["send"].index("--action") + 1], "Get another photo=" + body)

    def test_a_special_file_name_is_one_argument_and_no_file_is_said(self):
        self.assertEqual(self.sent(self.ask(name="Wieża 12mm (v2).gcode"))["send"][1], "Wieża 12mm (v2).gcode")
        self.assertEqual(self.sent(self.ask(name=""))["send"][1], "No print file loaded")

    def test_no_picture_from_the_camera_is_said(self):
        one = self.sent(self.ask(camera="0"))
        self.assertIn("no picture from the camera", one["send"][1])
        self.assertIsNone(one["picture"])

    def test_a_second_tap_while_a_picture_is_being_taken_is_ignored(self):
        calls = self.ask(("photo", "photo"), wait="1")
        self.assertEqual(len([c for c in calls if "send" in c]), 1)

    def test_a_lock_left_by_a_killed_listener_blocks_nothing(self):
        self.assertIn("send", self.steps(self.ask(stale_lock=True)))

    def test_the_button_keeps_its_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "curl.py").write_text("import json,os,sys\nopen(os.environ['FAKE_LOG'],'a').write(json.dumps(sys.argv[1:])+chr(10))\n")
            (d / "conf").write_text("ENABLED=1\nNTFY_SERVER=https://ntfy.example\nEVENTS_TOPIC=ev\nCMD_TOPIC=cmd\n")
            env = dict(os.environ, Q2_NOTIFY_CONF=str(d / "conf"), Q2_NOTIFY_CURL="python3 %s" % (d / "curl.py"),
                       FAKE_LOG=str(d / "log"))
            subprocess.run(["sh", str(SEND), "Filament drying started", "8h 00m", "--action",
                            "Get a photo=photo drying"], env=env, check=True, timeout=30)
            args = json.loads((d / "log").read_text().splitlines()[-1])
            (button,) = json.loads(args[args.index("-d") + 1])["actions"]
            self.assertEqual((button["body"], button["clear"]), ("photo drying", False))


if __name__ == "__main__":
    unittest.main()
