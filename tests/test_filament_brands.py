# SPDX-License-Identifier: GPL-3.0-only
"""filament-brands (02.04): makers are only appended, so the numbers saved on a printer keep their meaning."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import filament_brands  # noqa: E402
import install  # noqa: E402

SPEC = json.loads((ROOT / "modules" / "filament-brands" / "module.json").read_text(encoding="utf-8"))
PATH = filament_brands.PATH
STOCK = ("[fila1]\nfilament                       = PLA Rapido\n\n[vendor_list]\n"
         + filament_brands.line(0, "Generic") + filament_brands.line(1, "QIDI")).encode()


class FilamentBrands(unittest.TestCase):
    def patched(self):
        return build.apply_edits(STOCK, SPEC["files"][PATH]["edits"], "test", any_eol=True)

    def test_appends_only(self):
        out = self.patched()
        self.assertTrue(out.startswith(STOCK))
        rows = re.findall(r"^(\d+)\s*= (\S+)$", out.decode().split("[vendor_list]\n")[1], re.M)
        self.assertEqual([int(n) for n, _ in rows], list(range(len(rows))))
        self.assertEqual([name for _, name in rows], ["Generic", "QIDI"] + filament_brands.BRANDS)

    def test_order_is_frozen(self):
        # vendor_slotN on the printer is a number: these must keep it for ever
        self.assertEqual(filament_brands.BRANDS[:14],
                         ["Bambu", "eSUN", "SUNLU", "Polymaker", "Elegoo", "JAYO", "3D-Fuel", "Overture", "HATCHBOX",
                          "Prusament", "Fiberlogy", "DevilDesign", "Spectrum", "Rosa3D"])

    def test_names_are_one_word(self):
        for name in filament_brands.BRANDS:
            self.assertNotIn(" ", name)

    def test_can_be_taken_out_again(self):
        self.assertEqual(install.strip_config_edits(self.patched(), [dict(SPEC)], PATH), STOCK)

    def test_users_own_materials_survive(self):
        mine = STOCK.replace(b"PLA Rapido", b"My own PLA")
        out = build.apply_edits(mine, SPEC["files"][PATH]["edits"], "test", any_eol=True)
        self.assertTrue(out.startswith(mine))


if __name__ == "__main__":
    unittest.main()
