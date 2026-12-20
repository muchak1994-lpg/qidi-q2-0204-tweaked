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
    status = {"extruder": {"target": 0.0}, "heater_bed": {"target": heat}}
    # Moonraker answers only for the objects the query names (a missing one is left out)
    status.update({k: v for k, v in json.loads(os.environ.get("FAKE_WORK", "{}")).items() if k.replace(" ", "%20") in url})
    print(json.dumps({"result": {"status": status}}))
elif "TWEAKED_NOTIFY" in url:
    print(json.dumps({"result": {"status": {"gcode_macro _TWEAKED_NOTIFY": {"ai_pause": int(os.environ.get("FAKE_AI_PAUSE", "0"))}}}}))
elif "save_variables" in url:
    print(json.dumps({"result": {"status": {"save_variables": {"variables": {"qdc_ai_error_code": os.environ.get("FAKE_ALARM", "")}}}}}))
elif "SMART_STATUS" in url:
    screen = open(os.environ["FAKE_SCREEN"]).read().strip() if os.path.exists(os.environ["FAKE_SCREEN"]) else "1"
    print(json.dumps({"result": {"status": {"gcode_macro SMART_STATUS": {"ui_screen_active": int(screen)}}}}))
elif "snapshot" in url:
    open(a[a.index("-o") + 1], "wb").write(b"JPEG")
elif "q2_print_start" in url:
    print(json.dumps({"result": {"status": {"q2_print_start": {"job": int(os.environ.get("FAKE_JOB", "7"))}}}}))
elif "/printer/objects/query" in url:
    print(json.dumps({"result": {"status": {"print_stats": {"filename": os.environ.get("FAKE_FILE", "hdd500.gcode"), "state": open(os.environ["FAKE_STATE"]).read().strip()}}}}))
