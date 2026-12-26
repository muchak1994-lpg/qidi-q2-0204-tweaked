#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""A file name dragged in Fluidd's file list is shown as text, never read as HTML.

Fluidd (up to 1.38.1) builds the drag image with `innerHTML = ... item.name`, so a name like `<img src=x onerror=...>`
runs script in the page. The module fluidd-fixes uses textContent. Run:  python tests/test_fluidd_drag_name.py
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

BUNDLE = "/home/mks/fluidd/assets/index-DlFvHGAh.js"
STOCK = ('this.ghost.classList.add(this.$vuetify.theme.dark?"theme--dark":"theme--light"),this.ghost.innerHTML=n.length>1?'
         'this.$tc("app.file_system.tooltip.items_count",n.length):t.name,document.body.appendChild(this.ghost),')


class DragNameTests(unittest.TestCase):
    def test_the_name_is_set_as_text(self):
        files = json.loads((ROOT / "modules" / "fluidd-fixes" / "module.json").read_text(encoding="utf-8"))["files"]
        spec = [s for p, s in files.items() if p.endswith("/assets/index-DlFvHGAh.js")][0]
        ours = [[old, new] for old, new in spec["edits"] if old in STOCK]
        got = build.apply_edits(STOCK.encode("utf-8"), ours, "fluidd-fixes").decode("utf-8")
        self.assertNotIn("innerHTML", got)
        self.assertIn('this.ghost.textContent=n.length>1?', got)


if __name__ == "__main__":
    unittest.main()
