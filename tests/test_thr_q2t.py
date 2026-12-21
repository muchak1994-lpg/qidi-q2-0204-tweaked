#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The second toolhead firmware (`--firmware q2t`): its manifest, the way thr_flash chooses it, and that the default
(the accelerometer-only fix) stays exactly as it was. Nothing here touches a printer.

Run:  python tests/test_thr_q2t.py
"""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import thr_flash  # noqa: E402

sha = lambda b: hashlib.sha256(b).hexdigest()

STOCK_SHA = "1d34b4b0142f2a2047f08c2fae59d827bcee0adbd1563b4bd1de311dff8b2d62"
FIFO_SHA = "9d2360ba47ebd720dbef07a0a4ebaf26004360bca090997d7b4a118c41460ac9"
Q2T_SHA = "846f4187f7d773799fe319d72e0ad6386192210ba8ba1fe7ef896f20a0d67a78"
ENGINE_NAME = "firmware/max4-thr-lis2dw-fifo-v1.json"   # where the unmodified engine looks for its manifest
REAL_DIR = Path(os.environ.get("Q2_FW_RE", "D:/q2-fw-re")) / "patched"


def synthetic(real):
    """A made-up image of the real size that carries the real 'before' bytes, and the manifest that describes it."""
    thr = real["thr"]
    stock = bytearray(bytes((i * 7 + 1) % 251 for i in range(thr["size"])))
    for p in thr["patches"]:
        o = int(p["offset"], 16)
        stock[o:o + len(bytes.fromhex(p["before"]))] = bytes.fromhex(p["before"])
    patched = bytearray(stock)
    for p in thr["patches"]:
        o = int(p["offset"], 16)
        patched[o:o + len(bytes.fromhex(p["after"]))] = bytes.fromhex(p["after"])
    manifest = json.loads(json.dumps(real))
    manifest["thr"]["stock_sha256"], manifest["thr"]["patched_sha256"] = sha(bytes(stock)), sha(bytes(patched))
    return bytes(stock), bytes(patched), manifest


class ManifestFile(unittest.TestCase):
    def setUp(self):
        self.m = thr_flash.load_manifest("q2t")
        self.thr = self.m["thr"]

    def test_it_describes_the_known_original_and_the_known_result(self):
        self.assertEqual((self.thr["size"], self.thr["stock_sha256"], self.thr["patched_sha256"]),
                         (35056, STOCK_SHA, Q2T_SHA))
        self.assertEqual(self.thr["load_address"], "0x08008000")

    def test_it_is_marked_experimental_and_says_it_was_never_run(self):
        self.assertIs(self.m["experimental"], True)
        self.assertIn("NOT been tried", self.m["note"])

    def test_patches_are_inside_the_image_do_not_overlap_and_change_something(self):
        spans = []
        for p in self.thr["patches"]:
            o, n = int(p["offset"], 16), len(bytes.fromhex(p["before"]))
            self.assertEqual(n, len(bytes.fromhex(p["after"])), p["offset"])
            self.assertNotEqual(p["before"], p["after"], p["offset"])
            self.assertLessEqual(o + n, self.thr["size"], p["offset"])
            self.assertTrue(p["description"], p["offset"])
            spans.append((o, o + n))
        spans.sort()
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            self.assertLessEqual(a1, b0, "patches overlap")

    def test_the_accelerometer_fix_is_part_of_it(self):
        offsets = {p["offset"] for p in self.thr["patches"]}
        self.assertTrue({"0x0bfe", "0x0c04"} <= offsets)

    def test_it_names_the_other_firmware_the_head_may_hold(self):
        self.assertIn(FIFO_SHA, self.thr["known_other"])

    def test_the_default_is_still_the_vendor_manifest_unchanged(self):
        vendor = json.loads((REPO / "tools/vendor/valveoil-thr/firmware/max4-thr-lis2dw-fifo-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(thr_flash.load_manifest(), vendor)
        self.assertEqual(thr_flash.load_manifest("fifo"), vendor)
        self.assertEqual(vendor["thr"]["patched_sha256"], FIFO_SHA)

    def test_an_unknown_name_is_refused(self):
        with self.assertRaises(thr_flash.ThrError):
            thr_flash.load_manifest("nope")


class Images(unittest.TestCase):
    def setUp(self):
        self.stock, self.patched, self.manifest = synthetic(thr_flash.load_manifest("q2t"))

    def test_patched_image_is_made_from_the_original_and_back(self):
        self.assertEqual(thr_flash.make_patched(self.stock, self.manifest), self.patched)
        self.assertEqual(thr_flash.make_original(self.patched, self.manifest), self.stock)

    def test_every_patch_place_is_checked(self):
        for p in self.manifest["thr"]["patches"]:
            other = bytearray(self.stock)
            other[int(p["offset"], 16)] ^= 0xFF
            with self.assertRaises(thr_flash.ThrError, msg=p["offset"]):
                thr_flash.make_patched(bytes(other), self.manifest)

    def test_decide_flash_revert_and_the_refusals(self):
        self.assertEqual(thr_flash.decide("flash", self.stock, self.manifest), (self.patched, self.stock))
        self.assertEqual(thr_flash.decide("revert", self.patched, self.manifest), (self.stock, self.stock))
        with self.assertRaisesRegex(thr_flash.ThrError, "already"):
            thr_flash.decide("flash", self.patched, self.manifest)
        with self.assertRaisesRegex(thr_flash.ThrError, "already"):
            thr_flash.decide("revert", self.stock, self.manifest)

    def test_a_head_with_the_accelerometer_only_fix_is_not_written_over_and_is_told_what_to_do(self):
        fifo_head = bytes(len(self.stock))     # stands for the 9d2360ba image: any image the manifest does not list
        manifest = json.loads(json.dumps(self.manifest))
        manifest["thr"]["known_other"] = {sha(fifo_head): "the accelerometer-only fix; put the original back first"}
        for action in ("flash", "revert"):
            with self.assertRaisesRegex(thr_flash.ThrError, "accelerometer-only fix; put the original back first"):
                thr_flash.decide(action, fifo_head, manifest)

    def test_a_firmware_nobody_knows_is_still_refused_plainly(self):
        with self.assertRaisesRegex(thr_flash.ThrError, "does not know"):
            thr_flash.decide("flash", b"x" * len(self.stock), self.manifest)


class Staging(unittest.TestCase):
    class Remote:
        def __init__(self):
            self.files = {}

        def put(self, name, data):
            self.files[name] = data

        def get(self, name):
            return self.files.get(name)

    def test_the_chosen_manifest_goes_to_the_printer_where_the_engine_reads_it(self):
        r = self.Remote()
        thr_flash.stage(r, "q2t")
        self.assertEqual(r.files[ENGINE_NAME], thr_flash.FIRMWARES["q2t"].read_bytes())

    def test_by_default_the_vendor_manifest_goes_as_before(self):
        r = self.Remote()
        thr_flash.stage(r)
        self.assertEqual(r.files[ENGINE_NAME], (REPO / "tools/vendor/valveoil-thr" / ENGINE_NAME).read_bytes())
        self.assertIn("scripts/flash_thr_firmware.py", r.files)

    def test_the_vendor_files_are_not_touched(self):
        want = "8619820de91730a37be0e67dd66d38b2671c01b1b7508a032c5ec11f417cd5e1"
        self.assertEqual(sha((REPO / "tools/vendor/valveoil-thr" / ENGINE_NAME).read_bytes()), want)


class BackupOfAnyKnownFirmware(unittest.TestCase):
    """The engine only reads a head whose firmware is in the manifest it was given. A backup (and status) must not
    fail on a head that holds the other known firmware: 21.12.2026 the plain `backup` was refused on the q2t head."""

    def run_backup(self, holds):
        from unittest import mock
        staged = []
        snapshot = {"bootloader.bin": b"B" * 32768, "application.bin": b"A" * 35056}

        def stage(remote, firmware="fifo"):
            staged.append(firmware)

        def wait_for(remote, say, poll, sleep, what):
            return {"result": "ok" if staged[-1] == holds else "failed", "message": "Unrecognized THR image"}

        said, outs, read = [], [], []

        def start(remote, mode, *args):
            outs.append(args[args.index("--out") + 1])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(thr_flash, "stage", stage), mock.patch.object(thr_flash, "start", start), \
                mock.patch.object(thr_flash, "wait_for", wait_for), mock.patch.object(thr_flash, "check_left_over", lambda r: None), \
                mock.patch.object(thr_flash, "read_snapshot", lambda r, n: read.append(n) or snapshot), \
                mock.patch.object(thr_flash, "save_logs", lambda r, b: Path(tmp)):
            remote = mock.Mock()
            remote.get.return_value = b'{"result": "ok"}'
            result = thr_flash.run_action(remote, "backup", backups=Path(tmp), say=said.append, idle_check=None)
        self.assertEqual(len(set(outs)), len(outs), "the engine refuses an output folder that exists: %s" % outs)
        self.assertEqual(read, outs[-1:])
        return result, staged, said

    def test_a_head_with_the_default_firmware_is_read_at_once(self):
        result, staged, _ = self.run_backup("fifo")
        self.assertEqual((result, staged), ("ok", ["fifo"]))

    def test_a_head_with_the_q2t_firmware_is_read_with_its_manifest(self):
        result, staged, _ = self.run_backup("q2t")
        self.assertEqual((result, staged), ("ok", ["fifo", "q2t"]))

    def test_a_head_with_neither_still_fails_and_writes_nothing(self):
        with self.assertRaises(thr_flash.ThrError):
            self.run_backup("none")


class Words(unittest.TestCase):
    def test_the_question_says_when_a_firmware_is_experimental(self):
        thr = {"patch_id": "x", "thr": {}}
        boot, cur, target = b"b" * 8, b"c" * 8, b"t" * 8
        plain = thr_flash.explain("flash", boot, cur, target, "dir", thr_flash.load_manifest())
        experimental = thr_flash.explain("flash", boot, cur, target, "dir", thr_flash.load_manifest("q2t"))
        self.assertNotIn("EXPERIMENTAL", plain)
        self.assertIn("EXPERIMENTAL", experimental)
        self.assertIn("one toolhead so far", experimental)
        self.assertIn("WRITE the fixed (accelerometer) firmware", plain)

    def test_the_command_line_knows_only_the_two_names(self):
        with self.assertRaises(SystemExit):
            thr_flash.main(["flash", "--host", "x", "--firmware", "nope"])


@unittest.skipUnless((REAL_DIR / "THR_stock_02.02.01.08.bin").is_file() and (REAL_DIR / "THR_q2t.bin").is_file(),
                     "the real images are only on the owner's PC")
class RealImages(unittest.TestCase):
    def setUp(self):
        self.stock = (REAL_DIR / "THR_stock_02.02.01.08.bin").read_bytes()
        self.q2t = (REAL_DIR / "THR_q2t.bin").read_bytes()
        self.manifest = thr_flash.load_manifest("q2t")

    def test_real_original_gives_exactly_the_real_result_and_back(self):
        self.assertEqual(sha(self.stock), STOCK_SHA)
        out = thr_flash.make_patched(self.stock, self.manifest)
        self.assertEqual(out, self.q2t)
        self.assertEqual(sha(out), Q2T_SHA)
        self.assertEqual(thr_flash.make_original(out, self.manifest), self.stock)

    def test_the_unmodified_engine_admits_the_original_and_the_result_but_not_the_other_fix(self):
        path = REPO / "tools/vendor/valveoil-thr/scripts/flash_thr_firmware.py"
        spec = importlib.util.spec_from_file_location("engine_for_test", path)
        engine = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(path.parent))
        spec.loader.exec_module(engine)
        self.assertEqual(engine.admitted_image(self.stock, self.manifest), STOCK_SHA)
        self.assertEqual(engine.admitted_image(self.q2t, self.manifest), Q2T_SHA)
        fifo = (REAL_DIR / "THR_current_fifo_only.bin")
        if fifo.is_file():
            with self.assertRaises(Exception):
                engine.admitted_image(fifo.read_bytes(), self.manifest)


if __name__ == "__main__":
    unittest.main()
