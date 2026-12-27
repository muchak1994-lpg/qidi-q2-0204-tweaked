#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""save-config-mesh-flag: after SAVE_CONFIG_QD the saved bed mesh no longer counts as unsaved (27.12.2026).

Reported by jeanger (F05). Runs the real PrinterConfig on temporary printer.cfg files, with the module alone and
together with save-config-guard, which edits the same file (needs the unpacked stock tree in work/stock).
"""
import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_save_config_guard import FILE, GOOD, BAD, ROOT, STOCK, CommandError, Printer, State

ALONE = ("save-config-mesh-flag",)
BOTH = ("save-config-guard", "save-config-mesh-flag")     # module order: 133, 134


def source(modules):
    text = STOCK.read_bytes().decode("utf-8")
    for module in modules:
        spec = json.loads((ROOT / "modules" / module / "module.json").read_text(encoding="utf-8"))["files"][FILE]
        for old, new in spec["edits"]:
            assert text.count(old) == 1, old
            text = text.replace(old, new)
    return text


class MeshFlagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not STOCK.is_file():
            raise unittest.SkipTest("stock configfile.py is not unpacked on this computer")

    def save(self, modules, changes, content=GOOD, command="cmd_SAVE_CONFIG_QD", broken_disk=False):
        """Set the changes as a calibration would, save; returns (still marked, marked sections, file text, error)."""
        ns = {"__name__": "configfile"}
        exec(compile(source(modules), "configfile.py", "exec"), ns)
        with tempfile.TemporaryDirectory() as folder:
            cfg = Path(folder) / "printer.cfg"
            cfg.write_bytes(content.encode())
            printer = Printer(cfg, State())
            config = ns["PrinterConfig"](printer)
            config.autosave = config._build_config_wrapper("", str(cfg))
            for section in changes:
                config.set(section, "version", "1")
            raised = None
            with mock.patch.object(os, "rename", side_effect=OSError("disk")) if broken_disk else contextlib.nullcontext():
                try:
                    getattr(config, command)(printer.gcode)
                except CommandError as e:
                    raised = e
            return config.save_config_pending, sorted(config.status_save_pending), cfg.read_text(), raised

    def test_stock_keeps_the_mark_after_saving(self):
        marked, sections, text, _ = self.save((), ["bed_mesh kamp"])
        self.assertIn("[bed_mesh kamp]", text)
        self.assertTrue(marked)
        self.assertEqual(sections, ["bed_mesh kamp"])

    def test_the_saved_mesh_is_no_longer_marked(self):
        for modules in (ALONE, BOTH):
            with self.subTest(modules):
                marked, sections, text, raised = self.save(modules, ["bed_mesh kamp", "bed_mesh default"])
                self.assertIsNone(raised)
                self.assertIn("#*# [bed_mesh kamp]", text)
                self.assertFalse(marked)
                self.assertEqual(sections, [])

    def test_other_changes_keep_the_button(self):
        marked, sections, text, _ = self.save(BOTH, ["bed_mesh kamp", "extruder"])
        self.assertIn("[bed_mesh kamp]", text)
        self.assertTrue(marked)
        self.assertEqual(sections, ["extruder"])

    def test_nothing_is_unmarked_when_nothing_was_written(self):
        for why, options in (("write failed", {"broken_disk": True}),
                             ("refused", {"content": BAD["a line without the space"]})):
            with self.subTest(why):
                marked, sections, _, _ = self.save(BOTH, ["bed_mesh kamp"], **options)
                self.assertTrue(marked)
                self.assertEqual(sections, ["bed_mesh kamp"])

    def test_save_config_with_restart_is_not_touched(self):
        for modules in ((), BOTH):
            with self.subTest(modules):
                marked, sections, _, _ = self.save(modules, ["bed_mesh kamp"], command="cmd_SAVE_CONFIG")
                self.assertTrue(marked)     # the restart clears it, as in stock


if __name__ == "__main__":
    unittest.main()
