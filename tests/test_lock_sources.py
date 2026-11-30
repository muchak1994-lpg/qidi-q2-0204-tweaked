#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""A module changed but the installer's sums (modules/LOCK.json) were not renewed: caught here, without any firmware.

`python tools/build.py --update-lock` writes modules/LOCK.json and modules/LOCK-sources.json (a sum of the sources of every
module). This test recomputes the second one; when it differs, someone changed a module and forgot the command.
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("q2_build", ROOT / "tools" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class LockSourcesTest(unittest.TestCase):
    def test_the_sums_of_the_installer_were_renewed_after_the_last_change_of_a_module(self):
        recorded = json.loads((ROOT / "modules" / "LOCK-sources.json").read_text(encoding="utf-8"))
        now = build.source_digests()
        changed = sorted(m for m in now if recorded.get(m) != now[m])
        gone = sorted(set(recorded) - set(now))
        self.assertEqual(changed + gone, [], "modules changed after the last 'python tools/build.py --update-lock': %s" % (changed + gone))


if __name__ == "__main__":
    unittest.main()
