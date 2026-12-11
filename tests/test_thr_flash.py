#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""tools/thr_flash.py (the PC side): making the images, the refusals, the question, and the whole flow against a
pretend printer that really runs tools/thr_runner.py with a fake engine and a fake systemctl.

Run:  python tests/test_thr_flash.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import thr_flash  # noqa: E402

sha = lambda b: hashlib.sha256(b).hexdigest()

# a small made-up firmware with the same kind of two patches the real one has
STOCK = bytearray(bytes((i * 5 + 3) % 253 for i in range(4000)))
STOCK[0x20:0x24] = bytes.fromhex("40f02f83")
STOCK[0x30:0x34] = bytes.fromhex("83f80890")
STOCK = bytes(STOCK)
PATCHED = bytearray(STOCK)
PATCHED[0x20:0x24] = bytes.fromhex("00f02f83")
PATCHED[0x30:0x34] = bytes.fromhex("00221a72")
PATCHED = bytes(PATCHED)
BOOT = bytes(range(256)) * 128
MANIFEST = {"thr": {"size": len(STOCK), "stock_sha256": sha(STOCK), "patched_sha256": sha(PATCHED),
                    "patches": [{"offset": "0x20", "before": "40f02f83", "after": "00f02f83"},
                                {"offset": "0x30", "before": "83f80890", "after": "00221a72"}]}}

FAKE_ENGINE = r'''
import hashlib, json, os, sys
cfg_path = os.environ["FAKE_CFG"]
cfg = json.load(open(cfg_path))
args = sys.argv[1:]
open(cfg["log"], "a").write("engine " + " ".join(args) + "\n")
op = args[0]
def opt(name):
    return args[args.index(name) + 1] if name in args else None
if op == "snapshot":
    step = cfg["snapshots"].pop(0)
    json.dump(cfg, open(cfg_path, "w"))
    if step["exit"] == 0:
        out = opt("--output-dir")
        os.makedirs(out)
        boot, app = bytes.fromhex(cfg["boot_hex"]), bytes.fromhex(step["app_hex"])
        open(os.path.join(out, "bootloader.bin"), "wb").write(boot)
        open(os.path.join(out, "application.bin"), "wb").write(app)
        json.dump({"bootloader_sha256": hashlib.sha256(boot).hexdigest(),
                   "application_sha256": hashlib.sha256(app).hexdigest()}, open(os.path.join(out, "report.json"), "w"))
    sys.exit(step["exit"])
if op == "transfer":
    sys.exit(cfg["transfer_exit"])
if op == "verify":
    sys.exit(cfg["verify_exit"])
sys.exit(99)
'''
FAKE_SYSTEMCTL = r'''
import os, sys
open(os.environ["FAKE_LOG"], "a").write("systemctl " + " ".join(sys.argv[1:]) + "\n")
'''


