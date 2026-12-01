#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The installer's kernel step: kernel-v6 is offered by its own step (tools/kernel.py), never by the optional-module loop.

Run:  python tests/test_install_kernel.py
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))
import build  # noqa: E402
import install  # noqa: E402
import kernel  # noqa: E402


class LoopTest(unittest.TestCase):
    def test_the_card_exists_and_is_optional_and_has_no_files(self):
        card = [m for m in build.load_modules() if m["id"] == "kernel-v6"]
        self.assertEqual(len(card), 1)
        self.assertFalse(card[0].get("default", True))
        self.assertEqual(card[0]["files"], {})

    def test_the_optional_loop_never_asks_about_the_kernel(self):
        asked, rounds = [], []
        args = SimpleNamespace(skip=[], notify="no")
        install.optional_modules(install.select([]), args, True,
                                 lambda q: asked.append(q) or False, lambda sel: rounds.append(sel) or True,
                                 lambda: None, lambda mode: False)
        self.assertFalse([q for q in asked if "kernel" in q.lower()], asked)
        self.assertEqual(rounds, [])

    def test_asking_yes_to_everything_still_does_not_select_the_kernel_card(self):
        args = SimpleNamespace(skip=[], notify="no")
        sel = install.optional_modules(install.select([]), args, True, lambda q: True, lambda s: True,
                                       lambda: None, lambda mode: False)
        self.assertNotIn("kernel-v6", [m["id"] for m in sel])


class StepTest(unittest.TestCase):
    def run_step(self, mode, image=None, interactive=True, fail=None):
        calls = []

        def fake_offer(p, m, image=None, **kw):
            calls.append((m, image))
            if fail:
                raise fail

        old = kernel.offer
        kernel.offer = fake_offer
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                install.kernel_step(object(), mode, image, interactive)
        finally:
            kernel.offer = old
        return calls, out.getvalue()

    def test_ask_in_a_window_passes_ask_and_the_image(self):
        self.assertEqual(self.run_step("ask", "x.img")[0], [("ask", "x.img")])

    def test_ask_without_a_window_is_no_and_does_not_even_look(self):
        self.assertEqual(self.run_step("ask", None, interactive=False)[0], [])

    def test_no_does_not_call(self):
        self.assertEqual(self.run_step("no")[0], [])

    def test_yes_is_passed_on(self):
        self.assertEqual(self.run_step("yes", "a.img", interactive=False)[0], [("yes", "a.img")])

    def test_an_error_never_fails_the_install(self):
        calls, text = self.run_step("yes", fail=RuntimeError("boom"))
        self.assertEqual(len(calls), 1)
        self.assertIn("Kernel step skipped", text)


if __name__ == "__main__":
    unittest.main()
