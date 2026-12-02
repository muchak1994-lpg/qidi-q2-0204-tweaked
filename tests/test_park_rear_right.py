"""park-rear-right: where the head goes. The module edits QIDI's macro file; here on the lines as QIDI 02.04 has them."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import install  # noqa: E402

MOD = json.loads((ROOT / "modules/park-rear-right/module.json").read_text(encoding="utf-8"))
CFG = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
SPEC = MOD["files"][CFG]

BOX = ("    {% if printer.save_variables.variables.box_count >= 1 and printer[\"box_extras\"] and "
       "printer.save_variables.variables.enable_box == 1 %}\n")
QIDI = ("[gcode_macro CLEAR_NOZZLE]\ngcode:\n"
        "    M400\n    M118 Nozzle cleared\n    G1 Z30 F900\n    G1 Y10 F18000\n    G1 X260 F18000\n    M106 S0\n"
        "\n[gcode_macro PRINT_START]\ngcode:\n"
        "    G0 Z50 F600\n    G0 X260 Y5  F30000\n" + BOX +
        "        {% endif %}\n        G1  X265 Y5 F7800\n    {% endif %}\n").encode("utf-8")


def apply(data, edits):
    return build.apply_edits(data, edits, "park-rear-right", any_eol=True)


def clear_nozzle(data):
    text = data.decode("utf-8")
    return text[:text.index("[gcode_macro PRINT_START]")]


def moves(macro):
    return [line.split("#")[0].split() for line in macro.splitlines() if line.strip().startswith(("G0 ", "G1 "))]


class DetourBeforeTheCutTest(unittest.TestCase):
    def test_after_the_wipe_the_head_goes_to_the_front_and_stays_on_this_side_of_the_cutter_move(self):
        macro = clear_nozzle(apply(QIDI, SPEC["edits"]))
        self.assertEqual(moves(macro), [["G1", "Z30", "F900"], ["G1", "Y10", "F18000"]])
        self.assertIn("M106 S0", macro)

    def test_only_the_move_to_the_right_is_gone(self):
        before, after = moves(clear_nozzle(QIDI)), moves(clear_nozzle(apply(QIDI, SPEC["edits"])))
        self.assertEqual([m for m in before if m not in after], [["G1", "X260", "F18000"]])


class EarlierVersionsTest(unittest.TestCase):
    def test_a_printer_with_an_earlier_version_gets_back_to_qidis_lines_and_then_the_new_ones(self):
        self.assertTrue(SPEC["previous"])
        for earlier in SPEC["previous"]:
            on_printer = apply(QIDI, earlier)
            self.assertNotEqual(on_printer, QIDI)
            back = install.strip_config_edits(on_printer, [MOD], CFG)
            self.assertEqual(back, QIDI)
            self.assertEqual(apply(back, SPEC["edits"]), apply(QIDI, SPEC["edits"]))

    def test_the_current_version_is_taken_out_completely(self):
        self.assertEqual(install.strip_config_edits(apply(QIDI, SPEC["edits"]), [MOD], CFG), QIDI)


if __name__ == "__main__":
    unittest.main()