class LocalRemote:
    """The printer's /tmp/q2_thr_tools as a local folder; launch() runs the real runner with fakes."""

    def __init__(self, base, cfg):
        self.base = Path(base)
        self.root = self.base / "remote"
        self.log = self.base / "log.txt"
        self.cfg_path = self.base / "cfg.json"
        self.cfg = dict(cfg, log=str(self.log))
        self.cfg_path.write_text(json.dumps(self.cfg))
        (self.base / "engine.py").write_text(FAKE_ENGINE)
        (self.base / "systemctl.py").write_text(FAKE_SYSTEMCTL)
        self.launched = []
        self.removed = False
        self.get_failures = 0
        self.put_names = []

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.put_names.append(name)

    def get(self, name):
        if self.get_failures:
            self.get_failures -= 1
            raise OSError("link lost")
        path = self.root / name
        return path.read_bytes() if path.is_file() else None

    def launch(self, mode, *args):
        self.launched.append(mode)
        cmd = [sys.executable, str(REPO / "tools" / "thr_runner.py"), mode, "--workdir", str(self.root),
               "--settle", "0", "--engine-cmd", json.dumps([sys.executable, str(self.base / "engine.py")]),
               "--systemctl-cmd", json.dumps([sys.executable, str(self.base / "systemctl.py")])] + list(args)
        env = dict(os.environ, FAKE_CFG=str(self.cfg_path), FAKE_LOG=str(self.log))
        subprocess.run(cmd, env=env, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def remove(self):
        self.removed = True
        shutil.rmtree(self.root, ignore_errors=True)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


class Images(unittest.TestCase):
    def test_patched_image_is_made_from_the_original(self):
        self.assertEqual(thr_flash.make_patched(STOCK, MANIFEST), PATCHED)

    def test_original_is_made_from_the_patched_image(self):
        self.assertEqual(thr_flash.make_original(PATCHED, MANIFEST), STOCK)

    def test_patch_refuses_other_bytes_at_the_patch_place(self):
        other = bytearray(STOCK)
        other[0x20] ^= 0xff
        with self.assertRaises(thr_flash.ThrError):
            thr_flash.make_patched(bytes(other), MANIFEST)

    def test_patch_refuses_an_image_that_is_not_the_known_original(self):
        other = bytearray(STOCK)
        other[500] ^= 0xff  # patch places fine, but it is not the firmware the tool knows
        with self.assertRaises(thr_flash.ThrError):
            thr_flash.make_patched(bytes(other), MANIFEST)

    REAL_STOCK = REPO.parent / "thr-flash" / "backup-thr-before-20261118" / "application.bin"

    @unittest.skipUnless(REAL_STOCK.is_file(), "the owner's toolhead copy is only on his PC")
    def test_the_owners_real_original_gives_exactly_the_firmware_written_on_18_11(self):
        manifest = thr_flash.load_manifest()
        stock = self.REAL_STOCK.read_bytes()
        patched = thr_flash.make_patched(stock, manifest)
        self.assertEqual(sha(patched), "9d2360ba47ebd720dbef07a0a4ebaf26004360bca090997d7b4a118c41460ac9")
        self.assertEqual(thr_flash.make_original(patched, manifest), stock)

    def test_real_manifest_describes_two_patches_of_four_bytes(self):
        real = thr_flash.load_manifest()["thr"]
        self.assertEqual([len(bytes.fromhex(p["before"])) for p in real["patches"]], [4, 4])
        self.assertEqual(real["size"], 35056)


class Decide(unittest.TestCase):
    def test_flash_from_original_gives_the_patched_image(self):
        target, backup_app = thr_flash.decide("flash", STOCK, MANIFEST)
        self.assertEqual((target, backup_app), (PATCHED, STOCK))

    def test_flash_refuses_when_already_fixed(self):
        with self.assertRaisesRegex(thr_flash.ThrError, "already"):
            thr_flash.decide("flash", PATCHED, MANIFEST)

    def test_revert_from_patched_gives_the_original(self):
        target, backup_app = thr_flash.decide("revert", PATCHED, MANIFEST)
        self.assertEqual((target, backup_app), (STOCK, STOCK))

    def test_revert_refuses_when_already_original(self):
        with self.assertRaisesRegex(thr_flash.ThrError, "already"):
            thr_flash.decide("revert", STOCK, MANIFEST)

    def test_unknown_firmware_is_refused_both_ways(self):
        for action in ("flash", "revert"):
            with self.assertRaises(thr_flash.ThrError):
                thr_flash.decide(action, b"x" * len(STOCK), MANIFEST)


class Question(unittest.TestCase):
    def test_only_a_typed_yes_counts(self):
        for answer, expected in (("yes", True), (" YES ", True), ("y", False), ("", False), ("tak", False),
                                 ("yes please", False), ("no", False)):
            self.assertEqual(thr_flash.said_yes(answer), expected, answer)


class Flow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.backups = self.base / "backups"
        self.printed = []
        self.questions = []

    def remote(self, head=STOCK, after=PATCHED, transfer_exit=0, verify_exit=0, extra_snapshots=()):
        snaps = [{"exit": 0, "app_hex": head.hex()}, {"exit": 0, "app_hex": after.hex()}] + list(extra_snapshots)
        return LocalRemote(self.base, {"boot_hex": BOOT.hex(), "snapshots": snaps,
                                       "transfer_exit": transfer_exit, "verify_exit": verify_exit})

    def go(self, remote, action, answer="yes", idle=None, bootloader_ok=lambda boot: True, **kw):
        def ask(text):
            self.questions.append(text)
            return answer
        return thr_flash.run_action(remote, action, manifest=MANIFEST, backups=self.backups, ask=ask,
                                    say=self.printed.append, idle_check=idle or (lambda: None), poll=0,
                                    sleep=lambda s: None, bootloader_ok=bootloader_ok, **kw)

    def test_backup_saves_the_toolhead_on_the_pc_and_writes_nothing(self):
        r = self.remote()
        self.assertEqual(self.go(r, "backup"), "ok")
        saved = self.backups / ("toolhead-%s-%s" % (sha(BOOT)[:8], sha(STOCK)[:8]))
        self.assertEqual((saved / "application.bin").read_bytes(), STOCK)
        self.assertEqual((saved / "bootloader.bin").read_bytes(), BOOT)
        self.assertEqual(r.launched, ["snapshot"])
        self.assertTrue(r.removed)
        self.assertEqual(self.questions, [])

    def test_flash_writes_verifies_and_cleans_up(self):
        r = self.remote()
        self.assertEqual(self.go(r, "flash"), "ok")
        self.assertEqual(r.launched, ["snapshot", "write"])
        self.assertTrue(r.removed)
        self.assertTrue(any(c.startswith("engine transfer") for c in r.calls()))
        self.assertEqual(len(self.questions), 1)

    def test_answer_other_than_yes_changes_nothing(self):
        r = self.remote()
        self.assertEqual(self.go(r, "flash", answer="n"), "cancelled")
        self.assertEqual(r.launched, ["snapshot"])
        self.assertFalse(any(c.startswith("engine transfer") for c in r.calls()))
        self.assertTrue(r.removed)

    def test_busy_printer_is_refused_before_anything_is_uploaded(self):
        r = self.remote()

        def busy():
            raise thr_flash.ThrError("the printer is printing")
        with self.assertRaises(thr_flash.ThrError):
            self.go(r, "flash", idle=busy)
        self.assertEqual((r.launched, r.put_names), ([], []))

    def test_printer_that_got_busy_while_the_question_was_open_is_not_written(self):
        r = self.remote()
        calls = []

        def idle():
            calls.append(1)
            if len(calls) > 1:
                raise thr_flash.ThrError("the printer is printing")
        with self.assertRaises(thr_flash.ThrError):
            self.go(r, "flash", idle=idle)
        self.assertFalse(any(c.startswith("engine transfer") for c in r.calls()))
        self.assertTrue(r.removed)

    def test_already_fixed_head_is_refused_before_the_question(self):
        r = self.remote(head=PATCHED)
        with self.assertRaisesRegex(thr_flash.ThrError, "already"):
            self.go(r, "flash")
        self.assertEqual(self.questions, [])
        self.assertEqual(r.launched, ["snapshot"])

    def test_revert_goes_back_to_the_original(self):
        r = self.remote(head=PATCHED, after=STOCK)
        self.assertEqual(self.go(r, "revert"), "ok")
        write = [c for c in r.calls() if c.startswith("engine transfer")]
        self.assertEqual(len(write), 1)

    def test_a_wrong_result_on_the_head_is_not_called_ok_even_if_the_printer_says_so(self):
        r = self.remote(after=STOCK)  # printer side claims ok, but the head still holds the original
        self.assertEqual(self.go(r, "flash"), "verify_failed")

    def test_fell_back_is_reported_not_ok(self):
        r = self.remote(after=STOCK, transfer_exit=4)
        self.assertEqual(self.go(r, "flash"), "fell_back")

    def test_unknown_state_leaves_the_printer_folder_and_says_how_to_start_klipper(self):
        r = self.remote(transfer_exit=1, extra_snapshots=[])
        r.cfg["snapshots"][1] = {"exit": 1, "app_hex": ""}
        r.cfg_path.write_text(json.dumps(r.cfg))
        self.assertEqual(self.go(r, "flash"), "unknown_state")
        self.assertFalse(r.removed)
        text = "\n".join(self.printed)
        self.assertIn("systemctl start klipper", text)

    def test_a_dropped_link_while_waiting_does_not_end_the_write(self):
        r = self.remote()
        original = r.launch

        def launch_then_lose_link(mode, *args):
            original(mode, *args)
            if mode == "write":
                r.get_failures = 3
        r.launch = launch_then_lose_link
        self.assertEqual(self.go(r, "flash"), "ok")

    def test_bootloader_without_a_way_back_is_never_written(self):
        r = self.remote()
        with self.assertRaisesRegex(thr_flash.ThrError, "no tested way back"):
            self.go(r, "flash", bootloader_ok=lambda boot: False)
        self.assertEqual(self.questions, [])
        self.assertFalse(any(c.startswith("engine transfer") for c in r.calls()))

    def test_logs_are_kept_on_the_pc(self):
        r = self.remote()
        self.go(r, "flash")
        logs = list((self.backups / "thr-logs").glob("*/status.json"))
        self.assertEqual(len(logs), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
