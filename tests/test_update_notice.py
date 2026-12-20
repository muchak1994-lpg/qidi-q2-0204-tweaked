#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""update-notice: the printer tells the owner once per release that a newer Tweaked version exists.

The script runs on the printer (Python 3.9, standard library only). The tests run it against two small local web
servers: a fake GitHub ("latest release") and a fake Moonraker (print state, objects list, gcode script).
Run:  python tests/test_update_notice.py
"""
import importlib.util
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "modules" / "update-notice"
SCRIPT = MOD / "files" / "q2_update_notice.py"


def load():
    spec = importlib.util.spec_from_file_location("q2_update_notice", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Fake:
    """GitHub + Moonraker on 127.0.0.1; every request is recorded."""

    def __init__(self):
        self.release = {"tag_name": "v1.4.0", "draft": False, "prerelease": False}
        self.release_status = 200
        self.manifest = {"needs_pc": {}}  # what the release's signed manifest says (the notice reads only "needs_pc")
        self.manifest_status = 200
        self.print_state = "standby"
        self.objects = ["print_stats", "gcode_macro _TWEAKED_NOTIFY"]
        self.scripts = []
        self.hits = []
        self.gcode_status = 200
        self.filters = None  # Fluidd's saved console filters; None = no such entry in Moonraker's database
        self.db_status = 200
        self.db_writes = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.hits.append(("GET", self.path, self.headers.get("User-Agent", "")))
                if self.path.startswith("/release"):
                    return self._send(fake.release_status, fake.release)
                if self.path.startswith("/asset/"):  # a file of the release: the manifest
                    return self._send(fake.manifest_status, fake.manifest)
                if self.path.startswith("/printer/objects/list"):
                    return self._send(200, {"result": {"objects": fake.objects}})
                if self.path.startswith("/printer/objects/query"):
                    return self._send(200, {"result": {"status": {"print_stats": {"state": fake.print_state}}}})
                if self.path.startswith("/server/database/item?namespace=fluidd&key=console.consoleFilters"):
                    if fake.db_status != 200 or fake.filters is None:
                        return self._send(fake.db_status if fake.db_status != 200 else 404, {})
                    return self._send(200, {"result": {"value": fake.filters}})
                self._send(404, {})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                fake.hits.append(("POST", self.path, ""))
                if self.path.startswith("/printer/gcode/script"):
                    if fake.gcode_status == 200:
                        fake.scripts.append(body["script"])
                    return self._send(fake.gcode_status, {"result": "ok"})
                if self.path == "/server/database/item":
                    if fake.db_status == 200:
                        fake.db_writes.append(body)
                        fake.filters = body["value"]
                    return self._send(fake.db_status, {"result": "ok"})
                self._send(404, {})

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def release_url(self):
        return "http://127.0.0.1:%d/release" % self.port

    @property
    def moonraker(self):
        return "http://127.0.0.1:%d" % self.port

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


class Case(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.hour = 12  # tests do not depend on when they are run: see QuietHoursTest
        self.real_hour = getattr(self.m, "local_hour", None)
        self.m.local_hour = lambda: self.hour
        self.fake = Fake()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "VERSION").write_text("1.3.1\n", encoding="utf-8")

    def tearDown(self):
        self.fake.stop()
        self.tmp.cleanup()

    def notice(self):
        return self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir)

    def due(self, n):
        return n.step(n.next_fetch + 1)


class AskedTest(Case):
    """TWEAKED_UPDATE_CHECK: the update module leaves the version it found in the file "ask"; the notice tells it in all
    the places the automatic announcement uses."""

    def setUp(self):
        super().setUp()
        self.fake.objects.append("gcode_macro TWEAKED_UPDATE")

    def ask(self, text="1.4.0 0\n"):
        (self.dir / "ask").write_text(text, encoding="utf-8")

    def red(self):
        return [x for x in self.fake.scripts if x.startswith("RESPOND TYPE=error")]

    def phone(self):
        return [x for x in self.fake.scripts if "q2_notify" in x]

    def test_screen_phone_and_fluidd_at_once(self):
        self.ask()
        self.assertEqual(self.notice().asked(), "announced")
        self.assertIn("New TWEAKED version 1.4.0", self.red()[0])
        self.assertIn("Install=update install", self.phone()[0])
        self.assertTrue([x for x in self.fake.scripts if "prompt_button Install" in x])
        self.assertFalse((self.dir / "ask").exists())
        self.assertFalse([x for x in self.fake.scripts if "Last reminder" in x])

    def test_also_at_night_and_after_both_reminders_which_it_does_not_use_up(self):
        self.hour = 23
        n = self.notice()
        n._save_offer({"version": (1, 4, 0), "bundle": True, "shown": 2, "last": 1.0, "rounds": 2, "round_at": 1.0,
                       "pc": False})
        before = (self.dir / "offer.json").read_text(encoding="utf-8")
        self.ask()
        self.assertEqual(n.asked(), "announced")
        self.assertEqual((len(self.red()), len(self.phone())), (1, 1))
        self.assertEqual((self.dir / "offer.json").read_text(encoding="utf-8"), before)
        self.assertFalse((self.dir / "announced").exists())

    def test_during_a_print_only_the_window_in_fluidd(self):
        for state in ("printing", "paused"):
            self.fake.scripts.clear()
            self.fake.print_state = state
            self.ask()
            self.assertEqual(self.notice().asked(), "window-only", state)
            self.assertEqual((self.red(), self.phone()), ([], []), state)
            self.assertTrue([x for x in self.fake.scripts if "prompt_show" in x], state)
            self.assertFalse((self.dir / "ask").exists())

    def test_a_release_for_the_computer_has_no_install_button(self):
        self.ask("1.4.0 1\n")
        self.assertEqual(self.notice().asked(), "announced")
        self.assertIn("installation requires a computer", self.red()[0])
        self.assertFalse([x for x in self.fake.scripts if "Install=" in x or "prompt_button" in x])

    def test_only_a_newer_plain_version_is_told(self):
        for text in ("1.3.1 0\n", "1.0.0 0\n", "M112 0\n", "1.4.0\"M112 0\n", ""):
            self.ask(text)
            self.assertEqual(self.notice().asked(), "nothing", repr(text))
            self.assertFalse((self.dir / "ask").exists())
        self.assertEqual(self.fake.scripts, [])

    def test_it_stays_asked_when_the_printer_does_not_take_the_line(self):
        self.fake.gcode_status = 500
        self.ask()
        self.assertEqual(self.notice().asked(), "failed")
        self.assertTrue((self.dir / "ask").exists())   # the update module then shows the window itself

    def test_nothing_without_a_request_or_when_switched_off(self):
        self.assertEqual(self.notice().asked(), "none")
        (self.dir / "disabled").write_text("", encoding="utf-8")
        self.ask()
        self.assertEqual(self.notice().asked(), "off")
        self.assertEqual(self.fake.scripts, [])


class VersionTest(Case):
    def test_parse(self):
        p = self.m.parse_version
        self.assertEqual(p("1.3.1"), (1, 3, 1))
        self.assertEqual(p("v1.4.0\n"), (1, 4, 0))
        for bad in ("", "1.3", "1.3.1-beta", "v1.3.1; M112", "1.3.1\nM112", "x", "1.3.1.2", None):
            self.assertIsNone(p(bad), repr(bad))

    def test_numeric_not_text_order(self):
        self.assertGreater(self.m.parse_version("1.10.0"), self.m.parse_version("1.9.9"))

    def test_message_is_the_owners_text(self):
        self.assertEqual(self.m.message((1, 4, 0), (1, 3, 1)),
                         "New TWEAKED version 1.4.0 is ready. Attention: installation requires a computer.")


class AnnounceTest(Case):
    def test_newer_release_is_announced_to_screen_and_phone(self):
        n = self.notice()
        self.assertEqual(self.due(n), "announced")
        # the red line, the console line, the phone message and the window without buttons
        self.assertEqual(len([x for x in self.fake.scripts if not x.startswith("RESPOND TYPE=command")]), 3)
        self.assertIn("RESPOND TYPE=error", self.fake.scripts[0])  # makes the window on the printer screen
        self.assertIn("New TWEAKED version 1.4.0 is ready. Attention: installation requires a computer.", self.fake.scripts[0])
        # the console gets a plain line: red there is for errors only, and an update is none
        self.assertTrue(self.fake.scripts[1].startswith('RESPOND MSG="Tweaked update: version 1.4.0 is ready'))
        self.assertNotIn("TYPE=", self.fake.scripts[1])
        self.assertNotIn("New TWEAKED version", self.fake.scripts[1])  # the filter hides that text, not this line
        self.assertIn("RUN_SHELL_COMMAND CMD=q2_notify", self.fake.scripts[2])
        self.assertIn("New TWEAKED version 1.4.0", self.fake.scripts[2])

    def test_no_phone_message_without_the_phone_module(self):
        self.fake.objects = ["print_stats"]
        self.assertEqual(self.due(self.notice()), "announced")
        # the red line for the screen and the plain line for the console (plus the window)
        self.assertEqual(len([x for x in self.fake.scripts if not x.startswith("RESPOND TYPE=command")]), 2)

    def test_once_per_version_even_after_a_restart_of_the_service(self):
        self.assertEqual(self.due(self.notice()), "announced")
        self.fake.scripts.clear()
        again = self.notice()  # a new process: only the files remember
        self.assertEqual(self.due(again), "up-to-date")
        self.assertEqual(self.fake.scripts, [])
        self.fake.release["tag_name"] = "v1.4.1"  # but the next release is news again
        again.next_fetch = 0
        self.assertEqual(again.step(10 ** 9), "announced")

    def test_same_or_older_version_is_silent(self):
        for tag in ("v1.3.1", "v1.3.0", "v0.9.9"):
            self.fake.release["tag_name"] = tag
            self.assertEqual(self.due(self.notice()), "up-to-date", tag)
        self.assertEqual(self.fake.scripts, [])

    def test_drafts_prereleases_and_odd_tags_are_ignored(self):
        for rel in ({"tag_name": "v2.0.0", "draft": True}, {"tag_name": "v2.0.0", "prerelease": True},
                    {"tag_name": "v2.0.0; M112"}, {"tag_name": "nightly"}, {}):
            self.fake.release = rel
            self.assertEqual(self.due(self.notice()), "up-to-date", rel)
        self.assertEqual(self.fake.scripts, [])


def bundle(version):
    names = ["q2-update2-%s.manifest.json" % version, "q2-update2-%s.manifest.json.sig" % version,
             "q2-update2-%s.zip" % version]
    return {"tag_name": "v" + version, "draft": False, "prerelease": False,
            "assets": [{"name": n} for n in names]}


class FromFluiddTest(Case):
    """With the self-update module and a release that carries an update bundle, the window offers Install."""

    def setUp(self):
        super().setUp()
        self.fake.objects = ["print_stats", "gcode_macro TWEAKED_UPDATE"]
        self.fake.release = bundle("1.4.0")

    def window(self):
        return [s for s in self.fake.scripts if s.startswith("RESPOND TYPE=command")]

    def assert_plain_window(self):
        window = " ".join(self.window())
        self.assertIn("installation requires a computer", window)
        for word in ("prompt_button", "prompt_footer_button", "Install"):
            self.assertNotIn(word, window)

    def test_the_phone_message_has_the_same_two_buttons_only_when_it_can_be_installed(self):
        self.fake.objects = self.fake.objects + ["gcode_macro _TWEAKED_NOTIFY"]
        self.due(self.notice())
        phone = [s for s in self.fake.scripts if "q2_notify" in s]
        self.assertEqual(len(phone), 1)
        fields = phone[0].split("--tsv '", 1)[1].rsplit("'", 1)[0].split("	")
        self.assertEqual(fields[6:8], ["Install=update install", "Not now=update later"])
        self.assertEqual(len(fields), 9)

    def test_a_phone_message_for_the_computer_has_no_button(self):
        self.fake.objects = ["print_stats", "gcode_macro _TWEAKED_NOTIFY"]  # no updater: for the computer
        self.due(self.notice())
        phone = [s for s in self.fake.scripts if "q2_notify" in s]
        self.assertNotIn("update install", phone[0])
        self.assertNotIn("Not now", phone[0])

    def test_the_message_and_a_window_with_install_and_not_now(self):
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("Open Fluidd and press Install in the window", self.fake.scripts[0])
        for text in self.fake.scripts[:2]:  # the screen and the console: the check is for when there is no window
            self.assertIn("press Install in the window. No window? Run TWEAKED_UPDATE_CHECK.", text)
            self.assertNotIn("or run", text)
        window = self.window()
        self.assertIn("action:prompt_begin", window[0])
        self.assertTrue(any("Install|TWEAKED_UPDATE CONFIRM=YES|primary" in s for s in window), window)
        self.assertTrue(any("Not now|TWEAKED_UPDATE_LATER" in s for s in window), window)
        self.assertIn("action:prompt_show", window[-1])

    def test_the_window_is_the_same_as_the_one_the_updater_opens(self):
        path = ROOT / "modules" / "self-update" / "files" / "q2_update.py"
        sys.path.insert(0, str(ROOT / "tools"))
        spec = importlib.util.spec_from_file_location("q2_update", path)
        updater = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(updater)
        offered = []
        updater.offer("1.4.0", (1, 3, 1), respond=offered.append)
        self.due(self.notice())
        # the same window, plus one sentence that says what closing it means
        self.assertEqual([w for w in self.window() if "If you close this window" not in w], offered)

    def test_a_release_without_a_bundle_is_for_the_computer(self):
        self.fake.release["assets"] = self.fake.release["assets"][:2]
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("installation requires a computer", self.fake.scripts[0])
        self.assert_plain_window()

    def test_files_under_the_names_up_to_1_4_6_ask_for_the_computer_too(self):
        for asset in self.fake.release["assets"]:
            asset["name"] = asset["name"].replace("q2-update2-", "q2-update-")
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("installation requires a computer", self.fake.scripts[0])
        self.assert_plain_window()

    def test_without_the_update_module_it_is_for_the_computer(self):
        self.fake.objects = ["print_stats"]
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("installation requires a computer", self.fake.scripts[0])
        self.assert_plain_window()


IDENTIFY = ("2026-12-02 10:29:31,061 [websockets.py:_handle_identify()] - Websocket 548081705552 Client Identified - "
            "Name: QIDI Tech, Version: 1.30.5-ab46ef6, Type: web\n")
OPENED = ("2026-12-02 10:29:30,996 [websockets.py:open()] - Websocket Opened: ID: 548081705552, Proxied: True, "
          "User Agent: Mozilla/5.0, Host Name: 100.64.0.5\n")


class ForComputerTest(Case):
    """A release marked "needs the computer" (needs_pc in its manifest, for it or for one the printer skipped): the
    owner's words, no Install anywhere, the same in the window, the console and on the phone. A normal release is as before."""

    TEXT = "New TWEAKED version 1.4.0 is ready. Attention: installation requires a computer."

    def setUp(self):
        super().setUp()
        self.fake.objects = ["print_stats", "gcode_macro TWEAKED_UPDATE", "gcode_macro _TWEAKED_NOTIFY"]
        self.fake.release = bundle("1.4.0")
        for asset in self.fake.release["assets"]:
            asset["browser_download_url"] = "http://127.0.0.1:%d/asset/%s" % (self.fake.port, asset["name"])
        self.fake.manifest = {"needs_pc": {"1.4.0": "changes the screen program"}}

    def window(self):
        return [s for s in self.fake.scripts if s.startswith("RESPOND TYPE=command")]

    def test_the_owners_words_on_the_screen_the_console_and_the_phone(self):
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertEqual(self.m.message((1, 4, 0), (1, 3, 1)), self.TEXT)
        self.assertIn(self.TEXT, self.fake.scripts[0])
        self.assertIn("RESPOND TYPE=error", self.fake.scripts[0])
        self.assertIn("version 1.4.0 is ready. Attention: installation requires a computer.", self.fake.scripts[1])
        self.assertNotIn("New TWEAKED version", self.fake.scripts[1])  # the console filter hides that text
        self.assertIn(self.TEXT, self.fake.scripts[2])  # the phone
        self.assertNotIn("Install", " ".join(self.fake.scripts[:2]))

    def test_the_window_has_the_text_and_no_buttons(self):
        self.assertEqual(self.due(self.notice()), "announced")
        window = self.window()
        self.assertIn("action:prompt_begin", window[0])
        self.assertIn("action:prompt_show", window[-1])
        self.assertTrue(any("installation requires a computer" in s for s in window), window)
        text = " ".join(window)
        for word in ("prompt_button", "prompt_footer_button", "Install", "TWEAKED_UPDATE"):
            self.assertNotIn(word, text)

    def test_it_works_without_the_updater_too(self):
        self.fake.objects = ["print_stats"]
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn(self.TEXT, self.fake.scripts[0])
        self.assertTrue(any("installation requires a computer" in s for s in self.window()))

    def test_a_skipped_release_that_needed_the_computer_counts(self):
        # 1.4.0 itself is harmless, but the printer skipped 1.3.5, which was for the computer
        self.fake.manifest = {"needs_pc": {"1.3.5": "new module"}}
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn(self.TEXT, self.fake.scripts[0])

    def test_a_release_the_printer_already_has_does_not_count(self):
        self.fake.manifest = {"needs_pc": {"1.3.1": "old", "1.3.0": "older"}}  # the printer is on 1.3.1
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("press Install in the window", self.fake.scripts[0])
        self.assertTrue(any("Install|TWEAKED_UPDATE CONFIRM=YES" in s for s in self.window()))

    def test_an_ordinary_release_is_as_before(self):
        self.fake.manifest = {"needs_pc": {}}
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("press Install in the window", self.fake.scripts[0])
        self.assertTrue(any("Install|TWEAKED_UPDATE CONFIRM=YES" in s for s in self.window()))

    def test_a_manifest_that_cannot_be_read_changes_nothing(self):
        for status, body in ((404, {}), (200, "not a dict"), (200, {"needs_pc": "x"}), (200, {"needs_pc": {"x;y": "z"}})):
            self.fake.manifest_status, self.fake.manifest = status, body
            self.fake.scripts.clear()
            with tempfile.TemporaryDirectory() as fresh:  # a state folder of its own: nothing announced yet
                (Path(fresh) / "VERSION").write_text("1.3.1\n", encoding="utf-8")
                n = self.m.Notice(self.fake.release_url, self.fake.moonraker, fresh)
                self.assertEqual(self.due(n), "announced", (status, body))
            self.assertIn("press Install in the window", self.fake.scripts[0], (status, body))

    def test_without_a_bundle_it_is_the_same_text(self):
        self.fake.release["assets"] = self.fake.release["assets"][:2]
        self.assertEqual(self.due(self.notice()), "announced")
        self.assertIn("installation requires a computer", self.fake.scripts[0])

    def test_no_semicolon_quote_or_hash_in_any_line(self):
        self.assertEqual(self.due(self.notice()), "announced")
        for s in self.fake.scripts:
            if not s.startswith("RESPOND"):
                continue  # the phone line has its own, older format
            body = s.split('MSG="', 1)[-1].rsplit('"', 1)[0]
            for bad in (";", "#", "'"):
                self.assertNotIn(bad, body, s)

    def test_the_second_round_says_the_same_and_adds_last_reminder(self):
        self.assertEqual(self.m.message((1, 4, 0), (1, 3, 1), last=True), self.TEXT + " Last reminder.")

    def test_the_window_on_a_visit_is_the_same_plain_one(self):
        log = self.dir / "moonraker.log"
        log.write_text("old\n", encoding="utf-8")
        wall = [1000.0]
        n = self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir, moonraker_log=log, wall=lambda: wall[0])
        self.assertEqual(self.due(n), "announced")
        self.fake.scripts.clear()
        wall[0] += self.m.MIN_GAP + 1
        with open(log, "a", encoding="utf-8") as f:
            f.write(IDENTIFY)
        first = n.watch(0)
        self.assertEqual(first if first != "settling" else n.watch(self.m.SETTLE + 1), "shown")
        text = " ".join(self.fake.scripts)
        self.assertIn("installation requires a computer", text)
        for word in ("prompt_button", "prompt_footer_button", "Install"):
            self.assertNotIn(word, text)


