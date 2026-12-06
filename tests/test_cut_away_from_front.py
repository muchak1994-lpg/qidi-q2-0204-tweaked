"""cut-away-from-front: after the cutter the head must not stay at the front wall (the next homing hit it at once).
The module edits QIDI's macro file; here on the lines of CUT_FILAMENT_1 as QIDI 02.04 has them (they end in CRLF)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import install  # noqa: E402

MOD = json.loads((ROOT / "modules/cut-away-from-front/module.json").read_text(encoding="utf-8"))
CFG = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
SPEC = MOD["files"][CFG]

QIDI = ("[gcode_macro CUT_FILAMENT_1]\ngcode:\n"
        "    {% if \"xy\" not in printer.toolhead.homed_axes %}\n        G28 X Y\n    {% endif %}\n"
        "    M204 S10000\n"
        "    {% if (printer.gcode_move.position.x) < 15 %}\n        G1 X15 F9000\n        G1 Y0.5 F9000\n    {% endif %}\n"
        "    G1 Y0.5 F15000\n    G1 X15 F15000\n    G1 X-0.5 F5000\n    G4 P1000\n    G1 X1 F1000\n"
        "    G1 X-0.5 F5000\n    G4 P1000\n    G1 X1 F1000\n    G4 P1000\n    G1 X15 F3000\n"
        "\n[gcode_macro M603]\ndescription: filament unlode\ngcode:\n    G92 E0\n").replace("\n", "\r\n").encode("utf-8")


def apply(data, edits=None):
    return build.apply_edits(data, edits or SPEC["edits"], "cut-away-from-front", any_eol=True)


def cut_macro(data):
    text = data.decode("utf-8").replace("\r\n", "\n")
    return text[:text.index("[gcode_macro M603]")]


def last_move(macro):
    moves = [line.split("#")[0].split() for line in macro.splitlines() if line.strip().startswith(("G0 ", "G1 "))]
    return moves[-1]


class AwayFromTheFrontTest(unittest.TestCase):
    def test_the_cutter_move_ends_with_the_head_well_away_from_the_front_wall(self):
        macro = cut_macro(apply(QIDI))
        self.assertEqual(last_move(cut_macro(QIDI)), ["G1", "X15", "F3000"])  # QIDI: left at the wall
        move = last_move(macro)
        self.assertEqual(move[:2], ["G1", "Y35"])
        self.assertLessEqual(float(move[2][1:]), 15000)  # not faster than the cutter's own moves

    def test_the_cutting_itself_is_untouched(self):
        before, after = cut_macro(QIDI).splitlines(), cut_macro(apply(QIDI)).splitlines()
        self.assertEqual([l for l in after if "q2-cut-away" not in l], before)

    def test_nothing_after_the_macro_changes(self):
        self.assertEqual(apply(QIDI)[apply(QIDI).index(b"[gcode_macro M603]"):], QIDI[QIDI.index(b"[gcode_macro M603]"):])

    def test_the_module_is_taken_out_completely(self):
        self.assertEqual(install.strip_config_edits(apply(QIDI), [MOD], CFG), QIDI)

    def test_a_printer_with_the_first_version_gets_back_to_qidis_lines_and_then_the_new_one(self):
        """The first version (50 mm) was tried on a printer: it gets back to QIDI's lines and then the new ones."""
        self.assertTrue(SPEC["previous"])
        for earlier in SPEC["previous"]:
            on_printer = apply(QIDI, earlier)
            self.assertNotEqual(on_printer, QIDI)
            self.assertEqual(install.strip_config_edits(on_printer, [MOD], CFG), QIDI)
            self.assertEqual(apply(install.strip_config_edits(on_printer, [MOD], CFG)), apply(QIDI))

    def test_a_printer_without_the_stock_lines_is_refused_not_guessed(self):
        with self.assertRaises(build.BuildError):
            apply(QIDI.replace(b"G1 X15 F3000", b"G1 X16 F3000"))


if __name__ == "__main__":
    unittest.main()
