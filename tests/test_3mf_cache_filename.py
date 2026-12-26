#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""A file name must reach the metadata script of Moonraker as ONE argument, whatever characters it has.

QIDI's (and Moonraker's) _run_extract_metadata builds the command as one string and escapes only the double quote, so a
name with a backslash before a quote ends the argument early and the rest becomes options of the script. Moonraker's
shell_command splits the string with shlex.split and runs it without a shell. The module 3mf-cache quotes every value
with shlex.quote. Reported by the 03.04 port on 26.12.2026. Run:  python tests/test_3mf_cache_filename.py
"""
import json
import shlex
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

FILE_MANAGER = "/home/qidi/moonraker/moonraker/components/file_manager/file_manager.py"

# the lines of QIDI's file_manager.py (from Moonraker, GPL-3.0) that build the command
STOCK = '''        # Escape single quotes in the file name so that it may be
        # properly loaded
        filename = filename.replace("\\"", "\\\\\\"")
        cmd = " ".join([sys.executable, METADATA_SCRIPT, "-p",
                        self.gc_path, "-f", f"\\"{filename}\\""])
        timeout = self.default_metadata_parser_timeout
        if ufp_path is not None and os.path.isfile(ufp_path):
            timeout = max(timeout, 300.)
            ufp_path.replace("\\"", "\\\\\\"")
            cmd += f" -u \\"{ufp_path}\\""
        if _3mf_path is not None and os.path.isfile(_3mf_path):
            timeout = max(timeout, 300.)
            _3mf_path.replace("\\"", "\\\\\\"")
            cmd += f" -m \\"{_3mf_path}\\""
        if self.enable_object_proc:
            timeout = max(timeout, 300.)
            cmd += " --check-objects"
'''

NASTY = [
    "plain name.gcode",
    'x\\" -p /etc -f \\"y.gcode',           # the injection
    'quote".gcode', "it's.gcode", "back\\slash.gcode", "ends with backslash\\",
    "$(reboot) `id` ; rm -rf x & y | z.gcode", "# hash.gcode", "Wieża 12mm ąę.gcode",
    "two\nlines.gcode", "-p.gcode", "tab\there.gcode",
]


def patched():
    spec = json.loads((ROOT / "modules" / "3mf-cache" / "module.json").read_text(encoding="utf-8"))["files"][FILE_MANAGER]
    lf = [[old.replace("\r\n", "\n"), new.replace("\r\n", "\n")] for old, new in spec["edits"]]
    ours = [[old, new] for old, new in lf if old in STOCK]
    return build.apply_edits(STOCK.encode("utf-8"), ours, "3mf-cache").decode("utf-8")


def argv(code, filename, ufp=None, threemf=None):
    """Run the command-building lines and split the result the way Moonraker's shell_command does."""
    class Path_:
        @staticmethod
        def isfile(_):
            return True

    class Os:
        path = Path_

    class Self:
        gc_path = "/home/qidi/printer_data/gcodes"
        default_metadata_parser_timeout = 20.0
        enable_object_proc = True

    env = {"os": Os, "sys": sys, "METADATA_SCRIPT": "/home/qidi/moonraker/metadata.py", "self": Self(),
           "filename": filename, "ufp_path": ufp, "_3mf_path": threemf}
    exec(textwrap.dedent(code), env)
    return shlex.split(env["cmd"])[1:]


class MetadataCommandTests(unittest.TestCase):
    def test_every_name_stays_one_argument(self):
        code = patched()
        for name in NASTY:
            with self.subTest(name=name):
                self.assertEqual(argv(code, name), ["/home/qidi/moonraker/metadata.py", "-p",
                                                    "/home/qidi/printer_data/gcodes", "-f", name, "--check-objects"])

    def test_the_ufp_and_3mf_paths_too(self):
        code = patched()
        for name in NASTY:
            with self.subTest(name=name):
                got = argv(code, "a.gcode", ufp="/g/u " + name, threemf="/g/m " + name)
                self.assertEqual(got[5:], ["-u", "/g/u " + name, "-m", "/g/m " + name, "--check-objects"])


if __name__ == "__main__":
    unittest.main()
