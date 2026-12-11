#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""tools/thr_runner.py (runs on the printer, detached): order of steps, what is restarted after each outcome, and that
a dropped SSH link (SIGHUP) does not stop it. The engine and systemctl are replaced by small fake programs.

Run:  python tests/test_thr_runner.py
"""
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RUNNER = REPO / "tools" / "thr_runner.py"
sha = lambda b: hashlib.sha256(b).hexdigest()

STOCK = b"stock-image" * 50
PATCHED = b"patched-img" * 50
BOOT = b"boot" * 100

FAKE_ENGINE = r'''
import json, os, sys, time
cfg_path = os.environ["FAKE_CFG"]
cfg = json.load(open(cfg_path))
op = sys.argv[1]
args = sys.argv[1:]
open(cfg["log"], "a").write("engine " + " ".join(args) + "\n")
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if op == "snapshot":
    code = cfg["snapshot_exit"].pop(0) if cfg["snapshot_exit"] else 0
    json.dump(cfg, open(cfg_path, "w"))
    if code == 0:
        out = opt("--output-dir")
        os.makedirs(out)
        open(os.path.join(out, "bootloader.bin"), "wb").write(bytes.fromhex(cfg["boot_hex"]))
        open(os.path.join(out, "application.bin"), "wb").write(bytes.fromhex(cfg["app_hex"]))
    sys.exit(code)
if op == "transfer":
    time.sleep(cfg.get("transfer_sleep", 0))
    sys.exit(cfg["transfer_exit"])
if op == "verify":
    sys.exit(cfg["verify_exit"])
sys.exit(99)
'''

FAKE_SYSTEMCTL = r'''
import os, sys
open(os.environ["FAKE_LOG"], "a").write("systemctl " + " ".join(sys.argv[1:]) + "\n")
'''


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.work = self.dir / "work"
        (self.work / "dist" / "thr-before").mkdir(parents=True)
        (self.work / "dist" / "thr-before" / "bootloader.bin").write_bytes(BOOT)
        (self.work / "dist" / "thr-before" / "application.bin").write_bytes(STOCK)
        (self.work / "target.bin").write_bytes(PATCHED)
        self.log = self.dir / "log.txt"
        (self.dir / "engine.py").write_text(FAKE_ENGINE)
        (self.dir / "systemctl.py").write_text(FAKE_SYSTEMCTL)
        self.cfg = {"log": str(self.log), "snapshot_exit": [], "transfer_exit": 0, "verify_exit": 0,
                    "boot_hex": BOOT.hex(), "app_hex": PATCHED.hex()}
        self.write_cfg()
        self.env = dict(os.environ, FAKE_CFG=str(self.dir / "cfg.json"), FAKE_LOG=str(self.log))

    def write_cfg(self):
        (self.dir / "cfg.json").write_text(json.dumps(self.cfg))

    def command(self, mode, *extra, image_sha=None):
        cmd = [sys.executable, str(RUNNER), mode, "--workdir", str(self.work), "--settle", "0",
               "--engine-cmd", json.dumps([sys.executable, str(self.dir / "engine.py")]),
               "--systemctl-cmd", json.dumps([sys.executable, str(self.dir / "systemctl.py")])]
        if mode == "write":
            cmd += ["--image", "target.bin", "--image-sha256", image_sha or sha(PATCHED)]
        return cmd + list(extra)

    def run_runner(self, mode, *extra, image_sha=None):
        done = subprocess.run(self.command(mode, *extra, image_sha=image_sha), env=self.env, timeout=60,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return done

    def status(self):
        return json.loads((self.work / "status.json").read_text())

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def services(self):
        return [c for c in self.calls() if c.startswith("systemctl")]

    def engine_calls(self, op):
        return [c for c in self.calls() if c.startswith("engine " + op)]


STOP = ["systemctl stop qidi-client.service", "systemctl stop klipper.service"]
START = ["systemctl start klipper.service", "systemctl start qidi-client.service"]


class SnapshotMode(Case):
    def test_reads_with_services_stopped_and_starts_them_again(self):
        self.cfg["app_hex"] = STOCK.hex()
        self.write_cfg()
        done = self.run_runner("snapshot", "--out", "thr-now")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.services(), STOP + START)
        self.assertTrue((self.work / "dist" / "thr-now" / "application.bin").is_file())
        st = self.status()
        self.assertEqual((st["state"], st["result"], st["services_restarted"]), ("done", "ok", True))
        self.assertIn("--printer-idle-confirmed", self.engine_calls("snapshot")[0])

    def test_unsupported_bootloader_is_a_clear_failure_and_services_come_back(self):
        self.cfg["snapshot_exit"] = [3]
        self.write_cfg()
        self.run_runner("snapshot", "--out", "thr-now")
        st = self.status()
        self.assertEqual((st["result"], st["code"], st["services_restarted"]), ("failed", 3, True))
        self.assertEqual(self.services(), STOP + START)

    def test_engine_missing_still_restarts_services(self):
        cmd = self.command("snapshot", "--out", "x")
        cmd[cmd.index("--engine-cmd") + 1] = json.dumps(["/no/such/engine"])
        subprocess.run(cmd, env=self.env, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(self.services(), STOP + START)
        self.assertEqual(self.status()["result"], "failed")


class WriteMode(Case):
    def test_good_write_is_followed_by_readback_and_verify_then_services_start(self):
        done = self.run_runner("write")
        self.assertEqual(done.returncode, 0, done.stderr)
        transfer = self.engine_calls("transfer")
        self.assertEqual(len(transfer), 1)
        for flag in ("--reset", "--recover-to-stock", "--printer-idle-confirmed", "--confirm-write",
                     "--image", "--backup-dir"):
            self.assertIn(flag, transfer[0])
        self.assertEqual(len(self.engine_calls("snapshot")), 1)
        verify = self.engine_calls("verify")
        self.assertEqual(len(verify), 1)
        self.assertIn("--original-backup-dir", verify[0])
        self.assertEqual(self.services(), STOP + START)
        order = [c.split()[1] for c in self.calls() if c.startswith("engine")]
        self.assertEqual(order, ["transfer", "snapshot", "verify"])
        st = self.status()
        self.assertEqual((st["result"], st["services_restarted"]), ("ok", True))

    def test_fell_back_to_stock_is_reported_and_services_start(self):
        self.cfg["transfer_exit"] = 4
        self.cfg["app_hex"] = STOCK.hex()
        self.write_cfg()
        self.run_runner("write")
        st = self.status()
        self.assertEqual((st["result"], st["services_restarted"]), ("fell_back", True))
        self.assertEqual(self.services(), STOP + START)

    def test_failed_write_and_unreadable_head_leaves_services_stopped(self):
        self.cfg["transfer_exit"] = 1
        self.cfg["snapshot_exit"] = [1]
        self.write_cfg()
        self.run_runner("write")
        st = self.status()
        self.assertEqual((st["result"], st["services_restarted"]), ("unknown_state", False))
        self.assertEqual(self.services(), STOP)

    def test_unconfirmed_end_with_unreadable_head_leaves_services_stopped(self):
        self.cfg["transfer_exit"] = 5
        self.cfg["snapshot_exit"] = [1]
        self.write_cfg()
        self.run_runner("write")
        self.assertEqual(self.status()["result"], "unknown_state")
        self.assertEqual(self.services(), STOP)

    def test_failed_write_but_head_readable_and_known_restarts_services(self):
        self.cfg["transfer_exit"] = 1
        self.cfg["app_hex"] = STOCK.hex()
        self.write_cfg()
        self.run_runner("write")
        st = self.status()
        self.assertEqual((st["result"], st["services_restarted"]), ("failed_but_readable", True))
        self.assertEqual(self.services(), STOP + START)

    def test_verify_failure_is_not_called_ok(self):
        self.cfg["verify_exit"] = 1
        self.write_cfg()
        self.run_runner("write")
        self.assertEqual(self.status()["result"], "verify_failed")

    def test_image_that_does_not_match_its_hash_is_refused_before_anything_is_touched(self):
        self.run_runner("write", image_sha=sha(b"something else"))
        st = self.status()
        self.assertEqual((st["result"], st["services_restarted"]), ("refused", False))
        self.assertEqual(self.calls(), [])

    def test_backup_without_stock_application_is_refused_before_anything_is_touched(self):
        (self.work / "dist" / "thr-before" / "application.bin").write_bytes(b"not stock")
        self.run_runner("write", "--stock-sha256", sha(STOCK))
        self.assertEqual(self.status()["result"], "refused")
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(hasattr(signal, "SIGHUP") and os.name == "posix", "needs POSIX signals")
    def test_hangup_during_the_write_does_not_stop_it(self):
        self.cfg["transfer_sleep"] = 1.5
        self.write_cfg()
        proc = subprocess.Popen(self.command("write"), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(100):  # wait until the write has really started
            if self.engine_calls("transfer"):
                break
            time.sleep(0.05)
        os.kill(proc.pid, signal.SIGHUP)
        proc.wait(timeout=30)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(self.status()["result"], "ok")
        self.assertEqual(self.services(), STOP + START)


if __name__ == "__main__":
    unittest.main(verbosity=2)
