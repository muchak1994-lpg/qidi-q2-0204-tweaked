#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 03.02 Tweaked) - with Claude (Anthropic)
"""klipper-ram-lock: the extra locks once, never raises, reports the reason when it cannot; the module is only new files.
Run:  python tests/test_klipper_ram_lock.py
"""
import importlib.util
import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MOD = REPO / "modules" / "klipper-ram-lock"


def load_extra():
    spec = importlib.util.spec_from_file_location("q2_klipper_mlock_t", MOD / "files" / "q2_klipper_mlock.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeLibc:
    def __init__(self, result=0):
        self.result, self.calls = result, []

    def mlockall(self, flags):
        self.calls.append(flags)
        return self.result


class RamLockTest(unittest.TestCase):
    def test_flags_and_once(self):
        m = load_extra()
        libc = FakeLibc()
        st = m.lock_memory(libc)
        self.assertEqual(libc.calls, [1 | 2 | 4])           # CURRENT | FUTURE | ONFAULT
        self.assertTrue(st["locked"])
        self.assertEqual(st["error"], "")
        m.lock_memory(libc)                                   # Klipper RESTART keeps the module: no second call
        self.assertEqual(len(libc.calls), 1)

    def test_failure_is_reported_not_raised(self):
        m = load_extra()
        st = m.lock_memory(FakeLibc(result=-1))
        self.assertFalse(st["locked"])
        self.assertIn("mlockall failed", st["error"])

    def test_missing_symbol_does_not_raise(self):
        m = load_extra()

        class NoSymbol:
            def __getattr__(self, name):
                raise AttributeError(name)
        st = m.lock_memory(NoSymbol())
        self.assertFalse(st["locked"])
        self.assertIn("not available", st["error"])

    def test_status_shape(self):
        m = load_extra()
        m.lock_memory(FakeLibc())
        s = m.Q2KlipperMlock(None).get_status()
        self.assertEqual(set(s), {"locked", "error", "vm_lck_kb"})

    def test_module_only_new_files(self):
        d = json.loads((MOD / "module.json").read_text(encoding="utf-8"))
        for path, spec in d["files"].items():
            self.assertIn("source", spec)
            self.assertNotIn("edits", spec)
            self.assertTrue((MOD / spec["source"]).is_file())
        self.assertIn("/etc/systemd/system/klipper.service.d/q2-klipper-mlock.conf", d["files"])
        self.assertEqual(d["actions"], [["systemctl", "daemon-reload"]])
        self.assertEqual(d["restart"], ["klipper"])
        # the drop-in must not touch the OOM scores of the algo-app-oom-priority module
        self.assertNotIn("OOMScoreAdjust", (MOD / "files" / "q2-klipper-mlock.conf").read_text(encoding="utf-8"))
        self.assertIn("LimitMEMLOCK=infinity", (MOD / "files" / "q2-klipper-mlock.conf").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