class WindowOnOpenTest(Case):
    """The window in Fluidd is opened TWICE at most per release, all causes together: with the announcement, and once
    more either when somebody opens Fluidd again (Moonraker's log says so) or with the second announcement a day later.
    Never within MIN_GAP of the last one. Fluidd itself brings back a window nobody closed when the page is loaded."""

    def setUp(self):
        super().setUp()
        self.log = self.dir / "moonraker.log"
        self.log.write_text("old line\n" + IDENTIFY, encoding="utf-8")  # an old visit: must not count
        self.fake.release = bundle("1.4.0")
        self.fake.objects = ["print_stats", "gcode_macro TWEAKED_UPDATE"]
        self.wall = [1000.0]
        self.n = self.mk()
        self.assertEqual(self.due(self.n), "announced")
        self.first = list(self.fake.scripts)
        self.fake.scripts.clear()

    def mk(self):
        return self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir, moonraker_log=self.log,
                             wall=lambda: self.wall[0])

    def visit(self, seconds_later=None, line=IDENTIFY):
        """Somebody opens Fluidd; by default long enough after the last window."""
        self.wall[0] += self.m.MIN_GAP + 1 if seconds_later is None else seconds_later
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(line)

    def watch(self, now=0, n=None):
        """Look at the log, then let the settle time pass and look again (what the loop does)."""
        n = n or self.n
        first = n.watch(now)
        return first if first != "settling" else n.watch(now + self.m.SETTLE + 1)

    def windows(self):
        return [s for s in self.fake.scripts if "prompt_begin" in s]

    def test_the_window_of_the_announcement_is_the_first_of_the_two(self):
        text = " ".join(self.first)
        self.assertIn("Install|TWEAKED_UPDATE CONFIRM=YES", text)
        self.assertIn("one more reminder", text)
        self.assertEqual(json.loads((self.dir / "offer.json").read_text(encoding="utf-8"))["shown"], 1)

    def test_old_log_lines_do_not_count_and_nothing_happens_without_a_visit(self):
        self.assertEqual(self.watch(), "no-client")
        self.assertEqual(self.windows(), [])

    def test_a_later_visit_shows_the_last_reminder_and_then_nothing_any_more(self):
        self.visit()
        self.assertEqual(self.watch(), "shown")
        text = " ".join(self.fake.scripts)
        self.assertIn("Last reminder", text)
        self.assertIn("Install|TWEAKED_UPDATE CONFIRM=YES", text)
        self.visit()
        self.assertEqual(self.watch(100), "limit")
        self.assertEqual(len(self.windows()), 1)  # one here, one with the announcement: two

    def test_the_window_waits_a_moment_so_fluidd_is_listening(self):
        self.visit()
        self.assertEqual(self.n.watch(0), "settling")
        self.assertEqual(self.windows(), [])
        self.assertEqual(self.n.watch(self.m.SETTLE + 1), "shown")

    def test_a_reconnect_soon_after_a_window_does_not_use_up_the_second_one(self):
        self.visit(30)  # a phone waking up
        self.assertEqual(self.watch(), "gap")
        self.assertEqual(self.windows(), [])
        self.assertEqual(self.watch(100), "no-client")  # that visit is done with
        self.visit()
        self.assertEqual(self.watch(200), "shown")

    def test_the_second_announcement_brings_no_third_window(self):
        self.visit()
        self.assertEqual(self.watch(), "shown")
        self.fake.scripts.clear()
        self.wall[0] += 24 * 3600
        self.assertEqual(self.n.step(self.n.next_fetch + 1), "announced")
        self.assertEqual(self.windows(), [])  # screen, console and phone still say it
        self.assertTrue(any("TYPE=error" in s for s in self.fake.scripts))

    def test_the_second_announcement_opens_the_second_window_when_nobody_visited(self):
        self.wall[0] += 24 * 3600
        self.assertEqual(self.n.step(self.n.next_fetch + 1), "announced")
        self.assertEqual(len(self.windows()), 1)
        self.assertIn("Last reminder", " ".join(self.fake.scripts))
        self.visit()
        self.assertEqual(self.watch(100), "limit")

    def test_the_count_survives_a_restart_of_the_service(self):
        again = self.mk()
        self.visit()
        self.assertEqual(self.watch(0, again), "shown")
        again = self.mk()
        self.visit()
        self.assertEqual(self.watch(100, again), "limit")

    def test_nothing_on_a_visit_before_the_release_was_announced(self):
        (self.dir / "offer.json").unlink()
        (self.dir / "announced").unlink()
        self.fake.print_state = "printing"
        n = self.mk()
        self.assertEqual(self.due(n), "busy")
        self.fake.print_state = "standby"
        self.visit()
        self.assertEqual(self.watch(0, n), "no-offer")
        self.assertEqual(self.windows(), [])

    def test_installed_or_newer_than_the_offer_means_no_window(self):
        (self.dir / "VERSION").write_text("1.4.0\n", encoding="utf-8")
        self.visit()
        self.assertEqual(self.watch(), "no-offer")
        self.assertEqual(self.windows(), [])

    def test_a_new_release_starts_the_count_again(self):
        self.visit()
        self.assertEqual(self.watch(), "shown")
        self.fake.release = bundle("1.4.1")
        self.fake.scripts.clear()
        self.assertEqual(self.n.step(self.n.next_fetch + 1), "announced")
        self.assertIn("one more reminder", " ".join(self.fake.scripts))
        self.fake.scripts.clear()
        self.visit()
        self.assertEqual(self.watch(100), "shown")
        self.assertIn("Last reminder", " ".join(self.fake.scripts))

    def test_not_while_printing_and_the_visit_is_not_used_up(self):
        self.fake.print_state = "printing"
        self.visit()
        self.assertEqual(self.watch(), "busy")
        self.fake.print_state = "standby"
        self.visit(5)
        self.assertEqual(self.watch(100), "shown")

    def test_without_the_updater_the_window_has_no_buttons(self):
        self.fake.objects = ["print_stats"]
        self.visit()
        self.assertEqual(self.watch(), "shown")
        text = " ".join(self.fake.scripts)
        self.assertIn("installation requires a computer", text)
        for word in ("prompt_button", "prompt_footer_button", "Install"):
            self.assertNotIn(word, text)

    def test_only_web_clients_count(self):
        self.visit(line=IDENTIFY.replace("Type: web", "Type: bot"))
        self.visit(line=OPENED)
        self.assertEqual(self.watch(), "no-client")

    def test_a_rotated_or_missing_log_is_survived(self):
        self.log.unlink()
        self.assertEqual(self.watch(), "no-client")
        self.wall[0] += self.m.MIN_GAP + 1
        self.log.write_text(IDENTIFY, encoding="utf-8")  # the new file after the nightly rotation
        self.assertEqual(self.watch(), "shown")

    def test_off_switch_stops_the_windows_too(self):
        (self.dir / "disabled").write_text("", encoding="utf-8")
        self.visit()
        self.assertEqual(self.watch(), "off")

    def test_window_text_has_no_semicolon_quote_or_hash_and_promises_no_red_line(self):
        for shown in (0, 1):
            for line in self.m.window(self.m.parse_version("1.4.0"), self.m.parse_version("1.3.1"), shown):
                self.assertNotIn(";", line)
                self.assertNotIn('"', line)
                self.assertNotIn("#", line)
                self.assertNotIn("red line", line)


