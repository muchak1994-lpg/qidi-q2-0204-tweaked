#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Phone notifications: time left up to 50 % = the slicer's estimate minus the print time (like the printer screen).

The helper q2_notify_eta.py asks Moonraker for the print file's estimated_time; the sender script turns the token
@@ETA:<elapsed>:<fallback>@@ into text. Run:  python tests/test_notify_eta.py   (the sender part needs sh: skipped on Windows)
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
FILES = ROOT / "modules" / "phone-notifications" / "files"
ETA = FILES / "q2_notify_eta.py"
SEND = FILES / "q2_notify_send.sh"


def serve(filename, estimated, history=None, sdcard=None, **meta):
    """A stand-in Moonraker: print_stats says which file is printing, metadata gives its estimate.
    history = list of answers of /server/history/list (each a list of jobs); the last one repeats."""
    answers = list(history or [])

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlparse(self.path)
            if u.path == "/server/history/list" and answers:
                body = {"result": {"count": 1, "jobs": answers.pop(0) if len(answers) > 1 else answers[0]}}
            elif u.path == "/printer/objects/query" and u.query == "virtual_sdcard":
                body = {"result": {"status": {"virtual_sdcard": sdcard or {}}}}
            elif u.path == "/printer/objects/query":
                body = {"result": {"status": {"print_stats": {"filename": filename}}}}
            elif u.path == "/server/files/metadata" and parse_qs(u.query).get("filename") == [filename]:
                body = {"result": dict(estimated_time=estimated, **meta)}
            else:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def run_eta(elapsed, url, *flags):
    r = subprocess.run([sys.executable, "-I", str(ETA), *flags, str(elapsed)], capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, Q2_MOONRAKER=url))
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