elif "/printer/print/" in url:
    note(post=url.rsplit("/", 1)[1])
    if url.endswith("/resume"):
        open(os.environ["FAKE_STATE"], "w").write("printing")
    if url.endswith("/cancel"):
        open(os.environ["FAKE_STATE"], "w").write("cancelled")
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
                   Q2_NOTIFY_STEP="0", Q2_NOTIFY_LIGHT_WAIT="0", Q2_NOTIFY_TMP=str(self.dir))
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
        self.assertEqual(self.posts(self.listen(["resume 7"], state="paused")), ["resume"])
        self.log.unlink()
        self.assertEqual(self.posts(self.listen(["resume 7"], state="printing")), [])

    def test_cancel_only_when_paused(self):
        self.assertEqual(self.posts(self.listen(["cancel 7"], state="paused")), ["cancel"])
        self.log.unlink()
        self.assertEqual(self.posts(self.listen(["cancel 7"], state="printing")), [])

    def test_resume_twice_second_is_noop(self):
        self.assertEqual(self.posts(self.listen(["resume 7", "resume 7"], state="paused")), ["resume"])

    # The owner, 18.12.2026: Resume / Cancel / Continue / Stop of the pause message count only for the print they were
    # sent for, like the Stop button of a running print. The number is the second the print started (10 digits).
    def test_resume_and_cancel_of_another_print_do_nothing_and_say_so(self):
        for line in ("resume 6", "resume 8", "cancel 6", "cancel 8"):
            with self.subTest(line):
                calls = self.listen([line], state="paused")
                self.assertEqual(self.posts(calls), [])
                self.assertEqual(self.scripts(calls), [])
                (call,) = self.sends(calls)
                self.assertEqual(call[0], "Not done")
                self.assertIn("another print", call[1])
                self.assertNotIn("--action", call)
                for f in (self.log, Path(str(self.log) + ".conn")):
                    f.unlink()

    def test_resume_and_cancel_without_a_number_are_the_buttons_of_an_old_message_and_do_nothing(self):
        calls = self.listen(["resume", "cancel"], state="paused")
        self.assertEqual(self.posts(calls), [])
        self.assertEqual([c[0] for c in self.sends(calls)], ["Not done", "Not done"])

    def test_the_number_of_a_print_is_ten_digits_long(self):
        self.extra_env = {"FAKE_JOB": "1796000123"}
        self.assertEqual(self.posts(self.listen(["resume 1796000123"], state="paused")), ["resume"])
        self.log.unlink()
        (self.dir / "log.jsonl.conn").unlink()
        self.assertEqual(self.posts(self.listen(["stop yes 1796000123"], state="printing")), ["cancel"])

    def test_resume_and_cancel_with_a_broken_number_are_ignored(self):
        bad = ["resume 07", "resume 0", "resume x", "resume 7 7", "resume  7", "cancel 7;x", "cancel -1", "cancel 7x",
               "resume 1234567890123", "RESUME 7"]
        calls = self.listen(bad, state="paused")
        self.assertEqual(self.posts(calls), [])
        self.assertEqual(self.sends(calls), [])

    def test_a_job_number_that_cannot_be_read_resumes_nothing(self):
        self.extra_env = {"FAKE_JOB": "0"}
        self.assertEqual(self.posts(self.listen(["resume 0", "cancel 0"], state="paused")), [])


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

    def test_install_button_does_nothing_while_the_printer_works_cold(self):
        """A movement or a calibration, a file that runs, a drying: none of them need have the nozzle or the bed on."""
        for work in ('{"idle_timeout": {"state": "Printing"}}', '{"virtual_sdcard": {"is_active": true}}',
                     '{"multi_color_controller": {"drying": {"extra": {"dry_state": 1}}}}',
                     '{"heater_generic chamber": {"target": 55.0}}', '{"manual_probe": {"is_active": true}}'):
            self.extra_env = {"FAKE_WORK": work}
            calls = self.listen(["update install"], state="standby")
            self.assertEqual(self.scripts(calls), [], work)
            self.assertIn("busy", " ".join(" ".join(c["send"]) for c in calls if "send" in c), work)
            self.log.unlink()
            (self.dir / "log.jsonl.conn").unlink()

    def test_install_button_does_nothing_while_a_box_heater_is_on(self):
        """The drying of a Box heats a heater_box, not the chamber; the phone must not start an update then."""
        for n in (1, 2, 3, 4):
            self.extra_env = {"FAKE_WORK": '{"heater_generic heater_box%d": {"target": 55.0}}' % n}
            calls = self.listen(["update install"], state="standby")
            self.assertEqual(self.scripts(calls), [], n)
            self.assertIn("busy", " ".join(" ".join(c["send"]) for c in calls if "send" in c), n)
            self.log.unlink()
            (self.dir / "log.jsonl.conn").unlink()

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
        self.assertEqual(self.listen(["resume 7"]), [])


    # The STOP button of the messages of a running print (the owner, 14.12.2026): the button asks "Stop the print?" with a
    # picture, only its "Yes" stops, and both only count for the print the message was sent for (its number, job).
    def stop_flow(self, lines, state="printing", **env):
        self.extra_env = env
        return self.listen(lines, state=state)

    def test_the_stop_button_only_asks_with_a_picture_and_a_yes_button(self):
        for state in ("printing", "paused"):
            with self.subTest(state):
                calls = self.stop_flow(["stop 7"], state=state)
                self.assertEqual(self.posts(calls), [])
                self.assertEqual(self.scripts(calls), [])
                (call,) = self.sends(calls)
                self.assertEqual(call[0], "Stop the print?")
                self.assertIn("hdd500.gcode", call[1])
                self.assertNotIn("--attach", call)       # no picture (owner 18.12): it must never wait for one
                self.assertEqual([call[i + 1] for i, w in enumerate(call) if w == "--action"], ["Yes, stop=stop yes 7"])
                for f in (self.log, Path(str(self.log) + ".conn")):
                    f.unlink()

    def test_the_yes_button_stops_the_print(self):
        for state in ("printing", "paused"):
            with self.subTest(state):
                calls = self.stop_flow(["stop yes 7"], state=state)
                self.assertEqual(self.posts(calls), ["cancel"])
                self.assertEqual(self.scripts(calls), [])
                for f in (self.log, Path(str(self.log) + ".conn")):
                    f.unlink()

    def test_the_yes_button_stops_a_print_that_waits_in_an_ai_alarm_window_through_its_button(self):
        self.extra_env = {"FAKE_ALARM": "foreign=1 status=1 time=1796048191", "FAKE_AI_PAUSE": "1"}
        calls = self.listen(["stop yes 7"], state="paused")
        self.assertEqual(self.scripts(calls), ["TWEAKED_ALARM_TAP ACTION=cancel"])
        self.assertEqual(self.posts(calls), [])

    def test_a_yes_tapped_twice_stops_once(self):
        self.assertEqual(self.posts(self.stop_flow(["stop yes 7", "stop yes 7"])), ["cancel"])

    def test_a_button_of_another_print_does_nothing_and_says_so(self):
        for line in ("stop 6", "stop yes 6", "stop 8", "stop yes 8"):
            with self.subTest(line):
                calls = self.stop_flow([line])
                self.assertEqual(self.posts(calls), [])
                (call,) = self.sends(calls)
                self.assertEqual(call[0], "Not stopped")
                self.assertIn("another print", call[1])
                self.assertNotIn("--action", call)
                for f in (self.log, Path(str(self.log) + ".conn")):
                    f.unlink()

    def test_without_a_running_print_nothing_is_stopped(self):
        for state in ("standby", "complete", "cancelled", "error"):
            for line in ("stop 7", "stop yes 7"):
                with self.subTest((state, line)):
                    calls = self.stop_flow([line], state=state)
                    self.assertEqual(self.posts(calls), [])
                    self.assertEqual(self.scripts(calls), [])
                    (call,) = self.sends(calls)
                    self.assertEqual(call[0], "Not stopped")
                    self.assertIn("not running", call[1])
                    for f in (self.log, Path(str(self.log) + ".conn")):
                        f.unlink()

    def test_malformed_stop_lines_are_ignored(self):
        bad = ["stop", "stop ", "stop x", "stop 7 now", "stop yes", "stop yes ", "stop yes x", "stop yes 7;x", "stop 7;x",
               "STOP 7", "stop  7", "stop yes  7", "stop 7 yes", "stop -1", "stop 7\\x", "stopp 7", "stop yes 7 7", "stop yes 07",
               "stop 07"]
        calls = self.stop_flow(bad)
        self.assertEqual(self.posts(calls), [])
        self.assertEqual(self.sends(calls), [])

    def test_a_job_number_that_cannot_be_read_stops_nothing(self):
        self.extra_env = {"FAKE_JOB": "0"}
        calls = self.listen(["stop 0", "stop yes 0"], state="printing")
        self.assertEqual(self.posts(calls), [])

    @staticmethod
    def touches(calls):
        return [(c["touch"], c.get("body")) for c in calls if "touch" in c]

    STOP = '{"x": 0.3333, "y": 0.7353}'
    CONTINUE = '{"x": 0.6667, "y": 0.7353}'


