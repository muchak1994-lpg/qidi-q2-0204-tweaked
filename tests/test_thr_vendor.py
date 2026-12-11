#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The vendored Valve Oil flashing engine is byte for byte the version we reviewed (commit ffb3029).

Anybody who changes these files must read the engine again and renew the sums here and in SOURCE.txt on purpose.

Run:  python tests/test_thr_vendor.py
"""
import hashlib
import unittest
from pathlib import Path

VENDOR = Path(__file__).resolve().parent.parent / "tools" / "vendor" / "valveoil-thr"
SUMS = {
    "scripts/flash_thr_firmware.py": "b68e3032bd22cb441f01648ec20dcfc8fe58cd822f9ae7cb81cca5679d9c6f0b",
    "scripts/thr_bootloaders.py": "1169da4cc843d6bf67fa0d11ed8a46d4b0d7f69095ea8d46f007141ab0923918",
    "firmware/max4-thr-lis2dw-fifo-v1.json": "8619820de91730a37be0e67dd66d38b2671c01b1b7508a032c5ec11f417cd5e1",
}


class VendorTest(unittest.TestCase):
    def test_engine_files_are_unchanged(self):
        for name, want in SUMS.items():
            self.assertEqual(hashlib.sha256((VENDOR / name).read_bytes()).hexdigest(), want, name)

    def test_licence_and_source_are_with_the_code(self):
        self.assertIn("GNU GENERAL PUBLIC LICENSE", (VENDOR / "LICENSE").read_text(encoding="utf-8"))
        source = (VENDOR / "SOURCE.txt").read_text(encoding="utf-8")
        self.assertIn("ffb302997910b0a02ac8a18b6e23274109d208f2", source)
        for want in SUMS.values():
            self.assertIn(want, source)

    def test_no_carriage_returns_in_the_engine(self):
        # it runs on the printer; a checkout that turned LF into CRLF would also change the sums above
        for name in SUMS:
            self.assertNotIn(bytes([13]), (VENDOR / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
