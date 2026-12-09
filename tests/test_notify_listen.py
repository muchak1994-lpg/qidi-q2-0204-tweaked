#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Phone notifications: the command listener (sh + curl), run against a stand-in curl and a stand-in video script.

Skipped on Windows (the script is for the printer's sh); run it in WSL/Linux:  python3 tests/test_notify_listen.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LISTEN = ROOT / "modules" / "phone-notifications" / "files" / "q2_notify_listen.sh"

# Stand-in curl: the channel stream prints the lines of FAKE_STREAM on the first connection only (later ones are
# empty, so the listener's reconnect can be counted); Moonraker answers with the state in FAKE_STATE; a resume or
# cancel POST is logged and, for resume, changes the state to "printing" like the real printer would.
FAKE_CURL = r"""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
url = a[-1]
log = os.environ["FAKE_LOG"]
def note(**kw):
    with open(log, "a") as f:
        f.write(json.dumps(kw) + "\n")
if url.endswith("/raw"):
    n = int(open(log + ".conn").read()) if os.path.exists(log + ".conn") else 0
    open(log + ".conn", "w").write(str(n + 1))
    note(stream=url)
    if n == 0:
        sys.stdout.write(open(os.environ["FAKE_STREAM"]).read())
elif ":8082/" in url:
    # the touch service of the module printer-screen (a missing service = curl cannot connect)
    mode = os.environ.get("FAKE_TOUCH", "acts")
    action = url.split("action=")[1]
    body = a[a.index("-d") + 1] if "-d" in a else ""
    note(touch=action, body=body, header="X-Q2-Touch: 1" in a)
    if mode == "missing":
        sys.exit(7)
    if action == "tap":
        screen = open(os.environ["FAKE_SCREEN"]).read().strip() if os.path.exists(os.environ["FAKE_SCREEN"]) else "1"
        if mode == "dark_first" and screen == "0":
            open(os.environ["FAKE_SCREEN"], "w").write("1")        # the first touch only wakes the screen
        elif mode != "ignores":
            stop = json.loads(body)["x"] < 0.5
            open(os.environ["FAKE_STATE"], "w").write("cancelled" if stop else "printing")
elif "gcode/script" in url:
    script = url.split("script=", 1)[1].replace("%20", " ").replace("%3D", "=")
    note(script=script)
    if script.startswith("TWEAKED_ALARM_TAP") and os.environ.get("FAKE_TAP", "acts") == "acts":
        # the screen program presses its button: the print goes on, or ends
        open(os.environ["FAKE_STATE"], "w").write("cancelled" if script.endswith("cancel") else "printing")
    if script.startswith("TWEAKED_ALARM_TAP") and os.environ.get("FAKE_TAP") == "missing":
        sys.exit(7)
elif "heater_bed" in url:
    heat = float(os.environ.get("FAKE_HEAT", "0"))
    print(json.dumps({"result": {"status": {"extruder": {"target": 0.0}, "heater_bed": {"target": heat}}}}))
elif "TWEAKED_NOTIFY" in url:
    print(json.dumps({"result": {"status": {"gcode_macro _TWEAKED_NOTIFY": {"ai_pause": int(os.environ.get("FAKE_AI_PAUSE", "0"))}}}}))
elif "save_variables" in url:
    print(json.dumps({"result": {"status": {"save_variables": {"variables": {"qdc_ai_error_code": os.environ.get("FAKE_ALARM", "")}}}}}))
elif "SMART_STATUS" in url:
    screen = open(os.environ["FAKE_SCREEN"]).read().strip() if os.path.exists(os.environ["FAKE_SCREEN"]) else "1"
    print(json.dumps({"result": {"status": {"gcode_macro SMART_STATUS": {"ui_screen_active": int(screen)}}}}))
elif "snapshot" in url:
    open(a[a.index("-o") + 1], "wb").write(b"JPEG")
elif "/printer/objects/query" in url:
    print(json.dumps({"result": {"status": {"print_stats": {"filename": os.environ.get("FAKE_FILE", "hdd500.gcode"), "state": open(os.environ["FAKE_STATE"]).read().strip()}}}}))
elif "/printer/print/" in url:
    note(post=url.rsplit("/", 1)[1])
    if url.endswith("/resume"):
        open(os.environ["FAKE_STATE"], "w").write("printing")
"""

FAKE_SEND = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"send": sys.argv[1:]}) + "\\n")
"""

FAKE_VIDEO = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({"video": sys.argv[1:]}) + "\\n")
"""


