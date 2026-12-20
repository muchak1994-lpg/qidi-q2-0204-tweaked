#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Every G-code line the modules send must reach Klipper whole.

QIDI's Klipper cuts text in two places. Its configuration reader cuts a line at every "#" (also inside quotes) and at a
";" that follows a space. A command with parameters (RESPOND, SET_PIN, a macro ...) is then cut at the first "#", "*"
or ";", also inside quotes: the quote stays open, Klipper answers "Malformed command" and the macro stops there. A ";"
in a message did this to the update's Install button (found on the printer, 29.11.2026).

The reading rules below are copied from QIDI 01.01.02.04: klippy/configfile.py (_parse_config, _build_config_wrapper)
and klippy/gcode.py (_process_commands, extended_r, _get_extended_params, get_raw_command_parameters).

Run:  python tests/test_gcode_lines.py
"""
import configparser
import importlib.util
import io
import json
import re
import shlex
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

ARGS_R = re.compile('([A-Z_]+|[A-Z*/])')  # klippy/gcode.py
EXTENDED_R = re.compile(r'^\s*(?:N[0-9]+\s*)?(?P<cmd>[a-zA-Z_][a-zA-Z0-9_]+)(?:\s+|$)'
                        r'(?P<args>[^#*;]*?)\s*(?:[#*;].*)?$')  # klippy/gcode.py
JINJA_STATEMENT = re.compile(r"\{%.*?%\}|\{#.*?#\}")
JINJA_VALUE = re.compile(r"\{[^{}]*\}")


def config_parser():
    return configparser.RawConfigParser(strict=False, inline_comment_prefixes=(";", "#"))


def without_hash_comments(text):
    """configfile.py, _parse_config: every line is cut at its first "#"."""
    return "\n".join(line.split("#", 1)[0] for line in text.split("\n"))


def config_reads(line):
    """One indented line of a "gcode:" option, as the configuration reader hands it to Klipper."""
    cp = config_parser()
    cp.read_string("[macro]\ngcode: x\n    %s\n" % without_hash_comments(line).strip())
    return cp.get("macro", "gcode")[2:]


def klipper_reads(line):
    """(command, {parameter: value}) as QIDI's Klipper reads one G-code line; for M117 and M118 the value is the message.
    ValueError where Klipper answers "Malformed command"."""
    full = line.strip()
    parts = ARGS_R.split(full.split(";", 1)[0].upper())
    command = ""
    if len(parts) >= 3 and parts[1] != "N":
        command = parts[1] + parts[2].strip()
    elif len(parts) >= 5 and parts[1] == "N":
        command = parts[3] + parts[4].strip()
    if command in ("M117", "M118"):  # the message is the rest of the whole line
        rest = full[full.upper().find(command) + len(command):]
        return command, {"MSG": rest[1:] if rest.startswith(" ") else rest}
    if re.match(r"[A-Z][0-9]", command):  # a traditional G-code such as G1: no quoted text
        return command, {}
    match = EXTENDED_R.match(full)
    if match is None:
        raise ValueError("Malformed command: %s" % full)
    pairs = [item.split("=", 1) for item in shlex.split(match.group("args"))]  # an open quote raises here
    if any(len(pair) != 2 for pair in pairs):
        raise ValueError("Malformed command: %s" % full)
    return command, {key.upper(): value for key, value in pairs}


def cut_by_klipper(line):
    """Why Klipper would not read this line of a macro as it is written, or None."""
    text = line.strip()
    if not text or text[0] in "#;":
        return None  # a comment line
    loaded = config_reads(line)
    if re.match(r"(?i)M11[78]\b", text) and loaded != text:
        return "the message is cut, only this is left: %s" % loaded
    if '"' not in text and "'" not in text:
        return None  # only text in quotes (and messages) can lose a part without an error
    if loaded.count("{") != loaded.count("}") and text.count("{") == text.count("}"):
        return "a { } expression is cut, only this is left: %s" % loaded
    gcode = JINJA_STATEMENT.sub("", loaded).strip()
    if not JINJA_VALUE.sub("", gcode).strip():
        return None  # nothing but { } calls such as action_raise_error: no G-code line of their own
    try:
        klipper_reads(JINJA_VALUE.sub("1", gcode))
    except ValueError:
        return "Klipper answers 'Malformed command' to: %s" % loaded
    return None


def lines_of_whole_files():
    """(where, line) for every line of every "...gcode" option in the modules' .cfg files."""
    for path in sorted((ROOT / "modules").rglob("*.cfg")):
        name, inside = path.relative_to(ROOT).as_posix(), False
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line[:1] not in (" ", "\t", "#", ";", ""):  # a section or an option name starts at the margin
                option = re.match(r"[A-Za-z0-9_]*gcode\s*[:=](.*)$", line)
                inside = option is not None
                if inside and option.group(1).strip():
                    yield "%s:%d" % (name, number), "    " + option.group(1)
            elif inside:
                yield "%s:%d" % (name, number), line