class EtaHelperTests(unittest.TestCase):
    def test_estimate_minus_elapsed(self):
        srv, url = serve("hdd500-12mm_PLA_1h1m.gcode.3mf", 3644)
        self.addCleanup(srv.shutdown)
        self.assertEqual(run_eta(900, url), "2744")

    def test_name_with_space_and_polish_letters_and_folder(self):
        name = "dir/Wieża 12mm (v2).gcode.3mf"
        srv, url = serve(name, 7200)
        self.addCleanup(srv.shutdown)
        self.assertEqual(run_eta(3600, url), "3600")

    def test_never_negative(self):
        srv, url = serve("a.gcode", 600)
        self.addCleanup(srv.shutdown)
        self.assertEqual(run_eta(900, url), "0")

    def test_no_estimate_prints_nothing(self):
        for est in (0, None):
            srv, url = serve("a.gcode", est)
            self.addCleanup(srv.shutdown)
            self.assertEqual(run_eta(100, url), "")

    def test_weight_is_the_slicer_weight_in_proportion_to_the_filament_used(self):
        srv, url = serve("a.gcode", 3644, filament_total=7960.0, filament_weight_total=23.18)
        self.addCleanup(srv.shutdown)
        self.assertEqual(run_eta(7960, url, "--weight"), "23")          # all of it, whole grams
        self.assertEqual(run_eta(3980, url, "--weight"), "12")          # half of it (11.6)
        self.assertEqual(run_eta(9000, url, "--weight"), "23")          # purge lines: never more than the slicer's weight

    def test_weight_prints_nothing_without_the_slicer_numbers(self):
        for meta in ({}, {"filament_total": 0, "filament_weight_total": 5.0}, {"filament_total": 7960.0}):
            srv, url = serve("a.gcode", 3644, **meta)
            self.addCleanup(srv.shutdown)
            self.assertEqual(run_eta(7960, url, "--weight"), "")

    # ---- --layers: the layer count of the file that is printing, from its header (Klipper learns it only later, from the
    # start G-code, and Moonraker's metadata has none for Orca files) ----
    HEADER = b"; HEADER_BLOCK_START\n; BambuStudio\n; total layer number: 192\n; HEADER_BLOCK_END\nG28\n"

    def folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def layers(self, path, plate="1"):
        srv, url = serve("a.gcode", 600, sdcard={"file_path": None if path is None else str(path), "plate_index": plate})
        self.addCleanup(srv.shutdown)
        r = subprocess.run([sys.executable, "-I", str(ETA), "--layers"], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, Q2_MOONRAKER=url))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_layers_from_a_plain_gcode_file(self):
        path = self.folder() / "Wieża 12mm (v2).gcode"
        path.write_bytes(self.HEADER)
        self.assertEqual(self.layers(path), "192")

    def test_layers_from_the_printed_plate_of_a_3mf_file(self):
        path = self.folder() / "two plates.gcode.3mf"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("Metadata/plate_1.gcode", self.HEADER)
            z.writestr("Metadata/plate_2.gcode", self.HEADER.replace(b"192", b"37"))
        self.assertEqual(self.layers(path, "2"), "37")
        self.assertEqual(self.layers(path, "1"), "192")

    def test_layers_is_the_number_the_printer_will_show_later(self):
        # the start G-code tells Klipper the total ("Layer x/193" in the later messages); the header can differ by one
        path = self.folder() / "a.gcode"
        path.write_bytes(self.HEADER + b"; machine_start_gcode = SET_PRINT_STATS_INFO TOTAL_LAYER=7\n"
                         + b"SET_PRINT_STATS_INFO TOTAL_LAYER=193\nG1 X1\n")
        self.assertEqual(self.layers(path), "193")
        path.write_bytes(self.HEADER + b"SET_PRINT_STATS_INFO TOTAL_LAYER=0\n")     # says nothing: the header counts
        self.assertEqual(self.layers(path), "192")
        path.write_bytes(b"G28\nSET_PRINT_STATS_INFO TOTAL_LAYER=5\n")             # a file without that header
        self.assertEqual(self.layers(path), "5")

    def test_layers_are_found_behind_a_picture_at_the_start_of_the_file(self):
        path = self.folder() / "a.gcode"
        path.write_bytes(self.HEADER + b"; thumbnail data\n" * 8000 + b"SET_PRINT_STATS_INFO TOTAL_LAYER=193\n")
        self.assertEqual(self.layers(path), "193")

    def test_layers_unknown_prints_nothing(self):
        d = self.folder()
        (d / "no header.gcode").write_bytes(b"G28\n; SET_PRINT_STATS_INFO TOTAL_LAYER=5\n")
        (d / "broken.gcode.3mf").write_bytes(b"not a zip")
        (d / "late.gcode").write_bytes(b"G1 X1\n" * 60000 + self.HEADER)         # only the start of the file is read
        for path in (d / "no header.gcode", d / "broken.gcode.3mf", d / "late.gcode", d / "gone.gcode", None):
            with self.subTest(str(path)):
                self.assertEqual(self.layers(path), "")

    def test_moonraker_unreachable_prints_nothing_and_exits_0(self):
        self.assertEqual(run_eta(100, "http://127.0.0.1:9"), "")

    # ---- --end: how the last print really ended (print_stats is wiped at the end on the QIDI printer; the history is not) ----
    @staticmethod
    def job(status, ago=30, used=28597.3, total=28520.0, weight=83.0, **extra):
        meta = {"filament_total": total, "filament_weight_total": weight}
        meta.update(extra)
        return {"job_id": "000008", "filename": "Mirka.gcode.3mf", "status": status, "end_time": time.time() - ago,
                "filament_used": used, "metadata": meta}

    def end(self, history, **env):
        srv, url = serve("", 0, history=history)
        self.addCleanup(srv.shutdown)
        r = subprocess.run([sys.executable, "-I", str(ETA), "--end"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, Q2_MOONRAKER=url, Q2_NOTIFY_END_TRIES="3", Q2_NOTIFY_END_PAUSE="0.05", **env))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.rstrip("\n")

    def test_end_completed_gives_status_grams_and_millimetres(self):
        self.assertEqual(self.end([[self.job("completed")]]), "completed\t83\t28597")      # grams capped at the slicer's weight

    def test_end_cancelled_gives_the_grams_used_so_far(self):
        self.assertEqual(self.end([[self.job("cancelled", used=2442.7)]]), "cancelled\t7\t2442")

    def test_end_without_the_slicer_numbers_has_an_empty_grams_field(self):
        self.assertEqual(self.end([[self.job("completed", total=0, weight=0)]]), "completed\t\t28597")

    def test_end_waits_while_the_job_is_still_being_written(self):
        running = self.job("in_progress", ago=0)
        self.assertEqual(self.end([[running], [running], [self.job("completed")]]), "completed\t83\t28597")

    def test_end_ignores_an_old_job_of_an_earlier_print(self):
        self.assertEqual(self.end([[self.job("completed", ago=3 * 3600)]]), "")

    def test_end_prints_nothing_without_history(self):
        self.assertEqual(self.end([[]]), "")

    def test_end_prints_nothing_when_moonraker_is_unreachable(self):
        r = subprocess.run([sys.executable, "-I", str(ETA), "--end"], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, Q2_MOONRAKER="http://127.0.0.1:9", Q2_NOTIFY_END_TRIES="2", Q2_NOTIFY_END_PAUSE="0.05"))
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""))


