#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""The installer's kernel step: kernel-v6 is offered by its own step (tools/kernel.py), never by the optional-module loop.

Run:  python tests/test_install_kernel.py
"""
import contextlib
import io
import os
import sys
import tempfile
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
        args = SimpleNamespace(notify="no")
        install.optional_modules(install.select(), args, True,
                                 lambda q: asked.append(q) or False, lambda sel: rounds.append(sel) or True,
                                 lambda: None, lambda mode: False)
        self.assertFalse([q for q in asked if "kernel" in q.lower()], asked)
        self.assertEqual(rounds, [])

    def test_asking_yes_to_everything_still_does_not_select_the_kernel_card(self):
        args = SimpleNamespace(notify="no")
        sel = install.optional_modules(install.select(), args, True, lambda q: True, lambda s: True,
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

    def test_without_a_choice_it_is_put_on_in_a_window(self):
        self.assertEqual(self.run_step(None)[0], [("yes", None)])

    def test_without_a_choice_and_without_a_window_nothing_happens(self):
        self.assertEqual(self.run_step(None, interactive=False)[0], [])

    def test_the_image_next_to_the_installer_is_found(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(kernel.default_image(d))
            (Path(d) / "boot_v6.img").write_bytes(b"x")
            self.assertEqual(kernel.default_image(d), str(Path(d) / "boot_v6.img"))

    def test_no_still_leaves_it_out(self):
        self.assertEqual(self.run_step("no")[0], [])

    def test_no_does_not_call(self):
        self.assertEqual(self.run_step("no")[0], [])

    def test_yes_is_passed_on(self):
        self.assertEqual(self.run_step("yes", "a.img", interactive=False)[0], [("yes", "a.img")])

    def test_an_error_never_fails_the_install(self):
        calls, text = self.run_step("yes", fail=RuntimeError("boom"))
        self.assertEqual(len(calls), 1)
        self.assertIn("Kernel step skipped", text)


class DownloadTest(unittest.TestCase):
    """The image is not in the repository: when it is not lying next to the installer, the installer fetches it from the
    project's release and only keeps it when size and SHA-256 are exactly the known ones."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.body = bytes(range(256)) * 40
        self.src = self.dir / "served.img"
        self.src.write_bytes(self.body)
        self.sha = __import__("hashlib").sha256(self.body).hexdigest()
        self.dest = self.dir / "got" / "boot_v6.img"

    def fetch(self, **kw):
        args = dict(dest=self.dest, url=self.src.as_uri(), size=len(self.body), sha=self.sha)
        args.update(kw)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            got = kernel.download_image(**args)
        return got, out.getvalue()

    def test_the_right_file_is_kept(self):
        got, _ = self.fetch()
        self.assertEqual(got, str(self.dest))
        self.assertEqual(self.dest.read_bytes(), self.body)
        self.assertFalse(list(self.dest.parent.glob("*.part")))

    def test_a_file_with_another_sha_is_thrown_away(self):
        got, text = self.fetch(sha="0" * 64)
        self.assertIsNone(got)
        self.assertFalse(self.dest.exists() or list(self.dest.parent.glob("*.part")))
        self.assertIn("not downloaded", text.lower())

    def test_a_file_of_another_size_is_thrown_away(self):
        for size in (len(self.body) - 1, len(self.body) + 1):
            got, _ = self.fetch(size=size)
            self.assertIsNone(got, size)
            self.assertFalse(self.dest.exists() or list(self.dest.parent.glob("*.part")), size)

    def test_a_missing_file_is_a_message_not_an_error(self):
        got, text = self.fetch(url=(self.dir / "nothing.img").as_uri())
        self.assertIsNone(got)
        self.assertIn("not downloaded", text.lower())

    def test_an_image_already_downloaded_is_found_next_time(self):
        self.fetch()
        self.assertEqual(kernel.default_image(self.dir / "empty", extra=[self.dest]), str(self.dest))

    def test_the_order_is_the_given_file_then_the_variable_then_next_to_the_installer_then_the_download(self):
        calls = []
        old = (kernel.default_image, kernel.download_image)
        kernel.default_image = lambda *a, **k: calls.append("next-to") or None
        kernel.download_image = lambda *a, **k: calls.append("download") or "d.img"
        try:
            os.environ.pop("Q2_KERNEL_IMAGE", None)
            self.assertEqual(kernel.find_image("given.img"), "given.img")
            self.assertEqual(calls, [])
            os.environ["Q2_KERNEL_IMAGE"] = "env.img"
            self.assertEqual(kernel.find_image(None), "env.img")
            self.assertEqual(calls, [])
            os.environ.pop("Q2_KERNEL_IMAGE")
            self.assertEqual(kernel.find_image(None), "d.img")
            self.assertEqual(calls, ["next-to", "download"])
        finally:
            kernel.default_image, kernel.download_image = old
            os.environ.pop("Q2_KERNEL_IMAGE", None)

    def test_the_release_url_is_this_projects_own_and_the_expected_size_is_the_known_one(self):
        self.assertTrue(kernel.IMAGE_URL.startswith("https://github.com/muchak1994-lpg/qidi-q2-0204-tweaked/releases/"))
        self.assertEqual(kernel.IMAGE_BYTES, 7434240)
        # a release of its own, never "latest" (that is the one the printers' updater asks for)
        self.assertIn("/releases/download/kernel-v6-image/", kernel.IMAGE_URL)
        self.assertNotIn("latest", kernel.IMAGE_URL)


if __name__ == "__main__":
    unittest.main()