class RoundsTest(Case):
    """Every release is announced twice at most (screen, console, phone): at once, and once more 24 hours later while it
    is still not installed. Somebody who ignored both does not want it: silence until the next release."""

    def setUp(self):
        super().setUp()
        self.wall = [10000.0]
        self.mk = lambda: self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir, wall=lambda: self.wall[0])
        self.n = self.mk()

    def later(self, seconds, n=None):
        self.wall[0] += seconds
        n = n or self.n
        return n.step(n.next_fetch + 1)

    def test_a_second_announcement_comes_24_hours_after_the_first_and_says_it_is_the_last(self):
        self.assertEqual(self.due(self.n), "announced")
        first = list(self.fake.scripts)
        self.assertNotIn("Last reminder", " ".join(first))
        self.fake.scripts.clear()
        self.assertEqual(self.later(self.m.CHECK_EVERY), "up-to-date")  # 12 hours: not yet
        self.assertEqual(self.fake.scripts, [])
        self.assertEqual(self.later(self.m.CHECK_EVERY), "announced")  # 24 hours
        self.assertEqual(len(self.fake.scripts), len(first))  # the same channels again
        self.assertIn("Last reminder", self.fake.scripts[0])
        self.assertIn("Last reminder", self.fake.scripts[1])

    def test_never_a_third_time_for_the_same_release(self):
        self.assertEqual(self.due(self.n), "announced")
        self.assertEqual(self.later(24 * 3600), "announced")
        self.fake.scripts.clear()
        for _ in range(6):  # three more days of checks
            self.assertEqual(self.later(12 * 3600), "up-to-date")
        self.assertEqual(self.fake.scripts, [])

    def test_the_rounds_survive_a_restart_of_the_service(self):
        self.assertEqual(self.due(self.n), "announced")
        self.fake.scripts.clear()
        again = self.mk()
        self.assertEqual(self.later(3600, again), "up-to-date")  # one hour later, new process
        self.assertEqual(self.later(24 * 3600, again), "announced")
        again = self.mk()
        self.fake.scripts.clear()
        self.assertEqual(self.later(24 * 3600, again), "up-to-date")  # both rounds are used up
        self.assertEqual(self.fake.scripts, [])

    def test_a_new_release_starts_two_new_rounds(self):
        self.assertEqual(self.due(self.n), "announced")
        self.assertEqual(self.later(24 * 3600), "announced")
        self.fake.release["tag_name"] = "v1.4.1"
        self.fake.scripts.clear()
        self.assertEqual(self.later(3600), "announced")
        self.assertNotIn("Last reminder", " ".join(self.fake.scripts))
        self.assertEqual(self.later(24 * 3600), "announced")
        self.assertIn("Last reminder", " ".join(self.fake.scripts))

    def test_installed_in_between_means_no_second_round(self):
        self.assertEqual(self.due(self.n), "announced")
        (self.dir / "VERSION").write_text("1.4.0" + chr(10), encoding="utf-8")
        self.fake.scripts.clear()
        self.assertEqual(self.later(24 * 3600), "up-to-date")
        self.assertEqual(self.fake.scripts, [])

    def test_the_second_round_waits_for_the_end_of_a_print(self):
        self.assertEqual(self.due(self.n), "announced")
        self.fake.scripts.clear()
        self.fake.print_state = "printing"
        self.assertEqual(self.later(24 * 3600), "busy")
        self.fake.print_state = "standby"
        self.assertEqual(self.n.step(self.n.next_busy + 1), "announced")
        self.assertIn("Last reminder", self.fake.scripts[0])

    def test_a_state_from_the_older_version_counts_as_one_round_done(self):
        # 1.4.3 and before wrote only the file "announced"
        (self.dir / "announced").write_text("1.4.0" + chr(10), encoding="utf-8")
        self.assertEqual(self.due(self.n), "up-to-date")  # no new first round for the same release
        self.assertEqual(self.later(24 * 3600), "announced")
        self.assertIn("Last reminder", self.fake.scripts[0])

    def test_the_last_reminder_text_has_no_semicolon_quote_or_hash(self):
        for last in (False, True):
            for can in (False, True):
                text = self.m.message((1, 4, 0), (1, 3, 1), can, last)
                for bad in (";", '"', "#"):
                    self.assertNotIn(bad, text)
        self.assertIn("Last reminder", self.m.message((1, 4, 0), (1, 3, 1), True, True))