@unittest.skipIf(sys.platform == "win32", "shell script for the printer; run in WSL/Linux")
class EtaTokenTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.out = self.dir / "curl.jsonl"
        (self.dir / "curl.py").write_text("import json,os,sys\nopen(os.environ['OUT'],'a').write(json.dumps(sys.argv[1:])+'\\n')\n")
        (self.dir / "eta.sh").write_text("#!/bin/sh\n[ -n \"$FAKE_ETA\" ] && echo \"$FAKE_ETA\"\nexit 0\n")
        (self.dir / "q2.conf").write_text("ENABLED=1\nNTFY_SERVER=https://n.example\nEVENTS_TOPIC=e\nCMD_TOPIC=c\n")

    def tearDown(self):
        self.tmp.cleanup()

    def message(self, text, **env):
        e = dict(os.environ, Q2_NOTIFY_CONF=str(self.dir / "q2.conf"), Q2_NOTIFY_CURL="python3 %s" % (self.dir / "curl.py"),
                 OUT=str(self.out), Q2_NOTIFY_ETA="sh %s" % (self.dir / "eta.sh"), TZ="UTC", Q2_NOTIFY_NOW="1000000000", **env)
        r = subprocess.run(["sh", str(SEND), "Print 25%", text], env=e, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        call = json.loads(self.out.read_text().splitlines()[-1])
        return json.loads(call[call.index("-d") + 1])["message"]

    def test_slicer_estimate_is_used(self):
        # 3644 s estimate, 900 s printed -> 2744 s = 45 min left, finishing 01:46:40 + 45:44 = 02:32
        self.assertEqual(self.message("elapsed 15 min, @@ETA:900:5400@@", FAKE_ETA="2744"),
                         "elapsed 15 min, 45 min left, done at 02:32")

    def test_over_an_hour(self):
        self.assertEqual(self.message("x @@ETA:900:60@@", FAKE_ETA="11100"), "x 3h 05m left, done at 04:51")

    def test_fallback_when_there_is_no_estimate(self):
        self.assertEqual(self.message("x @@ETA:900:1800@@"), "x 30 min left, done at 02:16")

    def test_filament_token_becomes_grams(self):
        self.assertEqual(self.message("done, filament @@FIL:7960@@", FAKE_ETA="23"), "done, filament 23 g")

    def test_filament_token_falls_back_to_metres(self):
        self.assertEqual(self.message("done, filament @@FIL:12345@@"), "done, filament 12.3 m")
        self.assertEqual(self.message("done, filament @@FIL:800@@"), "done, filament 0.8 m")

    def test_two_different_tokens_in_one_message_both_expand(self):
        self.assertEqual(self.message("x @@FIL:5@@ @@ETA:1:2@@ y", FAKE_ETA="9"), "x 9 g 0 min left, done at 01:46 y")

    def test_zero_left_is_shown_as_0_min(self):
        self.assertEqual(self.message("x @@ETA:900:1800@@", FAKE_ETA="0"), "x 0 min left, done at 01:46")


if __name__ == "__main__":
    unittest.main()
