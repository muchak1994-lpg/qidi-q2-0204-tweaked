#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""screen-spaghetti-switch: the byte edits of the second switch on the Control page fit together. No QIDI file needed."""
import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = json.loads((ROOT / "modules" / "screen-spaghetti-switch" / "module.json").read_text(encoding="utf-8"))
EDITS = {o: (bytes.fromhex(a), bytes.fromhex(b)) for o, a, b in MOD["files"]["/home/qidi/QIDI_Client/bin/qidiclient"]["byte_edits"]}
CODE_F, CODE_V = 0x5642000, 0x8102000
SOURCE = ROOT / "devtools" / "screen-spaghetti-switch"


def target(offset):
    word = struct.unpack("<I", EDITS[offset][1])[0]
    assert word >> 26 == 0x25, "not a bl"
    imm = word & 0x3ffffff
    imm -= (1 << 26) if imm >> 25 else 0
    return offset + 0x400000 + 4 * imm


class ScreenSpaghetti(unittest.TestCase):
    def test_three_calls_go_into_our_code(self):
        code = EDITS[CODE_F][1]
        for offset in (0xf724c, 0x2aeb5c, 0x209ed4):
            self.assertTrue(CODE_V <= target(offset) < CODE_V + len(code), hex(offset))

    def test_code_goes_into_free_space_and_the_segments_cover_it(self):
        old, new = EDITS[CODE_F]
        self.assertEqual(old, bytes(len(new)))
        self.assertLessEqual(len(new), 0x3000)
        for offset in (0x567c738 + 32, 0x567c738 + 40):
            self.assertEqual(struct.unpack("<Q", EDITS[offset][1])[0], 0x5000)
        self.assertEqual(struct.unpack("<Q", EDITS[0x567c770 + 40][1])[0], 0x2000)

    def test_subscribed_name_and_command_are_the_agreed_ones(self):
        self.assertEqual(EDITS[0x5462178], (b"neopixel RGB", b"q2_spaghetti"))
        for text in (b"q2_spaghetti", b"available", b"TWEAKED_SPAGHETTI VALUE=1", b"TWEAKED_SPAGHETTI VALUE=0", b"Spaghetti"):
            self.assertIn(text, EDITS[CODE_F][1])

    def test_does_not_overlap_the_light_patches(self):
        other = json.loads((ROOT / "modules" / "dark-mode-light" / "module.json").read_text(encoding="utf-8"))
        for offset, old, _ in other["files"]["/home/qidi/QIDI_Client/bin/qidiclient"]["byte_edits"]:
            for mine, (a, _) in EDITS.items():
                self.assertTrue(offset + len(old) // 2 <= mine or mine + len(a) <= offset)

    def test_the_third_replaces_the_mute_question_of_the_spaghetti_window_only(self):
        old = struct.unpack("<I", EDITS[0x209ed4][0])[0]
        imm = (old & 0x3ffffff) - ((1 << 26) if old & 0x2000000 else 0)
        self.assertEqual(0x609ed4 + 4 * imm, 0x68c890)                      # QIDI's "did the user mute it?"
        self.assertNotIn(0x209dd4, EDITS)                                    # the foreign object window asks as before
        self.assertIn(b"qdc_ai_error_code", EDITS[CODE_F][1])

    def test_does_not_overlap_the_rearm_patch(self):
        other = json.loads((ROOT / "modules" / "ai-spaghetti-rearm" / "module.json").read_text(encoding="utf-8"))
        for offset, old, _ in other["files"]["/home/qidi/QIDI_Client/bin/qidiclient"]["byte_edits"]:
            for mine, (a, _) in EDITS.items():
                self.assertTrue(offset + len(old) // 2 <= mine or mine + len(a) <= offset)

    def test_source_is_here(self):
        for name in ("cave.c", "stub.S", "build_cave.py"):
            self.assertTrue((SOURCE / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
