#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The vendored flashing engine against a pretend bootloader with failures (see thr_sim.py for what this proves).

Run:  python tests/test_thr_engine_sim.py
"""
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import thr_sim  # noqa: E402
from thr_sim import Clock, FakeBootloader, PROFILE, engine  # noqa: E402

sha = lambda b: hashlib.sha256(b).hexdigest()
SIZE = 5 * 1024 + 300                                  # 6 packets, the last one short
STOCK = bytes((i * 7 + 1) % 251 for i in range(SIZE))
PATCHED = STOCK[:100] + b"\x00\x01\x02" + STOCK[103:]
MANIFEST = {"thr": {"size": SIZE, "stock_sha256": sha(STOCK), "patched_sha256": sha(PATCHED)}}


def client(**faults):
    clock = Clock()
    dev = FakeBootloader(clock, **faults)
    return engine.Bootloader(dev, PROFILE, clock=clock, sleep=clock.sleep), dev


class PlainTransfer(unittest.TestCase):
    def test_normal_write_stores_the_image_once(self):
        c, dev = client()
        result = c.transfer(PATCHED, MANIFEST)
        self.assertTrue(result["transfer_acknowledged"])
        self.assertEqual(dev.image(), PATCHED)
        self.assertEqual((dev.erased, dev.starts, dev.ends), (1, 1, 1))

    def test_rejected_packet_is_sent_again(self):
        c, dev = client(nack={3: 1})
        c.transfer(PATCHED, MANIFEST)
        self.assertEqual(dev.image(), PATCHED)
        self.assertEqual(dev.erased, 1)

    def test_lost_answer_for_a_middle_packet_is_repeated_safely(self):
        c, dev = client(lose_reply={3: 1})
        c.transfer(PATCHED, MANIFEST)
        self.assertEqual(dev.image(), PATCHED)

    def test_device_going_silent_is_an_error_not_a_hang_and_not_a_second_erase(self):
        c, dev = client(dead_at=3)
        with self.assertRaises(TimeoutError):
            c.transfer(PATCHED, MANIFEST)
        self.assertEqual(dev.erased, 1)

    def test_lost_start_answer_is_never_repeated(self):
        c, dev = client(no_start_ack=True)
        with self.assertRaises(TimeoutError):
            c.transfer(PATCHED, MANIFEST)
        self.assertEqual((dev.erased, dev.starts), (1, 1))
        self.assertEqual(dev.packets, [])

    def test_unknown_bootloader_identity_sends_nothing_that_erases(self):
        c, dev = client(wrong_identity=True)
        with self.assertRaises(ValueError):
            c.transfer(PATCHED, MANIFEST)
        self.assertEqual((dev.erased, dev.starts), (0, 0))

    def test_unknown_image_is_refused_before_anything_is_sent(self):
        c, dev = client()
        with self.assertRaises(ValueError):
            c.transfer(PATCHED[:-1] + b"\x99", MANIFEST)
        self.assertEqual((dev.erased, dev.starts, dev.packets), (0, 0, []))

    def test_unconfirmed_end_is_reported_as_unverified(self):
        c, dev = client(no_end_ack=True)
        with self.assertRaises(TimeoutError):
            c.transfer(PATCHED, MANIFEST)
        self.assertEqual(dev.image(), PATCHED)


class RecoveringTransfer(unittest.TestCase):
    def test_normal_write_does_not_fall_back(self):
        c, dev = client()
        result = c.transfer_recovering(PATCHED, STOCK, MANIFEST)
        self.assertTrue(result["transfer_acknowledged"])
        self.assertFalse(result["fell_back"])
        self.assertEqual(dev.image(), PATCHED)

    def test_board_reset_in_the_middle_puts_the_stock_firmware_back(self):
        c, dev = client(reset_at=3)
        result = c.transfer_recovering(PATCHED, STOCK, MANIFEST)
        self.assertTrue(result["fell_back"])
        self.assertEqual(dev.image(), STOCK)
        self.assertEqual(result["application_sha256"], sha(STOCK))

    def test_device_dead_for_good_ends_in_recovery_failed_not_in_a_hang(self):
        c, dev = client(dead_at=3)
        with self.assertRaises(engine.RecoveryFailed):
            c.transfer_recovering(PATCHED, STOCK, MANIFEST)

    def test_fallback_must_be_the_stock_image(self):
        c, dev = client()
        with self.assertRaises(ValueError):
            c.transfer_recovering(PATCHED, PATCHED, MANIFEST)
        self.assertEqual(dev.erased, 0)

    def test_first_bootloader_has_no_recovery(self):
        clock = Clock()
        dev = FakeBootloader(clock, profile=thr_sim.boots.FIRST)
        c = engine.Bootloader(dev, thr_sim.boots.FIRST, clock=clock, sleep=clock.sleep)
        with self.assertRaises(ValueError):
            c.transfer_recovering(PATCHED, STOCK, MANIFEST)
        self.assertEqual(dev.erased, 0)

    def test_unconfirmed_end_is_not_a_failure_but_says_so(self):
        c, dev = client(no_end_ack=True)
        result = c.transfer_recovering(PATCHED, STOCK, MANIFEST)
        self.assertFalse(result["transfer_acknowledged"])
        self.assertFalse(result["fell_back"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