class SafetyTest(Case):
    def test_never_while_a_print_runs_or_is_paused_then_later(self):
        n = self.notice()
        for state in ("printing", "paused"):
            self.fake.print_state = state
            self.assertEqual(self.due(n), "busy", state)
            self.assertEqual(self.fake.scripts, [])
        self.fake.print_state = "complete"
        self.assertEqual(n.step(n.next_busy + 1), "announced")  # nothing was lost

    def test_unreadable_print_state_counts_as_busy(self):
        n = self.notice()
        n.moonraker = "http://127.0.0.1:1"  # nothing listens: Moonraker is down
        self.assertEqual(self.due(n), "busy")

    def test_github_down_retries_later_and_stays_quiet(self):
        self.fake.release_status = 500
        n = self.notice()
        self.assertEqual(self.due(n), "fetch-failed")
        self.assertEqual(self.fake.scripts, [])
        self.fake.release_status = 200
        self.assertEqual(n.step(n.next_fetch + 1), "announced")

    def test_no_release_at_all_is_not_a_failure(self):
        self.fake.release_status = 404
        n = self.notice()
        self.assertEqual(self.due(n), "up-to-date")
        self.assertEqual(self.fake.scripts, [])

    def test_one_request_per_interval_not_more(self):
        n = self.notice()
        self.assertEqual(self.due(n), "announced")
        gets = [h for h in self.fake.hits if h[1].startswith("/release")]
        self.assertEqual(len(gets), 1)
        t = n.next_fetch
        self.assertEqual(n.step(t - 1), "waiting")
        self.assertEqual(len([h for h in self.fake.hits if h[1].startswith("/release")]), 1)
        self.assertGreaterEqual(n.next_fetch - (t - self.m.CHECK_EVERY), 0)
        self.assertEqual(self.m.CHECK_EVERY, 12 * 3600)  # twice a day; never more often than that

    def test_request_carries_nothing_about_the_owner(self):
        self.due(self.notice())
        ua = [h[2] for h in self.fake.hits if h[1].startswith("/release")][0]
        self.assertEqual(ua, "q2-update-notice")

    def test_off_switch_file_and_missing_version_file(self):
        (self.dir / "disabled").write_text("", encoding="utf-8")
        self.assertEqual(self.due(self.notice()), "off")
        self.assertEqual(self.fake.hits, [])
        (self.dir / "disabled").unlink()
        (self.dir / "VERSION").unlink()
        self.assertEqual(self.due(self.notice()), "no-version")
        self.assertEqual(self.fake.hits, [])

    def test_failed_announcement_is_retried_and_not_marked_done(self):
        self.fake.gcode_status = 500
        n = self.notice()
        self.assertEqual(self.due(n), "announce-failed")
        self.assertFalse((self.dir / "announced").exists())
        self.fake.gcode_status = 200
        self.assertEqual(n.step(n.next_busy + 1), "announced")
        self.assertEqual((self.dir / "announced").read_text(encoding="utf-8").strip(), "1.4.0")

    def test_upgrade_in_between_cancels_a_pending_message(self):
        self.fake.print_state = "printing"
        n = self.notice()
        self.assertEqual(self.due(n), "busy")
        (self.dir / "VERSION").write_text("1.4.0\n", encoding="utf-8")  # the owner installed it meanwhile
        self.fake.print_state = "standby"
        self.assertEqual(n.step(n.next_busy + 1), "up-to-date")
        self.assertEqual(self.fake.scripts, [])