class AlarmWindowTests(ListenTests):
    """While the window of an AI alarm is on the screen, Stop/Continue press ITS button (30.11.2026)."""

    def alarm(self, kind="foreign", **env):
        self.extra_env = dict(FAKE_ALARM="%s=1 status=1 time=1796048191" % kind, FAKE_AI_PAUSE="1", **env)

    @staticmethod
    def order(calls):
        return [c.get("script") or c.get("touch") for c in calls if "script" in c or "touch" in c]

    def test_the_button_is_pressed_once_by_the_screen_program_and_nothing_else_happens(self):
        # The owner, 14.12.2026: a resume that heats and purges stays "paused" for long, a second step after a
        # few seconds lit the screen and pressed again. So: one press, no touch, no direct command.
        for kind in ("foreign", "noodle"):
            for word in ("resume", "cancel"):
                for tap in ("acts", "ignores", "missing"):
                    with self.subTest((kind, word, tap)):
                        self.alarm(kind, FAKE_TAP=tap)
                        self.screen = "0"
                        calls = self.listen(["%s 7" % word], state="paused")
                        self.assertEqual(self.order(calls), ["TWEAKED_ALARM_TAP ACTION=%s" % word])
                        self.assertEqual(self.posts(calls), [])
                        self.log.unlink()
                        (self.dir / "log.jsonl.conn").unlink()

    def test_the_screen_program_is_asked_only_for_an_alarm_window(self):
        self.extra_env = {"FAKE_ALARM": "", "FAKE_AI_PAUSE": "0", }
        calls = self.listen(["resume 7"], state="paused")
        self.assertNotIn("TWEAKED_ALARM_TAP ACTION=resume", self.order(calls))
        self.assertEqual(self.posts(calls), ["resume"])

    def test_nothing_is_asked_when_the_print_is_not_paused(self):
        self.alarm()
        calls = self.listen(["resume 7", "cancel 7"], state="printing")
        self.assertEqual(self.order(calls), [])
        self.assertEqual(self.posts(calls), [])

    def test_other_pauses_are_not_touched(self):
        self.plain_call_only("", ai_pause="0")

    def plain_call_only(self, alarm, ai_pause="1"):
        self.extra_env = {"FAKE_ALARM": alarm, "FAKE_AI_PAUSE": ai_pause}
        calls = self.listen(["cancel 7"], state="paused")
        self.assertEqual(self.touches(calls), [])
        self.assertEqual(self.posts(calls), ["cancel"])

    def test_the_button_is_pressed_although_the_ai_has_cleared_its_record(self):
        # 01.12.2026: 1 s after the pause the record said status=0 while the window stayed on the screen.
        self.extra_env = {"FAKE_ALARM": "foreign=0 status=0 time=1796115774", "FAKE_AI_PAUSE": "1"}
        calls = self.listen(["cancel 7"], state="paused")
        self.assertEqual(self.order(calls), ["TWEAKED_ALARM_TAP ACTION=cancel"])
        self.assertEqual(self.posts(calls), [])

    def test_an_old_cleared_alarm_is_not_touched_at_a_pause_of_another_kind(self):
        self.plain_call_only("foreign=0 status=0 time=1796048191", ai_pause="0")

    def test_a_later_pause_of_another_kind_is_not_touched_although_an_alarm_is_still_stored(self):
        self.plain_call_only("foreign=1 status=1 time=1796048191", ai_pause="0")


if __name__ == "__main__":
    unittest.main()
