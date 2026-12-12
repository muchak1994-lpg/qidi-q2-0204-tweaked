#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The installer window: a short list of what changes, by module name; file paths and commands go to the log file.

Run:  python tests/test_install_window.py
"""
import io
import json
import sys
import tempfile
import shutil
import subprocess
import unittest
import warnings
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_install import FakePrinter  # noqa: E402
import build  # noqa: E402
import firmware  # noqa: E402
import install  # noqa: E402

CFG = "/home/qidi/printer_data/config/shared.cfg"
PAGE = "/home/qidi/fluidd/index.html"
PROG = "/home/qidi/QIDI_Client/bin/program"
OWN = "/home/qidi/q2-new/tool.sh"


def mod(mid, short, group, files=None, **more):
    return dict({"id": mid, "short": short, "group": group, "files": files or {}}, **more)


def changes(*items):
    plan = install.Plan()
    plan.extend(items)
    return plan


class RealModulesTest(unittest.TestCase):
    def test_every_module_has_a_short_name_and_a_known_group(self):
        mods = build.load_modules()
        for m in mods:
            self.assertIn(m.get("group"), install.GROUPS, m["id"])
            self.assertTrue(m.get("short"), m["id"])
            self.assertLessEqual(len(m["short"]), 48, m["id"] + ": " + m["short"])
        names = [m["short"] for m in mods]
        self.assertEqual(sorted(names), sorted(set(names)), "two modules with one name")

    def test_no_two_modules_patch_the_same_bytes_of_a_program(self):
        # a module whose bytes another one overwrites is no longer recognised on the printer: the updater calls the
        # program unknown and every later update needs the computer
        taken = {}
        for m in build.load_modules():
            for path, spec in m.get("files", {}).items():
                for offset, old, _ in spec.get("byte_edits", []):
                    end = offset + len(old) // 2
                    for start, stop, other in taken.get(path, []):
                        self.assertFalse(other != m["id"] and offset < stop and start < end,
                                         "%s and %s patch the same bytes at %d" % (other, m["id"], max(offset, start)))
                    taken.setdefault(path, []).append((offset, end, m["id"]))

    def test_every_committed_version_of_a_byte_patch_is_still_known(self):
        """A printer with an earlier version of a patch has the module: the window says "changed", not "new", and an
        optional module is kept. So a changed patch keeps its earlier versions in "previous"."""
        repo = Path(build.__file__).resolve().parent.parent
        try:
            subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("no git history here")
        for m in build.load_modules():
            name = "modules/%s/module.json" % m["id"]
            patched = {path: spec for path, spec in m.get("files", {}).items() if spec.get("byte_edits")}
            if not patched:
                continue
            commits = subprocess.run(["git", "-C", str(repo), "log", "--format=%H", "--", name],
                                     capture_output=True, text=True).stdout.split()
            for path, spec in patched.items():
                known = [spec["byte_edits"]] + spec.get("previous", [])
                for commit in commits:
                    shown = subprocess.run(["git", "-C", str(repo), "show", "%s:%s" % (commit, name)],
                                           capture_output=True, text=True)
                    if shown.returncode:
                        continue
                    old = json.loads(shown.stdout).get("files", {}).get(path, {})
                    for edits in [old.get("byte_edits")] + old.get("previous", []):
                        if edits:
                            self.assertIn(edits, known, "%s: the patch of %s is not in previous" % (m["id"], commit[:7]))

    def test_every_released_version_of_a_text_edit_is_still_known(self):
        """The same for text edits (a configuration file, Fluidd, QIDI's Python code): the installer run from a clone
        must recognise what an earlier release put on a printer. (The release itself adds them: release.py
        with_released_edits.) Skipped where the release tags are not fetched."""
        import release
        found = release.released_edits(release.REPO)
        if not found:
            self.skipTest("no release tags here")
        for m in build.load_modules():
            for path, spec in m.get("files", {}).items():
                if not spec.get("edits"):
                    continue
                known = [spec["edits"]] + spec.get("previous", [])
                for edits in found.get((m["id"], path), []):
                    self.assertIn(edits, known, "%s: %s has a released version that is not in previous" % (m["id"], path))


class ModuleStatesTest(unittest.TestCase):
    """Many modules share one file: only the module whose own part changes is named."""

    def states(self, mods, plan, files, actions=()):
        return install.module_states(FakePrinter(files), mods, plan, list(actions))

    def shared(self, mid, old, new, **spec):
        return mod(mid, mid, "Fluidd", {CFG: dict({"base": "printer", "edits": [[old, new]]}, **spec)})

    def test_a_shared_file_names_only_the_module_that_is_not_on_the_printer_yet(self):
        a = self.shared("a", "[one]\n", "[one]\nadded_by_a: 1\n")
        b = self.shared("b", "[two]\n", "[two]\nadded_by_b: 1\n")
        before = b"[one]\r\nadded_by_a: 1\r\n[two]\r\n"
        after = b"[one]\r\nadded_by_a: 1\r\n[two]\r\nadded_by_b: 1\r\n"
        got = self.states([a, b], changes((CFG, after, "config", ["a", "b"])), {CFG: before})
        self.assertEqual(got, {"b": "new"})

    def test_an_earlier_version_on_the_printer_is_a_change(self):
        a = self.shared("a", "[one]\n", "[one]\nvalue: 2\n", previous=[[["[one]\n", "[one]\nvalue: 1\n"]]])
        b = self.shared("b", "[two]\n", "[two]\nadded_by_b: 1\n")
        before = b"[one]\nvalue: 1\n[two]\nadded_by_b: 1\n"
        after = b"[one]\nvalue: 2\n[two]\nadded_by_b: 1\n"
        got = self.states([a, b], changes((CFG, after, "config", ["a", "b"])), {CFG: before})
        self.assertEqual(got, {"a": "changed"})

    def test_a_page_in_one_long_line(self):
        a = mod("a", "a", "Fluidd", {PAGE: {"edits": [["</head>", "<s src=a.js?v=2></s></head>"]]}})
        b = mod("b", "b", "Fluidd", {PAGE: {"edits": [["</body>", "<s src=b.js></s></body>"]]}})
        before = b"<head><s src=a.js?v=1></s></head><body><s src=b.js></s></body>"
        after = b"<head><s src=a.js?v=2></s></head><body><s src=b.js></s></body>"
        got = self.states([a, b], changes((PAGE, after, "upgrade", ["a", "b"])), {PAGE: before})
        self.assertEqual(list(got), ["a"])

    def test_a_module_that_builds_on_another_ones_lines_is_new_on_a_first_install(self):
        a = self.shared("a", "[x]\n", "[x]\nfrom_a\n")
        b = self.shared("b", "from_a\n", "from_a\nfrom_b\n")
        got = self.states([a, b], changes((CFG, b"[x]\nfrom_a\nfrom_b\n", "config", ["a", "b"])), {CFG: b"[x]\n"})
        self.assertEqual(got, {"a": "new", "b": "new"})

    def test_a_change_inside_lines_that_a_later_module_rebuilds_names_only_the_changed_module(self):
        # 3.12.2026, on a printer: two added lines in gcode_macro.cfg and the window named all twelve modules of the file.
        # A later module works inside the changed module's block, so that block is nowhere to be found as one piece.
        a = self.shared("a", "[dry]\nmove\n", "[dry]\nguard\nlight\nmove\n", previous=[[["[dry]\nmove\n", "[dry]\nguard\nmove\n"]]])
        b = self.shared("b", "move\n", "if homed\nmove\nend\n")
        c = self.shared("c", "[other]\n", "[other]\nfrom_c\n")
        before = b"[dry]\nguard\nif homed\nmove\nend\n[other]\nfrom_c\n"
        after = b"[dry]\nguard\nlight\nif homed\nmove\nend\n[other]\nfrom_c\n"
        got = self.states([a, b, c], changes((CFG, after, "config", ["a", "b", "c"])), {CFG: before})
        self.assertEqual(got, {"a": "changed"})

    def test_a_new_module_among_others_that_hang_on_the_same_line_names_only_itself(self):
        # the Fluidd page: every module puts its script in front of the same tag, so only the last one is in one piece
        tag = "<main>"
        a, x, b, c = (mod(n, n, "Fluidd", {PAGE: {"edits": [[tag, "<s %s>" % n + tag]]}}) for n in "axbc")
        before = b"<head><s a><s b><s c><main></head>"
        after = b"<head><s a><s x><s b><s c><main></head>"
        got = self.states([a, x, b, c], changes((PAGE, after, "upgrade", ["a", "x", "b", "c"])), {PAGE: before})
        self.assertEqual(got, {"x": "new"})

    def test_a_version_that_only_takes_a_line_away_is_a_change(self):
        a = self.shared("a", "[x]\n", "[x]\nkeep\n", previous=[[["[x]\n", "[x]\nkeep\ngone\n"]]])
        b = self.shared("b", "[two]\n", "[two]\nadded_by_b\n")
        before = b"[x]\nkeep\ngone\n[two]\nadded_by_b\n"
        after = b"[x]\nkeep\n[two]\nadded_by_b\n"
        got = self.states([a, b], changes((CFG, after, "config", ["a", "b"])), {CFG: before})
        self.assertEqual(got, {"a": "changed"})

    def test_every_module_of_the_project_is_found_again_in_the_files_it_builds(self):
        mods = [m for m in build.load_modules()
                if any("edits" in spec for spec in m.get("files", {}).values()) and not m.get("generate")]
        wanted = {}
        for m in mods:
            for path, spec in m["files"].items():
                if spec.get("edits"):
                    wanted.setdefault(path, []).append(m)
        if not firmware.INDEX.is_file():     # no copy of QIDI's firmware here (the public test machines)
            self.skipTest("QIDI's files are not here")
        stock = firmware.extract_many(sorted(wanted))
        for path, users in sorted(wanted.items()):
            text, specs = stock[path], []
            for m in users:
                spec = m["files"][path]
                text = build.apply_edits(text, spec["edits"], m["id"], any_eol=spec.get("base") == "printer")
                specs.append((m["id"], spec))
            with self.subTest(path=path):
                self.assertEqual(install._versions_in(text, specs), {mid: 0 for mid, _ in specs})
                self.assertEqual(install._versions_in(stock[path], specs), {})

    def test_replaced_text_of_a_version_no_longer_listed_is_a_change(self):
        a = mod("a", "a", "Fluidd", {PAGE: {"edits": [["qidi-text", "our-text-2"]]}})
        got = self.states([a], changes((PAGE, b"x our-text-2 y", "upgrade", ["a"])), {PAGE: b"x our-text-1 y"})
        self.assertEqual(got, {"a": "changed"})

    def test_a_patched_program_names_the_patch_that_is_missing(self):
        gen = mod("rebuilt", "rebuilt", "Printer screen", {PROG: {"generator": "x"}})
        a = mod("a", "a", "Printer screen", {PROG: {"byte_edits": [[2, "0000", "aaaa"]]}})
        b = mod("b", "b", "Printer screen", {PROG: {"byte_edits": [[6, "0000", "bbbb"]]}})
        before = bytes.fromhex("1111aaaa111100001111")
        after = bytes.fromhex("1111aaaa1111bbbb1111")
        got = self.states([gen, a, b], changes((PROG, after, "upgrade", ["rebuilt", "a", "b"])), {PROG: before})
        self.assertEqual(got, {"b": "new"})

    def test_qidis_own_file_means_everything_in_it_is_new_and_nothing_is_read(self):
        a = mod("a", "a", "Fluidd", {PAGE: {"edits": [["x", "y"]]}})
        printer = FakePrinter({})
        printer.read = lambda path: self.fail("a first install must not read every file once more")
        got = install.module_states(printer, [a], changes((PAGE, b"y", "replace", ["a"])), [])
        self.assertEqual(got, {"a": "new"})

    def test_a_file_of_the_modules_own(self):
        a = mod("a", "a", "System and network", {OWN: {"source": "tool.sh"}})
        self.assertEqual(self.states([a], changes((OWN, b"2", "new", ["a"])), {}), {"a": "new"})
        self.assertEqual(self.states([a], changes((OWN, b"2", "upgrade", ["a"])), {OWN: b"1"}), {"a": "changed"})

    def test_a_setting_alone_is_a_change_on_a_printer_that_has_our_fixes(self):
        have = mod("have", "have", "Fluidd", {OWN: {"source": "tool.sh"}})
        setting = mod("setting", "setting", "Fluidd")
        action = ("setting", ["moonraker-db", "fluidd", "console.consoleFilters", "[]"])
        self.assertEqual(self.states([have, setting], changes(), {OWN: b"2"}, [action]), {"setting": "changed"})
        got = self.states([have, setting], changes((OWN, b"2", "new", ["have"])), {}, [action])
        self.assertEqual(got, {"have": "new", "setting": "new"})

    def test_a_restart_after_a_change_does_not_name_a_module(self):
        a = mod("a", "a", "Fluidd", {OWN: {"source": "tool.sh"}})
        got = self.states([a], changes(), {OWN: b"2"}, [("a", ["systemctl", "daemon-reload"])])
        self.assertEqual(got, {})

    def test_a_change_that_cannot_be_assigned_names_every_module_of_the_file(self):
        a = self.shared("a", "[one]\n", "[one]\nadded_by_a: 1\n")
        b = self.shared("b", "[two]\n", "[two]\nadded_by_b: 1\n")
        before = b"[one]\nadded_by_a: 1\n[two]\nadded_by_b: 1\nleft over\n"
        after = b"[one]\nadded_by_a: 1\n[two]\nadded_by_b: 1\n"
        got = self.states([a, b], changes((CFG, after, "config", ["a", "b"])), {CFG: before})
        self.assertEqual(got, {"a": "changed", "b": "changed"})


class WindowTest(unittest.TestCase):
    """show_plan, with the plan itself given."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        saved = (install.plan, install.unfinished_modules)
        self.addCleanup(lambda: (setattr(install, "plan", saved[0]), setattr(install, "unfinished_modules", saved[1])))
        install.unfinished_modules = lambda *a: set(self.resumed)
        install.plan = self.fake_plan
        self.resumed, self.plan = set(), changes()
        self.printer = FakePrinter({})
        self.mods = [mod("wake", "Screen wakes at a print start", "Printer screen",
                         {OWN: {"source": "tool.sh"}}, restart=["qidi-client", "klipper"]),
                     mod("icon", "Drying icon in the top bar", "Fluidd", {PAGE: {"edits": [["x", "y"]]}})]
        self.mods += [mod("other%d" % n, "Other fix %d" % n, "Klipper stability") for n in range(80)]

    def fake_plan(self, p, selected, built=None):
        return self.plan

    def show(self, retired=(), logged=True):
        screen, log = io.StringIO(), io.StringIO()
        out = install._Tee(screen, log, install.REPO / "logs" / "plan-1.txt") if logged else screen
        with redirect_stdout(out):
            result = install.show_plan(self.printer, self.mods, "h", retired)
        return screen.getvalue(), log.getvalue(), result

    def test_a_small_update_is_a_short_list_by_name(self):
        self.printer.files[PAGE] = [b"head old", "qidi", "qidi", "644"]
        self.plan = changes((OWN, b"2", "new", ["wake"]), (PAGE, b"head new", "upgrade", ["icon"]))
        screen, log, _ = self.show()
        self.assertEqual(screen.strip().split("\n"), [
            "What will change:",
            "",
            "  Printer screen",
            "    + %-48s new" % "Screen wakes at a print start",
            "  Fluidd",
            "    * %-48s changed" % "Drying icon in the top bar",
            "",
            "  80 other fixes: already up to date",
            "  Restarts: Klipper, printer screen",
            "  Details: %s" % (Path("logs") / "plan-1.txt"),
        ])
        for text in (OWN, PAGE, "82 module(s)"):
            self.assertIn(text, log)
            self.assertNotIn(text, screen)
        self.assertIn("Screen wakes at a print start", log)

    def test_a_first_install_is_counted_by_group(self):
        self.mods = [mod("s%d" % n, "Screen fix %d" % n, "Printer screen", {"/a/%d" % n: {"source": "x"}})
                     for n in range(12)]
        self.mods += [mod("f%d" % n, "Fluidd fix %d" % n, "Fluidd", {"/b/%d" % n: {"source": "x"}})
                      for n in range(14)]
        self.plan = changes(*[(path, b"1", "new", [m["id"]]) for m in self.mods for path in m["files"]])
        screen, log, _ = self.show()
        self.assertIn("  %-28s %s\n" % ("Printer screen", "12 new"), screen)
        self.assertIn("  %-28s %s\n" % ("Fluidd", "14 new"), screen)
        self.assertNotIn("Screen fix 3", screen)
        self.assertIn("Screen fix 3", log)
        self.assertNotIn("other fixes", screen)
        self.assertLess(len(screen.split("\n")), 12)

    def test_one_other_fix_is_not_called_fixes(self):
        self.mods = self.mods[:3]
        self.plan = changes((OWN, b"2", "new", ["wake"]), (PAGE, b"y", "replace", ["icon"]))
        screen, _, _ = self.show()
        self.assertIn("  1 other fix: already up to date\n", screen)

    def test_nothing_to_change(self):
        screen, _, result = self.show()
        self.assertIn("Everything is up to date: 82 fixes.", screen)
        self.assertNotIn("What will change", screen)
        self.assertEqual((list(result[0]), result[2]), ([], []))

    def test_a_module_that_left_the_project_is_in_the_list(self):
        retired = [(install.RETIRED[0], list(install.RETIRED[0]["files"]))]
        screen, log, _ = self.show(retired)
        self.assertIn("    - %-48s removed" % "algo-app-recycle", screen)
        self.assertNotIn("/etc/systemd/system", screen)
        self.assertIn("/etc/systemd/system/q2-algo-recycle.service", log)

    def test_without_a_log_file_the_details_stay_on_screen(self):
        self.plan = changes((OWN, b"2", "new", ["wake"]))
        screen, _, _ = self.show(logged=False)
        self.assertIn(OWN, screen)
        self.assertNotIn("Details:", screen)

    def test_warnings_about_qidis_code_go_to_the_log(self):
        def noisy(p, selected, built=None):
            warnings.warn_explicit('"\\s" is an invalid escape sequence', SyntaxWarning, "/x/gcode.py", 432)
            return changes()

        install.plan = noisy
        errors = io.StringIO()
        saved, sys.stderr = sys.stderr, errors
        try:
            screen, log, _ = self.show()
        finally:
            sys.stderr = saved
        self.assertNotIn("invalid escape", screen + errors.getvalue())
        self.assertIn("invalid escape", log)


class InstallOutputTest(unittest.TestCase):
    """While it installs: counters and the restarts on screen, every command in the log."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        saved = firmware.load_index
        self.addCleanup(lambda: setattr(firmware, "load_index", saved))
        firmware.load_index = lambda: {"files": {}}  # GitHub's test run has no QIDI package
        self.mods = [mod("wake", "Wake", "Printer screen", {OWN: {"source": "tool.sh"}}, restart=["klipper"],
                         actions=[["systemctl", "daemon-reload"]])]

    def run_install(self, logged):
        screen, log = io.StringIO(), io.StringIO()
        out = install._Tee(screen, log, install.REPO / "logs" / "install-1.txt") if logged else screen
        printer = FakePrinter({})
        with redirect_stdout(out):
            install.do_install(printer, self.mods, changes((OWN, b"2", "new", ["wake"])), "h",
                               backups=self.tmp / ("b%d" % logged), resumed=set())
        return screen.getvalue(), log.getvalue()

    def test_in_a_window(self):
        screen, log = self.run_install(True)
        self.assertNotIn("Done: systemctl", screen)
        self.assertIn("Done: systemctl daemon-reload", log)
        self.assertIn("Settings and services 1/1", screen)
        self.assertIn("Restarted: Klipper\n", screen)
        self.assertIn("Restarted klipper", log)
        self.assertTrue(screen.rstrip().endswith("Done."), screen)

    def test_on_the_printer_itself_every_line_stays_in_its_journal(self):
        screen, _ = self.run_install(False)
        self.assertIn("Done: systemctl daemon-reload", screen)
        self.assertIn("Restarted klipper", screen)
        self.assertNotIn("Settings and services", screen)


if __name__ == "__main__":
    unittest.main()
