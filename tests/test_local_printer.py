#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""LocalPrinter: the installer's own plan() and do_install() run against a folder that stands for the printer.
Run:  python tests/test_local_printer.py"""
import hashlib
import http.server
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import firmware  # noqa: E402
import install  # noqa: E402
import local_printer  # noqa: E402

SCRIPT = "/usr/local/lib/q2-thing/thing.py"
CFG = "/home/qidi/printer_data/config/gcode_macro.cfg"
STOCK_CFG = "[gcode_macro A]\ngcode:\n  G1 X1\n[gcode_macro B]\ngcode:\n  M117 hi\n"
OLD_EDIT = [["  G1 X1\n", "  G1 X1\n  M117 old\n"]]
NEW_EDIT = [["  G1 X1\n", "  G1 X1\n  M117 new\n"]]


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Fake:
    """A printer folder, a command log, and the module definitions of 'release 2'."""

    def __init__(self, root):
        self.root = Path(root)
        self.commands = []
        self.p = local_printer.LocalPrinter(root=root, runner=self.run)
        self.v1 = b"print('v1')\n"
        self.v2 = b"print('v2')\n"
        self.put(SCRIPT, self.v1)
        self.put(CFG, STOCK_CFG.replace("  G1 X1\n", "  G1 X1\n  M117 old\n").replace("\n", "\r\n").encode())
        self.modules = [
            {"id": "thing", "files": {SCRIPT: {"source": "x"}}, "restart": ["klipper"]},
            {"id": "macro", "files": {CFG: {"base": "printer", "edits": NEW_EDIT, "previous": [OLD_EDIT]}}},
        ]
        self.built = ({SCRIPT: self.v2, CFG: b"unused"}, {SCRIPT: ["thing"], CFG: ["macro"]})
        self.p.http_json = self.http_json

    def http_json(self, path):
        """Moonraker of an idle printer."""
        return {"result": {"status": {"print_stats": {"state": "standby"}, "extruder": {"target": 0},
                                      "heater_bed": {"target": 0},
                                      "idle_timeout": {"state": "Ready"}, "virtual_sdcard": {"is_active": False},
                                      "multi_color_controller": {}, "heaters": {"available_heaters": []}}}}

    def put(self, path, data):
        real = self.root / path.lstrip("/")
        real.parent.mkdir(parents=True, exist_ok=True)
        real.write_bytes(data)

    def get(self, path):
        return (self.root / path.lstrip("/")).read_bytes()

    def run(self, command):
        self.commands.append(command)
        return b""


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fake = Fake(Path(self.tmp.name) / "printer")
        self.backups = Path(self.tmp.name) / "backups"
        self.backups.mkdir()
        self._old = (firmware.load_index, install.load_history)
        firmware.load_index = lambda: {"files": {}}
        install.load_history = lambda: {SCRIPT: [sha(self.fake.v1)]}
        self.addCleanup(self.restore)

    def restore(self):
        firmware.load_index, install.load_history = self._old


class Files(Case):
    def test_read_write_stat_remove(self):
        p = self.fake.p
        self.assertIsNone(p.sha("/nope"))
        self.assertIsNone(p.read("/nope"))
        p.install(b"abc", "/etc/q2/new.txt", "root", "root", "644")
        self.assertEqual(p.read("/etc/q2/new.txt"), b"abc")
        self.assertEqual(p.sha("/etc/q2/new.txt"), sha(b"abc"))
        if sys.platform != "win32":  # Windows has no Unix modes
            self.assertEqual(p.stat("/etc/q2/new.txt")[2], "644")
        self.assertEqual(p.read_many(["/etc/q2/new.txt", "/nope"]), {"/etc/q2/new.txt": b"abc", "/nope": None})
        p.remove("/etc/q2/new.txt")
        p.remove("/etc/q2/new.txt")  # twice is fine
        self.assertIsNone(p.read("/etc/q2/new.txt"))

    def test_no_temporary_file_is_left_behind(self):
        self.fake.p.install(b"x", "/etc/q2/f", "root", "root", "600")
        names = [x.name for x in (Path(self.tmp.name) / "printer" / "etc" / "q2").iterdir()]
        self.assertEqual(names, ["f"])

    def test_a_write_that_fails_leaves_no_temporary_file_and_removing_clears_an_older_one(self):
        folder = Path(self.tmp.name) / "printer" / "etc" / "q2"
        (folder / "taken").mkdir(parents=True)
        (folder / "taken" / "x").write_bytes(b"")  # a folder with content cannot be replaced by a file
        with self.assertRaises(OSError):
            self.fake.p.install(b"x", "/etc/q2/taken", "root", "root", "644")
        self.assertEqual([x.name for x in folder.iterdir()], ["taken"])
        (folder / ("f" + install.TMP_SUFFIX)).write_bytes(b"half")  # left by a power cut
        self.fake.p.remove("/etc/q2/f")
        self.assertEqual([x.name for x in folder.iterdir()], ["taken"])


class Moonraker(unittest.TestCase):
    """The installer waits for Klipper through p.http_json: errors must be the kinds it waits through (as with curl)."""

    def test_nothing_listening_is_an_installer_error(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        p = local_printer.LocalPrinter(moonraker="http://127.0.0.1:%d" % port)
        with self.assertRaises(install.InstallError):
            p.http_json("/printer/info")

    def test_an_error_answer_is_returned_as_moonraker_sent_it(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"error": {"code": 503, "message": "Klippy Disconnected"}}'
                self.send_response(503)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        p = local_printer.LocalPrinter(moonraker="http://127.0.0.1:%d" % server.server_port)
        self.assertNotIn("result", p.http_json("/printer/info"))


class PlanAndInstall(Case):
    def plan(self):
        return install.plan(self.fake.p, self.fake.modules, built=self.fake.built)

    def test_the_installers_plan_sees_an_older_version_of_ours_and_the_old_config_edit(self):
        changes = {path: kind for path, _, kind, _ in self.plan()}
        self.assertEqual(changes, {SCRIPT: "upgrade", CFG: "config"})

    def test_install_replaces_the_file_swaps_the_edit_keeps_the_rest_and_restarts(self):
        changes = self.plan()
        record = install.do_install(self.fake.p, self.fake.modules, changes, "localhost", backups=self.backups,
                                    resumed=set())
        self.assertEqual(self.fake.get(SCRIPT), self.fake.v2)
        cfg = self.fake.get(CFG).decode()
        self.assertIn("M117 new", cfg)
        self.assertNotIn("M117 old", cfg)
        self.assertIn("\r\n", cfg)  # the file's own line ends are kept
        self.assertIn("[gcode_macro B]", cfg)  # the rest of the owner's file is untouched
        self.assertTrue(any("systemctl restart klipper.service" in c for c in self.fake.commands))
        saved = json.loads((record / "install.json").read_text(encoding="utf-8"))
        self.assertTrue(saved["complete"])
        self.assertEqual(Path(record / "files" / SCRIPT.lstrip("/")).read_bytes(), self.fake.v1)

    def test_the_installers_batch_writing_works_without_any_ssh_connection(self):
        class NoConnection:
            def __getattr__(self, name):
                raise AssertionError("the printer's own installer tried to use SSH: " + name)

        self.fake.p.client = self.fake.p.sftp = NoConnection()
        changes = self.plan()
        record = install.do_install(self.fake.p, self.fake.modules, changes, "localhost", backups=self.backups,
                                    resumed=set())
        saved = json.loads((record / "install.json").read_text(encoding="utf-8"))
        self.assertTrue(all(e.get("installed") and "pending" not in e for e in saved["files"].values()))
        self.assertEqual(self.fake.get(SCRIPT), self.fake.v2)

    def test_a_second_run_changes_nothing(self):
        install.do_install(self.fake.p, self.fake.modules, self.plan(), "localhost", backups=self.backups, resumed=set())
        self.assertEqual(list(self.plan()), [])

    def test_a_file_that_is_not_ours_stops_the_plan_before_anything_is_written(self):
        self.fake.put(SCRIPT, b"somebody else's file\n")
        with self.assertRaises(install.InstallError):
            self.plan()
        self.assertEqual(self.fake.get(SCRIPT), b"somebody else's file\n")


if __name__ == "__main__":
    unittest.main()
