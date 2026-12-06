#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""No console message of ours may contain a word the AI service of QIDI reacts to.  Run:  python tests/test_console_words.py

The AI service (algo_app, src/moonraker_subscribe.py) reads every `notify_gcode_response` of Moonraker as text, but tests
it with `key in text` (a substring) and, when a key is in it, reads `text[key]` as if it were a dictionary: "string
indices must be integers", the connection to Moonraker is dropped and comes back after about 5 s. The keys are the seven
words below. Seen on 6.12.2026 in the log of the AI service at every foreign-object check: "the toolhead is at ..."."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

WORDS = ("print_stats", "virtual_sdcard", "gcode_move", "display_status", "motion_report", "toolhead", "save_variables")
SAYS = re.compile(r"(respond_info|respond_raw|RESPOND|M118|M117|echo)\b")


def added_lines(module):
    """Lines of ours: what edits add, and the files of our own."""
    for path, spec in module.get("files", {}).items():
        for old, new in spec.get("edits", []):
            had = set(old.splitlines())
            for line in new.splitlines():
                if line not in had:
                    yield path, line
        if "source" in spec and not spec.get("byte_edits"):
            text = (module["_dir"] / spec["source"]).read_bytes()
            if b"\0" not in text:
                for line in text.decode("utf-8", "replace").splitlines():
                    yield path, line


class ConsoleWords(unittest.TestCase):
    def test_no_message_of_ours_contains_a_word_the_ai_service_reacts_to(self):
        found = []
        for module in build.load_modules():
            for path, line in added_lines(module):
                if SAYS.search(line) and any(w in line for w in WORDS):
                    found.append("%s %s: %s" % (module["id"], path.rsplit("/", 1)[-1], line.strip()[:110]))
        self.assertEqual(found, [], "reword these (the AI service of QIDI drops its connection to Moonraker)")


if __name__ == "__main__":
    unittest.main()