class ConsoleTidyTest(Case):
    """The update from Fluidd does not run actions of modules without files, so it cannot change Fluidd's console
    filters. This service is restarted by every update that changes it, and then turns the filters an earlier release
    left behind into today's (once, only filters of this project, never while the update is still being checked)."""

    RELEASED = [  # what releases up to 1.4.4 left in Fluidd's settings (read from a real printer, 2.12.2026)
        {"id": "tweaked-timelapse-frame", "enabled": True, "name": "Echo of timelapse frame (hidden by Tweaked)",
         "type": "contains", "value": "MACRO=TIMELAPSE_TAKE_FRAME VARIABLE=takingframe"},
        {"id": "tweaked-ai-code", "enabled": True, "name": "Echo of AI status code (hidden by Tweaked)",
         "type": "contains", "value": "VARIABLE=qdc_ai_error_code"},
        {"id": "tweaked-notify-echo", "enabled": True, "name": "Echo of phone message command (hidden by Tweaked)",
         "type": "contains", "value": "RUN_SHELL_COMMAND CMD=q2_notify"},
        {"id": "tweaked-update-echo", "enabled": False,
         "name": "Echo of update notice command (hidden by Tweaked; the red message stays)",
         "type": "contains", "value": 'RESPOND TYPE=error MSG="New TWEAKED version'},
        {"id": "tweaked-smart-status-echo", "enabled": True, "name": "Echo of screen state command (hidden by Tweaked)",
         "type": "contains", "value": "SMART_STATUS MODE="},
        {"id": "tweaked-smart-status-state", "enabled": True, "name": "Screen state repeat line (hidden by Tweaked)",
         "type": "contains", "value": "SMART_STATUS state updated"}]
    OWN = {"id": "mine", "enabled": True, "name": "Mine", "type": "contains", "value": "xyz"}

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(ROOT / "tools"))  # on the printer console_filters.py lies next to the program
        self.updater = self.dir / "updater"
        self.updater.mkdir()
        self.fake.filters = [dict(self.OWN)] + [dict(f) for f in self.RELEASED]

    def tearDown(self):
        sys.path.remove(str(ROOT / "tools"))
        super().tearDown()

    def tidy_notice(self):
        return self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir,
                             filters_file=MOD / "files" / "console_filters.json", update_state=self.updater)

    def shipped(self):
        return json.loads((MOD / "files" / "console_filters.json").read_text(encoding="utf-8"))

    def test_filters_of_an_earlier_release_become_todays(self):
        n = self.tidy_notice()
        self.assertEqual(n.tidy_console(), "tidied")
        self.assertEqual(len(self.fake.db_writes), 1)
        self.assertEqual((self.fake.db_writes[0]["namespace"], self.fake.db_writes[0]["key"]),
                         ("fluidd", "console.consoleFilters"))
        saved = {f["id"]: f for f in self.fake.filters}
        self.assertEqual(saved["mine"], self.OWN)
        self.assertEqual(sorted(i for i in saved if i != "mine"), sorted(w["id"] for w in self.shipped()))
        for w in self.shipped():
            self.assertEqual((saved[w["id"]]["name"], saved[w["id"]]["value"]), (w["name"], w["value"]))
        self.assertFalse(saved["tweaked-update-echo"]["enabled"])  # switched off by the user: stays off
        before = len(self.fake.hits)
        self.assertEqual(n.tidy_console(), "done")
        self.assertEqual(len(self.fake.hits), before)  # once is enough: nothing is asked again

    def test_nothing_of_ours_there_means_nothing_is_added(self):
        for filters in (None, [], [dict(self.OWN)]):  # fluidd-console-filters was left out on this printer
            self.fake.filters = filters
            self.assertEqual(self.tidy_notice().tidy_console(), "nothing", filters)
        self.assertEqual(self.fake.db_writes, [])

    def test_todays_filters_are_left_alone_and_a_deleted_one_stays_deleted(self):
        n = self.tidy_notice()
        n.tidy_console()
        self.fake.db_writes.clear()
        self.fake.filters = [f for f in self.fake.filters if f["id"] != "tweaked-notify-echo"]
        self.assertEqual(self.tidy_notice().tidy_console(), "nothing")
        self.assertEqual(self.fake.db_writes, [])

    def test_filters_the_user_rewrote_do_not_set_it_off(self):
        self.fake.filters = [dict(f, value="my text %d" % i) for i, f in enumerate(self.RELEASED)]
        self.assertEqual(self.tidy_notice().tidy_console(), "nothing")
        self.assertEqual(self.fake.db_writes, [])

    def test_waits_while_the_update_is_not_finished(self):
        (self.updater / "pending.json").write_text("{}", encoding="utf-8")  # may still be taken back
        n = self.tidy_notice()
        self.assertEqual(n.tidy_console(), "later")
        self.assertEqual(self.fake.db_writes, [])
        (self.updater / "pending.json").unlink()
        self.assertEqual(n.tidy_console(), "tidied")

    def test_tries_again_when_moonraker_is_not_there_yet(self):
        n = self.tidy_notice()
        self.fake.db_status = 503
        self.assertEqual(n.tidy_console(), "later")
        self.fake.db_status = 200
        self.assertEqual(n.tidy_console(), "tidied")

    def test_without_the_list_nothing_happens(self):
        n = self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir,
                          filters_file=self.dir / "no-such.json", update_state=self.updater)
        self.assertEqual(n.tidy_console(), "nothing")
        self.assertEqual(self.fake.db_writes, [])