@unittest.skipIf(sys.platform == "win32", "shell script for the printer; run in WSL/Linux")
class ListenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.log = self.dir / "log.jsonl"
        (self.dir / "curl.py").write_text(FAKE_CURL)
        (self.dir / "video.py").write_text(FAKE_VIDEO)
        (self.dir / "send.py").write_text(FAKE_SEND)
        self.conf = self.dir / "q2_notify.conf"
        self.conf.write_text("ENABLED=1\nNTFY_SERVER=https://ntfy.example\nEVENTS_TOPIC=ev\nCMD_TOPIC=cmd\n")

    def tearDown(self):
        self.tmp.cleanup()

    extra_env = {}
    screen = "1"

    def listen(self, lines, state="paused", loops=1):
        (self.dir / "stream").write_text("".join(l + "\n" for l in lines))
        (self.dir / "state").write_text(state)
        (self.dir / "screen").write_text(self.screen)
        env = dict(os.environ, Q2_NOTIFY_CONF=str(self.conf), Q2_NOTIFY_CURL="python3 %s" % (self.dir / "curl.py"),
                   Q2_NOTIFY_VIDEO="python3 %s" % (self.dir / "video.py"), Q2_NOTIFY_RETRY="0",
                   Q2_NOTIFY_SEND="python3 %s" % (self.dir / "send.py"),
                   Q2_NOTIFY_LOOPS=str(loops), FAKE_LOG=str(self.log), FAKE_STREAM=str(self.dir / "stream"),
                   FAKE_STATE=str(self.dir / "state"), FAKE_SCREEN=str(self.dir / "screen"),
                   Q2_NOTIFY_STEP="0", Q2_NOTIFY_WAIT_TRIES="3", Q2_NOTIFY_TAP_TRIES="0", Q2_NOTIFY_LIGHT_WAIT="0", Q2_NOTIFY_TMP=str(self.dir))
        env.update(self.extra_env)
        r = subprocess.run(["sh", str(LISTEN)], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        import time
        time.sleep(0.3)                                  # the video script is started in the background
        end = time.time() + 5
        while (self.dir / "q2_notify_photo.lock").exists() and time.time() < end:
            time.sleep(0.05)                             # and so is the picture
        time.sleep(0.1)
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    @staticmethod
    def posts(calls):
        return [c["post"] for c in calls if "post" in c]

    @staticmethod
    def videos(calls):
        return [c["video"] for c in calls if "video" in c]

    def test_resume_only_when_paused(self):
        self.assertEqual(self.posts(self.listen(["resume"], state="paused")), ["resume"])
        self.log.unlink()
        self.assertEqual(self.posts(self.listen(["resume"], state="printing")), [])

    def test_cancel_only_when_paused(self):
        self.assertEqual(self.posts(self.listen(["cancel"], state="paused")), ["cancel"])
        self.log.unlink()
        self.assertEqual(self.posts(self.listen(["cancel"], state="printing")), [])

    def test_resume_twice_second_is_noop(self):
        self.assertEqual(self.posts(self.listen(["resume", "resume"], state="paused")), ["resume"])

    @staticmethod
    def scripts(calls):
        return [c["script"] for c in calls if "script" in c]

    def test_install_button_of_the_update_message_asks_for_the_update(self):
        calls = self.listen(["update install"], state="standby")
        self.assertEqual(self.scripts(calls), ["TWEAKED_UPDATE CONFIRM=YES"])
        self.assertEqual([c for c in calls if "send" in c], [])  # the updater reports how it ended, not the listener

    def test_install_button_does_nothing_while_a_heater_is_on(self):
        self.extra_env = {"FAKE_HEAT": "60"}
        calls = self.listen(["update install"], state="standby")
        self.assertEqual(self.scripts(calls), [])
        self.assertIn("busy", " ".join(" ".join(c["send"]) for c in calls if "send" in c))

    def test_install_button_does_nothing_during_a_print(self):
        for state in ("printing", "paused"):
            calls = self.listen(["update install"], state=state)
            self.assertEqual(self.scripts(calls), [], state)
            self.assertIn("busy", " ".join(" ".join(c["send"]) for c in calls if "send" in c))
            self.log.unlink()
            (self.dir / "log.jsonl.conn").unlink()

    def test_not_now_button_closes_the_window_and_nothing_else(self):
        calls = self.listen(["update later"], state="standby")
        self.assertEqual(self.scripts(calls), ["TWEAKED_UPDATE_LATER"])
        self.assertEqual(self.posts(calls), [])

    def test_other_update_lines_are_ignored(self):
        calls = self.listen(["update", "update now", "update install now", "update install;x"], state="standby")
        self.assertEqual(self.scripts(calls), [])

    def test_unknown_and_malformed_lines_ignored(self):
        calls = self.listen(["", "reboot", "RESUME", "resume now", "resume;reboot", '{"title":"x"}', "cancel all",
                             "  ", "videos", "video"], state="paused")
        self.assertEqual(self.posts(calls), [])
        self.assertEqual(self.videos(calls), [])

    def test_video_rejects_path_tricks(self):
        bad = ["video ../../etc/passwd", "video /x", "video a.mp4;reboot", "video $(id)", "video `id`",
               "video a|b", "video a&b", "video -rf", "video .hidden", 'video a"b', "video a'b", "video a\\b"]
        self.assertEqual(self.videos(self.listen(bad, state="printing")), [])

    def test_video_passes_a_plain_name_as_one_argument(self):
        calls = self.listen(["video hdd500.gcode", "video Wieża 12mm (v2).gcode.3mf"], state="complete")
        # two background processes: on a busy machine they may be late, and either one may write first
        import time
        end = time.time() + 5
        while len(self.videos(calls)) < 2 and time.time() < end:
            time.sleep(0.05)
            calls = [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []
        self.assertEqual(sorted(self.videos(calls)), sorted([["hdd500.gcode"], ["Wieża 12mm (v2).gcode.3mf"]]))

    @staticmethod
    def sends(calls):
        return [c["send"] for c in calls if "send" in c]

    def test_photo_sends_the_camera_picture_in_any_state(self):
        for state in ("printing", "paused", "standby"):
            with self.subTest(state):
                for f in (self.log, Path(str(self.log) + ".conn")):
                    if f.exists():
                        f.unlink()
                (call,) = self.sends(self.listen(["photo"], state=state))
                self.assertEqual(call[0], "Camera")
                self.assertIn("hdd500.gcode", call[1])
                self.assertRegex(call[call.index("--attach") + 1], r"q2_notify_photo\.\w+\.jpg$")
                self.assertEqual(self.posts([]), [])

    def test_photo_message_has_no_icon_and_offers_another_photo(self):
        (call,) = self.sends(self.listen(["photo"], state="printing"))
        self.assertNotIn("--tags", call)
        self.assertEqual(call[call.index("--action") + 1], "Get another photo=photo")

    def test_photo_without_a_print_file_says_so(self):
        self.extra_env = {"FAKE_FILE": ""}
        (call,) = self.sends(self.listen(["photo"], state="standby"))
        self.assertIn("no print", call[1].lower())

    def test_photo_with_a_special_file_name_is_one_argument(self):
        self.extra_env = {"FAKE_FILE": "a b;$(id) 'c'.gcode"}
        (call,) = self.sends(self.listen(["photo"], state="printing"))
        self.assertIn("a b;$(id) 'c'.gcode", call[1])

    def test_photo_with_extra_words_is_ignored(self):
        self.assertEqual(self.sends(self.listen(["photo now", "photos", "PHOTO"], state="printing")), [])

    def test_reconnects_after_stream_ends(self):
        calls = self.listen([], loops=3)
        self.assertEqual(len([c for c in calls if "stream" in c]), 3)
        self.assertEqual([c["stream"] for c in calls if "stream" in c][0], "https://ntfy.example/cmd/raw")

    def test_disabled_does_nothing(self):
        self.conf.write_text("ENABLED=0\nNTFY_SERVER=https://ntfy.example\nEVENTS_TOPIC=ev\nCMD_TOPIC=cmd\n")
        self.assertEqual(self.listen(["resume"]), [])


    @staticmethod
    def touches(calls):
        return [(c["touch"], c.get("body")) for c in calls if "touch" in c]

    STOP = '{"x": 0.3333, "y": 0.7353}'
    CONTINUE = '{"x": 0.6667, "y": 0.7353}'


class AlarmWindowTests(ListenTests):
    """While the window of an AI alarm is on the screen, Stop/Continue press ITS button (30.11.2026)."""

    def alarm(self, kind="foreign", **env):
        self.extra_env = dict(FAKE_ALARM="%s=1 status=1 time=1796048191" % kind, FAKE_AI_PAUSE="1", **env)

    def test_stop_presses_stop_printing_and_does_not_call_moonraker(self):
        self.alarm()
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual(self.touches(calls), [("arm", "{}"), ("tap", self.STOP), ("disarm", "{}")])
        self.assertEqual(self.posts(calls), [])

    def test_continue_presses_continue_printing(self):
        self.alarm("noodle")
        calls = self.listen(["resume"], state="paused")
        self.assertEqual(self.touches(calls), [("arm", "{}"), ("tap", self.CONTINUE), ("disarm", "{}")])
        self.assertEqual(self.posts(calls), [])

    def test_every_touch_carries_the_safety_header(self):
        self.alarm()
        calls = self.listen(["cancel"], state="paused")
        self.assertTrue(all(c["header"] for c in calls if "touch" in c))

    def test_a_dark_screen_is_woken_and_the_button_pressed_again(self):
        self.alarm(FAKE_TOUCH="dark_first")
        self.screen = "0"
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual([a for a, _ in self.touches(calls)], ["arm", "tap", "tap", "disarm"])
        self.assertEqual(self.posts(calls), [])

    def test_an_awake_screen_is_touched_once(self):
        self.alarm()
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual([a for a, _ in self.touches(calls)].count("tap"), 1)

    def test_without_the_touch_service_the_plain_call_is_made(self):
        self.alarm(FAKE_TOUCH="missing")
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual(self.posts(calls), ["cancel"])

    def test_when_the_touch_does_nothing_the_plain_call_is_made_and_the_touch_is_switched_off(self):
        self.alarm(FAKE_TOUCH="ignores")
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual(self.posts(calls), ["cancel"])
        self.assertEqual(self.touches(calls)[-1][0], "disarm")

    @staticmethod
    def order(calls):
        return [c.get("script") or c.get("touch") for c in calls if "script" in c or "touch" in c]

    def test_before_waking_a_dark_screen_the_printer_is_told_it_is_the_phone(self):
        self.alarm(FAKE_TOUCH="dark_first")
        self.screen = "0"
        calls = self.listen(["resume"], state="paused")
        self.assertEqual(self.order(calls)[:2], ["TWEAKED_PHONE_TAP ON=1", "arm"])
        self.assertNotIn("TWEAKED_PHONE_TAP ON=0", self.order(calls))

    def test_an_awake_screen_needs_no_such_word(self):
        self.alarm()
        calls = self.listen(["resume"], state="paused")
        self.assertEqual([x for x in self.order(calls) if x.startswith("TWEAKED")], [])

    def test_a_touch_that_fails_takes_the_word_back(self):
        for mode in ("ignores", "missing"):
            with self.subTest(mode):
                self.alarm(FAKE_TOUCH=mode)
                self.screen = "0"
                calls = self.listen(["resume"], state="paused")
                self.assertEqual([x for x in self.order(calls) if x.startswith("TWEAKED")],
                                 ["TWEAKED_PHONE_TAP ON=1", "TWEAKED_PHONE_TAP ON=0"])
                self.log.unlink()
                (self.dir / "log.jsonl.conn").unlink()

    def test_a_screen_that_never_wakes_falls_back_to_the_plain_call(self):
        self.alarm(FAKE_TOUCH="ignores")
        self.screen = "0"
        calls = self.listen(["resume"], state="paused")
        self.assertEqual(self.posts(calls), ["resume"])

    # -- the screen program presses its own button (TWEAKED_ALARM_TAP): no touch, no waking ---------------------------------
    def tap(self, **env):
        self.alarm(Q2_NOTIFY_TAP_TRIES="3", **env)

    def test_the_screen_program_presses_continue_and_nothing_touches_the_screen(self):
        self.tap()
        self.screen = "0"                                       # a dark screen stays dark: no touch, no word to Klipper
        calls = self.listen(["resume"], state="paused")
        self.assertEqual(self.order(calls), ["TWEAKED_ALARM_TAP ACTION=resume"])
        self.assertEqual(self.touches(calls), [])
        self.assertEqual(self.posts(calls), [])

    def test_the_screen_program_presses_stop_too(self):
        self.tap()
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual(self.order(calls), ["TWEAKED_ALARM_TAP ACTION=cancel"])
        self.assertEqual(self.touches(calls), [])
        self.assertEqual(self.posts(calls), [])

    def test_an_answer_that_does_not_come_goes_on_with_the_touch(self):
        for mode in ("ignores", "missing"):
            with self.subTest(mode):
                self.tap(FAKE_TAP=mode, FAKE_TOUCH="acts")
                calls = self.listen(["cancel"], state="paused")
                self.assertEqual(self.order(calls)[0], "TWEAKED_ALARM_TAP ACTION=cancel")
                self.assertEqual([a for a, _ in self.touches(calls)], ["arm", "tap", "disarm"])
                self.assertEqual(self.posts(calls), [])
                self.log.unlink()
                (self.dir / "log.jsonl.conn").unlink()

    def test_without_any_answer_the_plain_call_is_the_last_step(self):
        self.tap(FAKE_TAP="ignores", FAKE_TOUCH="missing")
        calls = self.listen(["resume"], state="paused")
        self.assertEqual(self.order(calls)[0], "TWEAKED_ALARM_TAP ACTION=resume")
        self.assertEqual(self.posts(calls), ["resume"])

    def test_the_screen_program_is_asked_only_for_an_alarm_window(self):
        self.extra_env = {"FAKE_ALARM": "", "FAKE_AI_PAUSE": "0", "Q2_NOTIFY_TAP_TRIES": "3"}
        calls = self.listen(["resume"], state="paused")
        self.assertNotIn("TWEAKED_ALARM_TAP ACTION=resume", self.order(calls))
        self.assertEqual(self.posts(calls), ["resume"])

    def test_nothing_is_asked_when_the_print_is_not_paused(self):
        self.tap()
        calls = self.listen(["resume", "cancel"], state="printing")
        self.assertEqual(self.order(calls), [])

    def test_other_pauses_are_not_touched(self):
        self.plain_call_only("", ai_pause="0")

    def plain_call_only(self, alarm, ai_pause="1"):
        self.extra_env = {"FAKE_ALARM": alarm, "FAKE_AI_PAUSE": ai_pause}
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual(self.touches(calls), [])
        self.assertEqual(self.posts(calls), ["cancel"])

    def test_the_button_is_pressed_although_the_ai_has_cleared_its_record(self):
        # 01.12.2026: 1 s after the pause the record said status=0 while the window stayed on the screen.
        self.extra_env = {"FAKE_ALARM": "foreign=0 status=0 time=1796115774", "FAKE_AI_PAUSE": "1"}
        calls = self.listen(["cancel"], state="paused")
        self.assertEqual([a for a, _ in self.touches(calls)].count("tap"), 1)
        self.assertEqual(self.posts(calls), [])

    def test_an_old_cleared_alarm_is_not_touched_at_a_pause_of_another_kind(self):
        self.plain_call_only("foreign=0 status=0 time=1796048191", ai_pause="0")

    def test_a_later_pause_of_another_kind_is_not_touched_although_an_alarm_is_still_stored(self):
        self.plain_call_only("foreign=1 status=1 time=1796048191", ai_pause="0")

    def test_nothing_is_touched_when_the_print_is_not_paused(self):
        self.alarm()
        calls = self.listen(["cancel", "resume"], state="printing")
        self.assertEqual(self.touches(calls), [])
        self.assertEqual(self.posts(calls), [])

    def test_a_second_stop_after_the_first_does_nothing(self):
        self.alarm()
        calls = self.listen(["cancel", "cancel"], state="paused")
        self.assertEqual([a for a, _ in self.touches(calls)].count("tap"), 1)


if __name__ == "__main__":
    unittest.main()
