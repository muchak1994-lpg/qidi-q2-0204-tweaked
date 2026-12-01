#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The installer's check that the memory limits (zram, AI service) are really in place after an install.

Run:  python tests/test_limits_check.py
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import install  # noqa: E402

OK = "q2-zram check 2026-12-01 21:59:48: all in place"


class P:
    """Answers the commands the check sends, like the printer would (as the marker lines)."""
    def __init__(self, zram="1", status=OK, swap="1", high="251658240", late=0, stale=None):
        self.zram, self.status, self.swap, self.high, self.late = zram, status, swap, high, late
        self.stale = stale          # what the status file says until the check has been started again
        self.calls = 0
        self.reruns = 0

    def _run(self, command, sudo=False, check=True, raw=False):
        if command == install.LIMITS_RERUN:
            self.reruns += 1
            self.stale = None
            return b""
        self.calls += 1
        if self.stale is not None:
            return ("Z=%s\nSW=%s\nH=%s\nS=%s\n" % (self.zram, self.swap, self.high, self.stale.replace("\n", "|"))).encode()
        status = self.status if self.calls > self.late else ""
        return ("Z=%s\nSW=%s\nH=%s\nS=%s\n" % (self.zram, self.swap, self.high, status.replace("\n", "|"))).encode()


def check(p, selected=("zram-swap",), wait=9):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = install.limits_check(p, [{"id": i} for i in selected], wait=wait, sleep=lambda s: None)
    return result, out.getvalue()


class LimitsCheckTest(unittest.TestCase):
    def test_all_in_place(self):
        result, text = check(P())
        self.assertEqual(result, "ok")
        self.assertIn("all in place", text)
        self.assertIn("240", text)

    def test_the_check_on_the_printer_is_started_again_so_an_old_result_is_never_shown(self):
        # the printer's own check ran before the installer's last restart of the AI service: its file is stale
        old = "q2-zram check x: 1 problem(s)\nalgo_app oom_score_adj was 0, expected 500 (fixed until the next restart of the service)"
        p = P(stale=old)
        result, text = check(p)
        self.assertEqual(p.reruns, 1)
        self.assertEqual(result, "ok")
        self.assertNotIn("oom_score_adj", text)

    def test_not_selected_is_silent(self):
        p = P()
        result, text = check(p, selected=("fluidd-fixes",))
        self.assertIsNone(result)
        self.assertEqual((text, p.calls), ("", 0))

    def test_factory_kernel_is_skipped(self):
        result, text = check(P(zram="0", status=""))
        self.assertEqual(result, "skipped")
        self.assertIn("factory", text)

    def test_problem_is_shown_as_it_is(self):
        status = "q2-zram check x: 1 problem(s)\nzram0 swap priority is 50, expected 100 (NOT fixed)"
        result, text = check(P(status=status))
        self.assertEqual(result, "problem")
        self.assertIn("priority is 50", text)
        self.assertNotIn("all in place", text)

    def test_zram_not_in_swaps_is_a_problem_even_if_status_is_ok(self):
        result, text = check(P(swap="0"))
        self.assertEqual(result, "problem")
        self.assertIn("not active", text)

    def test_waits_for_the_check_to_finish(self):
        p = P(late=3)
        result, _ = check(p, wait=15)
        self.assertEqual(result, "ok")
        self.assertEqual(p.calls, 4)

    def test_no_answer_in_time_is_reported_not_fatal(self):
        result, text = check(P(late=999), wait=6)
        self.assertEqual(result, "pending")
        self.assertIn("not finished", text)

    def test_broken_printer_never_fails_the_install(self):
        class Boom(P):
            def _run(self, *a, **k):
                raise install.InstallError("ssh gone")
        result, text = check(Boom())
        self.assertEqual(result, "error")
        self.assertIn("could not be checked", text)


if __name__ == "__main__":
    unittest.main()