class QuietHoursTest(Case):
    """No news about a new release at night (20:00-7:00 by the printer's clock): it waits until the morning. Only this
    notice: print messages from phone-notifications are another module."""

    def test_nothing_is_said_at_night_and_it_comes_in_the_morning(self):
        self.hour = 23
        n = self.notice()
        now = n.next_fetch + 1
        self.assertEqual(n.step(now), "quiet")
        self.assertEqual(self.fake.scripts, [])  # no screen window, no console line, no phone message
        self.assertFalse((self.dir / "announced").exists())
        self.assertTrue(any(path.startswith("/release") for _, path, _ in self.fake.hits))  # looking is silent
        self.assertEqual(n.step(now + 60), "waiting")
        self.hour = 7
        self.assertEqual(n.step(now + self.m.BUSY_RETRY + 1), "announced")
        self.assertIn("RUN_SHELL_COMMAND CMD=q2_notify", " ".join(self.fake.scripts))

    def test_the_hours(self):
        for hour, quiet in ((19, False), (20, True), (23, True), (0, True), (6, True), (7, False), (12, False)):
            self.hour = hour
            self.assertEqual(self.notice().is_quiet(), quiet, hour)

    def test_the_second_announcement_waits_for_the_morning_too(self):
        wall = [1000.0]
        n = self.m.Notice(self.fake.release_url, self.fake.moonraker, self.dir, wall=lambda: wall[0])
        self.assertEqual(self.due(n), "announced")
        self.fake.scripts.clear()
        wall[0] += 24 * 3600
        self.hour = 21
        self.assertEqual(n.step(n.next_fetch + 1), "quiet")
        self.assertEqual(self.fake.scripts, [])
        self.hour = 8
        self.assertEqual(n.step(n.next_busy + 1), "announced")
        self.assertIn("Last reminder", " ".join(self.fake.scripts))

    def test_the_hour_is_the_printers_own_clock(self):
        before = time.localtime().tm_hour
        got = self.real_hour()
        self.assertIn(got, (before, time.localtime().tm_hour))


