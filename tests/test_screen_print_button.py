#!/usr/bin/env python3
"""screen-gcode-print-button: one instruction of the screen program, checked without the firmware (stdlib only).

The empty-list branch of QIDI's "Match filament" page returned without touching the Print button. The module replaces the
first instruction of that branch's own cleanup with a jump to the end of the same function, which applies QIDI's button rule.
"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build  # noqa: E402

CLIENT = "/home/qidi/QIDI_Client/bin/qidiclient"
MODULE = "screen-gcode-print-button"
LOAD = 0x400000            # virtual address = file offset + LOAD
SITE = 0x4d27ec            # first instruction of the empty branch's own cleanup
RULE = 0x4d1b70            # end of the same function: button rule, same cleanup, return


class PrintButtonModuleTests(unittest.TestCase):
    def setUp(self):
        self.modules = {m["id"]: m for m in build.load_modules()}
        self.assertIn(MODULE, self.modules)
        self.module = self.modules[MODULE]

    def edit(self):
        self.assertEqual(list(self.module["files"]), [CLIENT])
        (edit,) = self.module["files"][CLIENT]["byte_edits"]
        return edit

    def test_it_is_one_instruction_at_the_known_place(self):
        offset, old, new = self.edit()
        self.assertEqual(offset, SITE - LOAD)
        self.assertEqual((len(old), len(new)), (8, 8))
        self.assertEqual(bytes.fromhex(old), struct.pack("<I", 0xa95153f3))      # ldp x19, x20, [sp, #0x110]

    def test_the_new_instruction_jumps_to_the_button_rule(self):
        word, = struct.unpack("<I", bytes.fromhex(self.edit()[2]))
        self.assertEqual(word >> 26, 0b000101)                                    # an unconditional branch, no link
        imm = word & 0x3FFFFFF
        imm -= (imm >> 25) << 26
        self.assertEqual(SITE + 4 * imm, RULE)

    def test_no_other_module_touches_these_bytes(self):
        offset = self.edit()[0]
        others = [m["id"] for m in self.modules.values() if m["id"] != MODULE
                  for o, old, _ in m.get("files", {}).get(CLIENT, {}).get("byte_edits", [])
                  if o < offset + 4 and offset < o + len(old) // 2]
        self.assertEqual(others, [])

    def test_the_screen_program_is_restarted_and_the_module_is_on_by_default(self):
        self.assertEqual(self.module["restart"], ["qidi-client"])
        self.assertTrue(self.module.get("default", True))


if __name__ == "__main__":
    unittest.main()