def lines_added_to_config_files():
    """(where, line) for the macro lines the modules write into configuration files that are already on the printer."""
    for module in sorted((ROOT / "modules").glob("*/module.json")):
        spec = json.loads(module.read_text(encoding="utf-8"))
        for path, item in spec.get("files", {}).items():
            if not path.endswith(".cfg"):
                continue
            for old, new in item.get("edits", []):
                kept = Counter(line.strip() for line in old.split("\n"))
                for line in new.split("\n"):
                    if kept[line.strip()] > 0:
                        kept[line.strip()] -= 1
                    elif line[:1] in (" ", "\t"):  # a line of a macro
                        yield "%s -> %s" % (spec["id"], path.rsplit("/", 1)[1]), line


def load_module_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class KlipperReadingTest(unittest.TestCase):
    """The rules above, on examples checked against QIDI 02.04's klippy/gcode.py on 29.11.2026."""

    def test_the_line_that_stopped_the_install_button(self):
        with self.assertRaises(ValueError):
            klipper_reads('RESPOND MSG="in place; this takes a few minutes."')

    def test_what_the_configuration_reader_cuts(self):
        self.assertEqual(config_reads('    RESPOND MSG="spool #2"'), 'RESPOND MSG="spool')
        self.assertEqual(config_reads('    RESPOND MSG="a ; b"'), 'RESPOND MSG="a')
        self.assertEqual(config_reads("    M118 this mark; its homings"), "M118 this mark; its homings")

    def test_a_message_command_keeps_a_semicolon(self):
        self.assertEqual(klipper_reads("M118 this mark; its homings"), ("M118", {"MSG": "this mark; its homings"}))

    def test_the_check_finds_every_kind_of_cut(self):
        for line in ('    RESPOND MSG="a; b"', '    RESPOND MSG="a ; b"', '    RESPOND MSG="spool #2"',
                     '    RESPOND MSG="5 * 3"', "    M118 spool #2 is empty", "    M118 left ; right",
                     '    {action_respond_info("spool #2")}', '    { action_raise_error("stop ; now") }'):
            self.assertIsNotNone(cut_by_klipper(line), line)
        for line in ('    RESPOND MSG="all of it."   ; a comment', "    G1 X1 ; move", '    # RESPOND MSG="a; b"',
                     "    M118 this mark; its homings", '    {% if printer.x == "a" %}',
                     '    { action_raise_error("stop; now") }', "    RESPOND MSG=\"{(a / 3600)|round(1)} h\""):
            self.assertIsNone(cut_by_klipper(line), line)


class ShippedLinesTest(unittest.TestCase):
    def test_no_line_of_a_module_loses_text_in_klipper(self):
        lines = list(lines_of_whole_files()) + list(lines_added_to_config_files())
        self.assertGreater(len(lines), 200)  # the collectors did find the macros
        self.assertTrue(any("q2_update.cfg" in where for where, _ in lines))
        self.assertTrue(any(where.startswith("start-keep-xy -> ") for where, _ in lines))
        bad = ["%s: %s" % (where, why) for where, why in ((w, cut_by_klipper(line)) for w, line in lines) if why]
        self.assertEqual(bad, [], "\n" + "\n".join(bad))