class ModuleTest(unittest.TestCase):
    def test_version_file_matches_the_release(self):
        shipped = (MOD / "files" / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(shipped, (ROOT / "VERSION").read_text(encoding="utf-8").strip(),
                         "bump modules/update-notice/files/VERSION together with VERSION")

    def test_module_json_and_files(self):
        m = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        self.assertTrue(m["default"])  # on for everyone
        self.assertEqual(set(m["files"]), {
            "/usr/local/lib/q2-update-notice/q2_update_notice.py",
            "/usr/local/lib/q2-update-notice/console_filters.py",
            "/usr/local/lib/q2-update-notice/console_filters.json",
            "/usr/local/lib/q2-update-notice/VERSION",
            "/etc/systemd/system/q2-update-notice.service"})
        for spec in m["files"].values():
            self.assertTrue((MOD / spec["source"]).is_file(), spec["source"])
        service = (MOD / "files" / "q2-update-notice.service").read_text(encoding="utf-8")
        self.assertIn("q2_update_notice.py", service)
        self.assertNotIn("\r", service)

    def test_the_printer_gets_the_same_filters_as_the_installer(self):
        module = json.loads((ROOT / "modules" / "fluidd-console-filters" / "module.json").read_text(encoding="utf-8"))
        shipped = json.loads((MOD / "files" / "console_filters.json").read_text(encoding="utf-8"))
        self.assertEqual(shipped, json.loads(module["actions"][0][1]),
                         "change modules/update-notice/files/console_filters.json together with fluidd-console-filters")

    def test_the_updaters_installer_gets_the_filter_code_too(self):
        m = json.loads((ROOT / "modules" / "self-update" / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(m["files"]["/usr/local/lib/q2-update/console_filters.py"],
                         {"source": "../../tools/console_filters.py"})
        compile((ROOT / "tools" / "console_filters.py").read_text(encoding="utf-8"), "console_filters.py", "exec",
                dont_inherit=True)

    def test_an_update_restarts_the_screen_program_so_the_window_goes_away(self):
        # the window about the new version belongs to QIDI's screen program and stays until somebody taps OK; the update
        # from Fluidd restarts what the modules it changes name here (every release changes this module's VERSION)
        m = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        self.assertEqual(m.get("restart"), ["qidi-client"])
        self.assertIn("/usr/local/lib/q2-update-notice/VERSION", m["files"])

    def test_script_is_python39_clean_and_has_no_secrets(self):
        src = SCRIPT.read_text(encoding="utf-8")
        compile(src, str(SCRIPT), "exec", dont_inherit=True)
        self.assertNotIn("\r", src)
        for word in ("password", "token", "apikey", "192.168", "100.73"):
            self.assertNotIn(word, src.lower())


if __name__ == "__main__":
    unittest.main()