class BuiltLinesTest(unittest.TestCase):
    """The lines that the modules' Python programs send through Moonraker."""

    def assert_whole(self, lines):
        for line in lines:
            self.assertNotIn("\n", line)
            command, parameters = klipper_reads(line)  # ValueError = "Malformed command"
            if command == "RESPOND":
                self.assertEqual(parameters["MSG"], line.split('MSG="', 1)[1][:-1], line)

    def test_the_updater(self):
        q2u = load_module_file("q2_update_lines", ROOT / "modules" / "self-update" / "files" / "q2_update.py")
        sent = []
        with mock.patch.object(q2u, "respond", sent.append), mock.patch("sys.stdout", io.StringIO()):
            q2u.say('A message; with "quotes", #3 and 5*4')
        q2u.offer("1.2.3", (1, 0, 0), respond=sent.append)
        self.assertGreaterEqual(len(sent), 6)
        self.assert_whole(sent)

    def test_the_update_notice(self):
        notice = load_module_file("q2_update_notice_lines",
                                  ROOT / "modules" / "update-notice" / "files" / "q2_update_notice.py")
        sent = []
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(notice, "_post_script", lambda moonraker, script: sent.append(script)):
            watcher = notice.Notice(state_dir=folder)
            watcher.has_object = lambda name: True
            for bundle in (False, True):  # without and with the update's files in the release
                watcher.bundle = bundle
                watcher.announce((9, 9, 9), (1, 4, 2))
        self.assertGreaterEqual(len(sent), 9)
        self.assert_whole(sent)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class UpdateMacrosTest(unittest.TestCase):
    """The update's macros run the way Klipper runs them: read from the configuration file, filled in by Jinja, then read
    line by line."""
    CFG = ROOT / "modules" / "self-update" / "files" / "q2_update.cfg"

    def run_macro(self, name, params=None, state="standby", nozzle=0, bed=0):
        cp = config_parser()
        cp.read_string(without_hash_comments(self.CFG.read_text(encoding="utf-8")))
        environment = jinja2.Environment(block_start_string="{%", block_end_string="%}", variable_start_string="{",
                                         variable_end_string="}", extensions=["jinja2.ext.do"])
        printer = {"print_stats": {"state": state}, "extruder": {"target": nozzle}, "heater_bed": {"target": bed},
                   "idle_timeout": {"state": "Ready"}, "virtual_sdcard": {"is_active": False},
                   "multi_color_controller": {"drying": {}}, "heaters": {"available_heaters": ["heater_bed", "extruder"]}}
        text = environment.from_string(cp.get("gcode_macro " + name, "gcode")).render(params=params or {},
                                                                                     printer=printer)
        done = []
        for line in [line.strip() for line in text.split("\n") if line.strip()]:
            try:
                done.append(klipper_reads(line))
            except ValueError:
                self.fail('Klipper answers "Malformed command" and the macro stops at: %s' % line)
        return done

    @staticmethod
    def messages(done):
        return [parameters.get("MSG", "") for command, parameters in done if command == "RESPOND"]

    def test_the_install_button_asks_the_updater(self):
        done = self.run_macro("TWEAKED_UPDATE", {"CONFIRM": "YES"})
        self.assertIn(("RUN_SHELL_COMMAND", {"CMD": "q2_update_apply"}), done)
        self.assertTrue(any("takes a few minutes" in m for m in self.messages(done)), done)

    def test_without_confirm_it_only_says_how_to_confirm(self):
        done = self.run_macro("TWEAKED_UPDATE")
        self.assertNotIn("RUN_SHELL_COMMAND", [command for command, _ in done])
        self.assertTrue(any("TWEAKED_UPDATE CONFIRM=YES" in m for m in self.messages(done)), done)

    def test_never_while_printing_paused_or_heating(self):
        for case in ({"state": "printing"}, {"state": "paused"}, {"nozzle": 200}, {"bed": 60}):
            done = self.run_macro("TWEAKED_UPDATE", {"CONFIRM": "YES"}, **case)
            self.assertNotIn("RUN_SHELL_COMMAND", [command for command, _ in done], case)
            self.assertTrue(any("not while" in m for m in self.messages(done)), case)

    def test_the_check_and_the_not_now_button(self):
        self.assertIn(("RUN_SHELL_COMMAND", {"CMD": "q2_update_check"}), self.run_macro("TWEAKED_UPDATE_CHECK"))
        self.assertEqual(self.run_macro("TWEAKED_UPDATE_LATER"),
                         [("RESPOND", {"TYPE": "command", "MSG": "action:prompt_end"})])


if __name__ == "__main__":
    unittest.main(verbosity=2)
