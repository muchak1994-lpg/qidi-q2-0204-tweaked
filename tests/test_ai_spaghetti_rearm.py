#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""ai-spaghetti-rearm: the camera AI pauses for spaghetti again after a resume, at most three times per print.

QIDI's screen program remembers "Continue Printing" and ignores every later spaghetti report of that print. The module
(1) takes that one instruction out of the screen program, (2) adds q2rearm inside the AI service, which starts counting
from zero after a print is resumed from a spaghetti alarm and stops passing alarms on after the third such pause, and
(3) clears an old report when a print is resumed.

Most tests use stand-ins with the names of QIDI's code, so they run anywhere (jinja2 for the macros). Tests that need
QIDI's files are skipped without them; the class that runs the AI service's own byte code also needs Python 3.9 (it
runs under qemu-aarch64 with an arm64 Python 3.9 as well).
Run:  python tests/test_ai_spaghetti_rearm.py
"""
import ast
import hashlib
import importlib
import importlib.abc
import importlib.util
import json
import logging
import marshal
import os
import re
import struct
import sys
import tempfile
import textwrap
import types
import unittest
import zlib
from collections import deque
from pathlib import Path

try:
    import jinja2
except ImportError:  # pragma: no cover
    jinja2 = None

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402
import firmware  # noqa: E402

MID = "ai-spaghetti-rearm"
MOD = ROOT / "modules" / MID
SRC = MOD / "files" / "q2rearm" / "__init__.py"
SCREEN = "/home/qidi/QIDI_Client/bin/qidiclient"
HOOK = "/usr/local/bin/algo_app/_internal/cv2/q2rearm/__init__.py"
MACROS = "/home/qidi/printer_data/config/klipper-macros-qd/gcode_macro.cfg"
CFG = "/home/qidi/printer_data/config/klipper-macros-qd/q2_ai_rearm.cfg"
ALGO = "/usr/local/bin/algo_app/main"
CLEAR = "_TWEAKED_AI_ALARM_CLEAR"
LOGGER = "app.q2rearm"

# The screen program of this firmware: the "Continue Printing" button of the spaghetti window sends RESUME and then
# sets the bit that mutes later reports. Addresses from the program itself.
BYTE_EDIT = [0x216320, "44d90194", "1f2003d5"]
BUTTON, SEND_RESUME, SET_MUTE_BIT = 0x616300, 0x65C100, 0x68C830  # the button, and what it calls
LOAD_BASE = 0x400000
# What RESUME of a default install goes on to do on a paused print (filament in the sensor), by the state of the Box.
RESUME_WAYS = {"no Box": "RESUME_PRINT", "Box switched off": "RESUME_PRINT",
               "Box switched on": "TRY_RESUME_PRINT"}
NOP = 0xD503201F


def module_json():
    return json.loads((MOD / "module.json").read_text(encoding="utf-8"))


def bl_target(word, address):
    assert word >> 26 == 0b100101, "not a bl: %08x" % word
    offset = word & 0x3FFFFFF
    if offset & 0x2000000:
        offset -= 0x4000000
    return address + 4 * offset


def load_hook(name="q2rearm_under_test"):
    """The package as OpenCV's loader runs it, but with the install switched off: the tests install it themselves."""
    spec = importlib.util.spec_from_file_location(name, str(SRC))
    module = importlib.util.module_from_spec(spec)
    before = os.environ.get("Q2_REARM")
    os.environ["Q2_REARM"] = "off"
    try:
        spec.loader.exec_module(module)
    finally:
        if before is None:
            del os.environ["Q2_REARM"]
        else:
            os.environ["Q2_REARM"] = before
    return module


def forget_src():
    for name in [n for n in sys.modules if n == "src" or n.startswith("src.")]:
        del sys.modules[name]


# --- a stand-in for the AI service, with the names QIDI's byte code uses ------------------------------------------

FAKE_INTERFACE = '''
class MoonrakerClient(object):
    def __init__(self):
        self.requests = []

    def _make_request(self, method, endpoint, data):
        self.requests.append((method, endpoint, data))


class DetectionResultManager(object):
    def __init__(self, client):
        self.client = client
        self.published = []

    def algo_interface_set_noodle(self, status, is_noodle):
        self.published.append((status, is_noodle))
'''

FAKE_POST = '''
from collections import deque
from types import SimpleNamespace
import src.algo_interface as algo_if


class Saver(object):
    allow_save_flag = False

    def clear_dir_video(self, directory):
        pass

    def create_file(self, directory, name):
        pass

    def delete_file(self, directory, name):
        pass

    def pause(self):
        pass


class Printer(object):
    state = "standby"

    @property
    def is_printing(self):
        return self.state in ("printing", "paused")

    def is_paused(self):
        return self.state == "paused"


class DetectPosDeal(object):
    def __init__(self, conf_count=5):
        self.config = SimpleNamespace(det=SimpleNamespace(da=SimpleNamespace(conf_count=conf_count)),
                                      vo=SimpleNamespace(vo_videos_customer_dir="c", vo_video_file_dir="v"))
        self.printer = Printer()
        self.result_manager = algo_if.DetectionResultManager(algo_if.MoonrakerClient())
        self.vi_video_saver, self.pos_video_saver = Saver(), Saver()
        self.det_video_saver, self.layer_video_saver = Saver(), Saver()
        self.total_detect_find_count = self.total_conf_count = self.frame_scores = 0
        self.history_frames = deque(maxlen=3)
        self.printing_last = self.paused_last = False
        self.script = []

    def __video_save_start_all(self):
        self.vi_video_saver.allow_save_flag = True
        self.pos_video_saver.allow_save_flag = True
        self.det_video_saver.allow_save_flag = True
        self.layer_video_saver.allow_save_flag = True
        self.det_video_saver.clear_dir_video(self.config.vo.vo_videos_customer_dir)
        self.det_video_saver.clear_dir_video(self.config.vo.vo_video_file_dir)
        self.det_video_saver.create_file(self.config.vo.vo_videos_customer_dir, "mergeing_all_video.txt")

    def __video_save_paused_all(self):
        self.layer_video_saver.pause()
        self.det_video_saver.pause()
        self.vi_video_saver.pause()
        self.pos_video_saver.pause()
        self.det_video_saver.delete_file(self.config.vo.vo_videos_customer_dir, "mergeing_all_video.txt")

    def __video_save_resume(self):
        self.det_video_saver.create_file(self.config.vo.vo_videos_customer_dir, "mergeing_all_video.txt")

    def run(self):
        for state, score in self.script:
            self.printer.state = state
            if self.printer.is_printing != self.printing_last:
                self.printing_last = self.printer.is_printing
                if self.printer.is_printing:
                    self.total_detect_find_count = 0
                    self.total_conf_count = 0
                    self.history_frames.clear()
                    self.__video_save_start_all()
            if self.printer.is_paused() != self.paused_last:
                self.paused_last = self.printer.is_paused()
                if self.printer.is_paused():
                    self.__video_save_paused_all()
                elif self.printer.is_printing:
                    self.__video_save_resume()
                self.result_manager.algo_interface_set_noodle(0, 0)
            if score:
                self.frame_scores = score
                self.total_detect_find_count = self.total_detect_find_count + 1
                self.total_conf_count = self.total_conf_count + self.frame_scores
                self.history_frames.append("frame")
                if (self.total_detect_find_count >= self.config.det.da.conf_count
                        or self.total_conf_count >= self.config.det.da.conf_count):
                    self.result_manager.algo_interface_set_noodle(1, self.total_detect_find_count)
                else:
                    self.result_manager.algo_interface_set_noodle(0, self.total_detect_find_count)
'''


class Base(unittest.TestCase):
    """A temporary package `src` with the stand-ins, the hook loaded fresh, its log collected."""

    post_source = FAKE_POST
    interface_source = FAKE_INTERFACE

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pkg = Path(self.tmp.name) / "app"
        (self.pkg / "src").mkdir(parents=True)
        (self.pkg / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.pkg / "src" / "algo_interface.py").write_text(self.interface_source, encoding="utf-8")
        (self.pkg / "src" / "detect_post_deal.py").write_text(self.post_source, encoding="utf-8")
        self.conf = Path(self.tmp.name) / "rearm.conf"
        self.env = {"Q2_REARM_CONF": str(self.conf)}
        forget_src()
        sys.path.insert(0, str(self.pkg))
        self.old_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        self.hook = load_hook()
        self.now = 1000.0  # the clock the hook reads; a look of the service takes 8.5 s here, as a frame does
        self.hook._now = lambda: self.now
        self.records = []
        handler = logging.Handler()
        handler.emit = self.records.append
        logger = logging.getLogger(LOGGER)
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        self.hook.uninstall()
        sys.path.remove(str(self.pkg))
        sys.dont_write_bytecode = self.old_bytecode
        forget_src()

    def service(self, conf_count=5, install=True):
        if install:
            self.assertTrue(self.hook.install(environ=self.env))
        post = importlib.import_module("src.detect_post_deal")
        return post.DetectPosDeal(conf_count)

    def warnings(self):
        return [r.getMessage() for r in self.records if r.levelno >= logging.WARNING]

    def step(self, d, state, score=0):
        """One look of the service at the printer, perhaps with a frame; returns what it published in it."""
        self.now += 8.5
        before = len(d.result_manager.published)
        d.script = [(state, score)]
        d.run()
        return d.result_manager.published[before:]

    def frames(self, d, count, score=.5):
        return [self.step(d, "printing", score)[-1] for _ in range(count)]

    def alarm_and_resume(self, d):
        """Frames until the service raises an alarm (at most 20), then the pause and the resume. The frames needed."""
        for used in range(1, 21):
            if self.step(d, "printing", .5)[-1][0] == 1:
                self.step(d, "paused")
                self.step(d, "printing")
                return used
        self.fail("no alarm in 20 frames")

    @staticmethod
    def counters(d):
        return d.total_detect_find_count, d.total_conf_count, len(d.history_frames)

    @staticmethod
    def messages(d):
        return [data["script"] for method, path, data in d.result_manager.client.requests
                if (method, path) == ("POST", "/printer/gcode/script")]


class WithoutTheHook(Base):
    def test_qidis_counters_survive_a_resume(self):
        """The stand-in behaves like the service: one bad frame after the resume raises the alarm again."""
        d = self.service(install=False)
        self.assertEqual(self.alarm_and_resume(d), 5)
        self.assertEqual(self.counters(d)[0], 5)
        self.assertEqual(self.frames(d, 1), [(1, 6)])


class CountingAfterAResume(Base):
    def test_after_a_resume_from_an_alarm_the_counting_starts_from_zero(self):
        d = self.service()
        self.assertEqual(self.alarm_and_resume(d), 5)
        self.assertEqual(self.counters(d), (0, 0, 0))
        self.assertEqual(self.frames(d, 4), [(0, 1), (0, 2), (0, 3), (0, 4)])
        self.assertEqual(self.frames(d, 1), [(1, 5)])

    def test_an_alarm_raised_by_the_points_also_starts_from_zero(self):
        d = self.service()
        self.assertEqual(self.frames(d, 2, score=2.5)[-1][0], 1)
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d), (0, 0, 0))

    def test_a_manual_pause_before_the_alarm_clears_nothing(self):
        d = self.service()
        self.frames(d, 3)
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d)[:2], (3, 1.5))
        self.assertEqual(self.frames(d, 2)[-1], (1, 5))

    def test_a_late_frame_during_the_pause_still_counts_as_the_same_pause(self):
        d = self.service()
        self.frames(d, 5)
        self.step(d, "paused")
        self.assertEqual(self.step(d, "paused", .5), [(1, 6)])  # a frame that was already on its way
        self.step(d, "printing")
        self.assertEqual(self.counters(d), (0, 0, 0))
        self.alarm_and_resume(d)
        self.alarm_and_resume(d)  # the third pause is still passed on
        self.assertEqual(self.messages(d), [])

    def test_a_manual_pause_after_a_resume_clears_nothing(self):
        d = self.service()
        self.alarm_and_resume(d)
        self.frames(d, 2)
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d)[0], 2)


class ThreePausesPerPrint(Base):
    def test_the_fourth_alarm_is_not_passed_on_and_one_message_says_so(self):
        d = self.service()
        for _ in range(3):
            self.assertEqual(self.alarm_and_resume(d), 5)
        self.assertEqual(self.messages(d), [])
        self.assertEqual(self.frames(d, 4)[-1], (0, 4))
        self.assertEqual(self.messages(d), [])
        self.assertEqual(self.frames(d, 3), [(0, 5), (0, 6), (0, 7)])  # the count stays, the alarm does not
        self.assertEqual(len(self.messages(d)), 1)
        text, = self.messages(d)
        self.assertTrue(text.startswith('RESPOND MSG="'), text)
        self.assertTrue(text.endswith('"'), text)
        self.assertEqual(text.count('"'), 2, text)
        self.assertNotIn(";", text)
        self.assertNotIn("#", text)
        self.assertNotIn("\n", text)
        self.assertIn("3", text)

    def test_a_manual_pause_after_the_limit_brings_no_second_message(self):
        d = self.service()
        for _ in range(3):
            self.alarm_and_resume(d)
        self.frames(d, 6)
        self.step(d, "paused")
        self.step(d, "printing")
        self.frames(d, 6)
        self.assertEqual(len(self.messages(d)), 1)
        self.assertEqual([p for p in d.result_manager.published[-6:] if p[0] != 0], [])

    def test_a_new_print_starts_from_zero(self):
        d = self.service()
        for _ in range(3):
            self.alarm_and_resume(d)
        self.frames(d, 5)
        self.step(d, "complete")
        for _ in range(3):
            self.assertEqual(self.alarm_and_resume(d), 5)
        self.assertEqual(len(self.messages(d)), 1)
        self.frames(d, 5)
        self.assertEqual(len(self.messages(d)), 2)

    def test_a_cancel_during_the_pause_leaves_nothing_behind(self):
        d = self.service()
        self.frames(d, 5)
        self.step(d, "paused")
        self.step(d, "cancelled")
        self.step(d, "printing")
        self.frames(d, 3)
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d)[0], 3)  # the alarm of the cancelled print is forgotten

    def test_two_services_do_not_share_a_count(self):
        first = self.service()
        for _ in range(3):
            self.alarm_and_resume(first)
        second = sys.modules["src.detect_post_deal"].DetectPosDeal(5)
        self.alarm_and_resume(second)
        self.assertEqual(self.messages(second), [])


class OnlyARealPauseCounts(Base):
    """An alarm uses up one of the pauses only when the print really stopped for it."""

    def limit_one(self):
        self.conf.write_text("limit=1", encoding="utf-8")
        return self.service()

    def assert_the_one_pause_is_still_there(self, d):
        self.alarm_and_resume(d)
        self.assertEqual(self.messages(d), [])
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))
        self.assertEqual(len(self.messages(d)), 1)

    def test_alarms_the_print_does_not_stop_for_use_up_nothing(self):
        d = self.limit_one()
        got = self.frames(d, 30)  # reports that something else keeps from pausing the print
        self.assertEqual([p[0] for p in got[4:]], [1] * 26)
        self.assertEqual(self.messages(d), [])

    def test_a_manual_pause_long_after_such_an_alarm_is_an_ordinary_pause(self):
        d = self.limit_one()
        self.frames(d, 6)
        for _ in range(20):
            self.step(d, "printing")  # three minutes without a bad frame, the print goes on
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d)[0], 6)  # QIDI's counters are left alone
        self.assertEqual(self.alarm_and_resume(d), 1)  # the next alarm pauses: this one counts
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))
        self.assertEqual(len(self.messages(d)), 1)

    def test_a_manual_pause_amid_unanswered_alarms_clears_but_does_not_count(self):
        d = self.limit_one()
        self.frames(d, 30)
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d), (0, 0, 0))
        self.assert_the_one_pause_is_still_there(d)

    def test_an_alarm_that_comes_only_during_a_manual_pause_clears_but_does_not_count(self):
        d = self.limit_one()
        self.frames(d, 4)
        self.step(d, "paused")
        self.assertEqual(self.step(d, "paused", .5), [(1, 5)])
        self.step(d, "printing")
        self.assertEqual(self.counters(d), (0, 0, 0))
        self.assert_the_one_pause_is_still_there(d)

    def test_a_pause_that_comes_a_little_late_counts(self):
        """Klipper may finish a long command first: the alarm repeats with every frame until the pause is there."""
        d = self.limit_one()
        self.frames(d, 8)  # the alarm and three more frames, about half a minute
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d), (0, 0, 0))
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))

    def test_the_pause_of_a_new_alarm_counts_after_an_old_unanswered_one(self):
        d = self.limit_one()
        self.frames(d, 5)
        for _ in range(20):
            self.step(d, "printing")
        self.frames(d, 1)  # a new alarm, minutes later
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))

    def test_a_cancel_during_a_pause_for_an_alarm_is_forgotten(self):
        d = self.limit_one()
        self.frames(d, 5)
        self.step(d, "paused")
        self.step(d, "cancelled")
        self.step(d, "printing")
        self.assert_the_one_pause_is_still_there(d)


class Switches(Base):
    def test_the_file_switches_it_off_without_a_restart(self):
        d = self.service()
        self.conf.write_text("off\n", encoding="utf-8")
        self.alarm_and_resume(d)
        self.assertEqual(self.counters(d)[0], 5)
        self.assertEqual(self.frames(d, 1), [(1, 6)])
        self.conf.write_text("on\n", encoding="utf-8")
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertEqual(self.counters(d)[0], 0)

    def test_switched_off_the_limit_holds_nothing_back(self):
        d = self.service()
        for _ in range(3):
            self.alarm_and_resume(d)
        self.conf.write_text("off", encoding="utf-8")
        self.assertEqual(self.frames(d, 5)[-1], (1, 5))
        self.assertEqual(self.messages(d), [])

    def test_the_limit_from_the_file(self):
        self.conf.write_text("# one pause is enough\nlimit=1\n", encoding="utf-8")
        d = self.service()
        self.alarm_and_resume(d)
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))
        self.assertEqual(len(self.messages(d)), 1)
        self.assertIn("1", self.messages(d)[0])

    def test_limit_zero_means_no_limit(self):
        self.conf.write_text("limit=0", encoding="utf-8")
        d = self.service()
        for _ in range(6):
            self.assertEqual(self.alarm_and_resume(d), 5)
        self.assertEqual(self.messages(d), [])

    def test_wrong_words_in_the_file_leave_the_defaults(self):
        self.conf.write_text("limit=many limit=-2 colour=red\x00", encoding="utf-8")
        d = self.service()
        for _ in range(3):
            self.alarm_and_resume(d)
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))

    def test_the_environment_wins_over_the_file(self):
        self.conf.write_text("limit=1", encoding="utf-8")
        self.env["Q2_REARM_LIMIT"] = "2"
        d = self.service()
        for _ in range(2):
            self.alarm_and_resume(d)
        self.assertEqual(self.frames(d, 5)[-1], (0, 5))

    def test_off_by_environment_changes_nothing(self):
        for word in ("off", "0", "no", "false"):
            self.assertFalse(self.hook.install(environ={"Q2_REARM": word}), word)
        d = self.service(install=False)
        self.alarm_and_resume(d)
        self.assertEqual(self.frames(d, 1), [(1, 6)])


class UnexpectedCode(Base):
    """A service that looks different is left exactly as it is, with a warning."""

    def changed(self, old, new, where="post"):
        source = FAKE_POST if where == "post" else FAKE_INTERFACE
        self.assertEqual(source.count(old), 1, old)
        name = "detect_post_deal" if where == "post" else "algo_interface"
        (self.pkg / "src" / (name + ".py")).write_text(source.replace(old, new), encoding="utf-8")
        self.assertTrue(self.hook.install(environ=self.env))
        post = importlib.import_module("src.detect_post_deal")
        for method in ("_DetectPosDeal__video_save_resume", "_DetectPosDeal__video_save_start_all",
                       "_DetectPosDeal__video_save_paused_all"):
            function = post.DetectPosDeal.__dict__.get(method)
            self.assertFalse(hasattr(function, "_q2rearm_original"), method)
        self.assertTrue([w for w in self.warnings() if "q2rearm" in w], self.warnings())
        return post

    def test_a_resume_method_with_another_variable(self):
        post = self.changed("    def __video_save_resume(self):\n",
                            "    def __video_save_resume(self):\n        extra = 1\n")
        d = post.DetectPosDeal(5)
        self.alarm_and_resume(d)
        self.assertEqual(self.frames(d, 1), [(1, 6)])

    def test_a_resume_method_with_another_argument(self):
        self.changed("def __video_save_resume(self):", "def __video_save_resume(self, why=None):")

    def test_a_pause_method_that_does_something_else(self):
        self.changed("        self.pos_video_saver.pause()\n        self.det_video_saver.delete_file(",
                     "        self.pos_video_saver.pause()\n        self.det_video_saver.create_file(")

    def test_a_missing_resume_method(self):
        self.changed("    def __video_save_resume(self):", "    def __video_save_continue(self):")

    def test_a_loop_that_counts_under_another_name(self):
        source = FAKE_POST.replace("frame_scores", "frame_points")
        (self.pkg / "src" / "detect_post_deal.py").write_text(source, encoding="utf-8")
        self.assertTrue(self.hook.install(environ=self.env))
        post = importlib.import_module("src.detect_post_deal")
        self.assertFalse(hasattr(post.DetectPosDeal._DetectPosDeal__video_save_resume, "_q2rearm_original"))
        self.assertTrue(self.warnings())

    def test_a_publisher_with_other_parameters(self):
        self.changed("def algo_interface_set_noodle(self, status, is_noodle):",
                     "def algo_interface_set_noodle(self, is_noodle, status):", where="interface")

    def test_patching_nonsense_never_raises(self):
        for thing in (None, 5, types.ModuleType("src.detect_post_deal"),
                      types.SimpleNamespace(DetectPosDeal=None, algo_if=None)):
            self.assertFalse(self.hook.patch(thing))


class NeverHurtsTheService(Base):
    def test_a_service_object_without_a_counter_is_left_alone(self):
        d = self.service()
        self.frames(d, 5)
        self.step(d, "paused")
        del d.total_conf_count
        self.step(d, "printing")
        self.assertEqual(d.total_detect_find_count, 5)
        self.assertTrue(self.warnings())

    def test_a_message_that_cannot_be_sent_changes_nothing_else(self):
        d = self.service()
        for _ in range(3):
            self.alarm_and_resume(d)

        def broken(method, endpoint, data):
            raise RuntimeError("no Moonraker")

        d.result_manager.client._make_request = broken
        self.assertEqual(self.frames(d, 6)[-1], (0, 6))
        self.assertTrue([w for w in self.warnings() if "message" in w])

    def test_an_error_of_our_own_passes_the_report_on_unchanged(self):
        d = self.service()
        self.frames(d, 4)

        def broken(*args):
            raise RuntimeError("settings")

        self.hook.Settings.read = broken
        self.assertEqual(self.frames(d, 1), [(1, 5)])
        self.step(d, "paused")
        self.step(d, "printing")
        self.assertTrue(self.warnings())

    def test_an_error_of_qidis_publisher_is_not_hidden_and_it_is_called_once(self):
        d = self.service(install=False)
        calls = []

        def failing(status, is_noodle):
            calls.append((status, is_noodle))
            raise ValueError("QIDI's own")

        d.result_manager.algo_interface_set_noodle = failing
        self.assertTrue(self.hook.install(environ=self.env))
        with self.assertRaises(ValueError):
            d._DetectPosDeal__video_save_start_all()
            d.result_manager.algo_interface_set_noodle(1, 5)
        self.assertEqual(calls, [(1, 5)])

    def test_it_says_in_the_log_what_it_does(self):
        d = self.service()
        self.alarm_and_resume(d)
        lines = [r.getMessage() for r in self.records]
        self.assertTrue([line for line in lines if line.startswith("q2rearm: active")], lines)
        self.assertTrue([line for line in lines if "counting starts again" in line], lines)


class ImportHook(Base):
    def test_installing_twice_adds_one_finder(self):
        self.assertTrue(self.hook.install(environ=self.env))
        self.assertFalse(self.hook.install(environ=self.env))
        self.assertEqual(len([f for f in sys.meta_path if getattr(f, "_q2rearm_finder", False)]), 1)

    def test_a_module_that_is_already_there_is_patched_at_once(self):
        d = self.service(install=False)
        self.assertTrue(self.hook.install(environ=self.env))
        self.alarm_and_resume(d)
        self.assertEqual(self.counters(d), (0, 0, 0))

    def test_the_module_keeps_its_own_loader(self):
        self.assertTrue(self.hook.install(environ=self.env))
        post = importlib.import_module("src.detect_post_deal")
        self.assertNotIn("q2rearm", type(post.__spec__.loader).__module__)
        self.assertNotIn("q2rearm", type(post.__loader__).__module__)

    def test_other_modules_and_import_errors_are_left_alone(self):
        (self.pkg / "src" / "broken_one.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
        self.assertTrue(self.hook.install(environ=self.env))
        with self.assertRaises(RuntimeError):
            importlib.import_module("src.broken_one")
        with self.assertRaises(ImportError):
            importlib.import_module("src.no_such_module_here")

    def test_it_lives_beside_the_model_decryption_hook(self):
        other = ROOT / "modules" / "algo-app-stream-decrypt" / "files" / "q2stream" / "__init__.py"
        spec = importlib.util.spec_from_file_location("q2stream_beside", str(other))
        q2stream = importlib.util.module_from_spec(spec)
        os.environ["Q2_STREAM_DECRYPT"] = os.environ["Q2_STREAM_RELEASE"] = "off"
        try:
            spec.loader.exec_module(q2stream)
        finally:
            del os.environ["Q2_STREAM_DECRYPT"], os.environ["Q2_STREAM_RELEASE"]
        (self.pkg / "src" / "detection_deal.py").write_text("class DetectionDeal(object):\n    pass\n",
                                                            encoding="utf-8")
        self.addCleanup(q2stream.uninstall)
        for first, second in ((q2stream, self.hook), (self.hook, q2stream)):
            forget_src()
            self.hook.uninstall()
            q2stream.uninstall()
            self.assertTrue(first.install(environ=self.env if first is self.hook else {}))
            self.assertTrue(second.install(environ=self.env if second is self.hook else {}))
            d = importlib.import_module("src.detect_post_deal").DetectPosDeal(5)
            importlib.import_module("src.detection_deal")
            self.alarm_and_resume(d)
            self.assertEqual(self.counters(d), (0, 0, 0))


class SourceAndModule(unittest.TestCase):
    def test_source_is_python_39_ascii_with_header(self):
        text = SRC.read_text(encoding="utf-8")
        ast.parse(text, feature_version=(3, 9))
        text.encode("ascii")
        self.assertIn("SPDX-License-Identifier: GPL-3.0-or-later", " ".join(text.splitlines()[:3]))

    def test_it_comes_with_every_install(self):
        spec = module_json()
        self.assertEqual(spec["id"], MID)
        self.assertTrue(spec.get("default", True))
        self.assertIn(spec["group"], ("Camera AI", "Printing and movement"))
        self.assertTrue(0 < len(spec["short"]) <= 48, spec["short"])
        self.assertEqual(sorted(spec["restart"]), ["algo_app", "klipper", "qidi-client"])
        self.assertEqual(sorted(spec["files"]), sorted([SCREEN, HOOK, MACROS, CFG]))
        self.assertEqual(spec["files"][HOOK]["source"], "files/q2rearm/__init__.py")

    def test_the_screen_program_loses_one_call_and_only_that(self):
        entry = module_json()["files"][SCREEN]
        self.assertEqual(entry["byte_edits"], [BYTE_EDIT])
        offset, old, new = BYTE_EDIT
        self.assertEqual(bl_target(struct.unpack("<I", bytes.fromhex(old))[0], LOAD_BASE + offset), SET_MUTE_BIT)
        self.assertEqual(struct.unpack("<I", bytes.fromhex(new))[0], NOP)

    def test_the_macro_edit_does_not_hang_on_resume_print(self):
        """Another tree adds a line at the top of RESUME_PRINT: our edit sits in RESUME."""
        (old, new), = module_json()["files"][MACROS]["edits"]
        self.assertNotIn("[gcode_macro RESUME_PRINT]", old)
        self.assertNotIn("params.E", old)
        self.assertIn(CLEAR, new)

    def test_the_new_name_is_ours_and_has_no_digit(self):
        text = (MOD / "files" / "q2_ai_rearm.cfg").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\[(.*)\]", text, re.M), ["gcode_macro " + CLEAR])
        self.assertIsNone(re.search(r"\d", CLEAR))
        for line in text.splitlines():
            if line.strip().startswith(("M118", "RESPOND", "SAVE_VARIABLE")):
                self.assertNotIn(";", line)


@unittest.skipIf(jinja2 is None, "jinja2 not installed")
class ClearMacro(unittest.TestCase):
    @staticmethod
    def render(variables):
        text = (MOD / "files" / "q2_ai_rearm.cfg").read_text(encoding="utf-8").replace("\r\n", "\n")
        body = textwrap.dedent(text.split("gcode:\n", 1)[1])
        env = jinja2.Environment("{%", "%}", "{", "}")
        printer = {"save_variables": types.SimpleNamespace(variables=variables)}
        printer = types.SimpleNamespace(**printer)
        out = env.from_string(body).render(printer=printer)
        return [line.split("#")[0].strip() for line in out.split("\n") if line.split("#")[0].strip()]

    def test_an_old_spaghetti_alarm_is_cleared(self):
        got = self.render({"qdc_ai_error_code": "noodle=6 status=1 time=1790000000"})
        self.assertEqual(got, ["SAVE_VARIABLE VARIABLE=qdc_ai_error_code VALUE='\"noodle=0 status=0\"'"])

    def test_anything_else_is_left_alone(self):
        for variables in ({}, {"qdc_ai_error_code": ""}, {"qdc_ai_error_code": "noodle=0 status=0 time=1"},
                          {"qdc_ai_error_code": "foreign=1 status=1 time=1"}, {"qdc_ai_error_code": None},
                          {"qdc_ai_error_code": 7}):
            self.assertEqual(self.render(variables), [], variables)


class WithQidisFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not firmware.INDEX.is_file():
            raise unittest.SkipTest("QIDI's files are not here")

    @staticmethod
    def built(path):
        """The file as a default install leaves it (without a generated base, which keeps the same places)."""
        chosen = [dict(m, files={path: m["files"][path]}) for m in build.load_modules()
                  if m.get("default", True) and path in m.get("files", {}) and "generator" not in m["files"][path]]
        stock = firmware.extract_many([path])
        files, owners = build.build(chosen, stock_reader=stock.__getitem__, with_sources=False)
        return stock[path], files[path], owners[path]

    def test_no_other_module_writes_where_we_do(self):
        offset = BYTE_EDIT[0]
        for m in build.load_modules():
            if m["id"] == MID:
                continue
            for at, old, _ in m.get("files", {}).get(SCREEN, {}).get("byte_edits", []):
                self.assertFalse(at < offset + 4 and offset < at + len(old) // 2, (m["id"], at))

    def test_the_screen_program_has_the_call_where_we_expect_it(self):
        stock = firmware.extract_many([SCREEN])[SCREEN]
        ours = dict(module_json(), files={SCREEN: module_json()["files"][SCREEN]})
        result = build.build([ours], stock_reader=lambda path: stock, with_sources=False)[0][SCREEN]
        offset, old, new = BYTE_EDIT
        self.assertEqual(stock[offset:offset + 4].hex(), old)
        self.assertEqual(result[offset:offset + 4].hex(), new)
        self.assertEqual(sum(x != y for x, y in zip(stock, result)), sum(
            x != y for x, y in zip(bytes.fromhex(old), bytes.fromhex(new))))
        before = [(at, struct.unpack_from("<I", stock, at)[0]) for at in range(BUTTON - LOAD_BASE, offset, 4)]
        self.assertIn(SEND_RESUME, [bl_target(w, LOAD_BASE + at) for at, w in before if w >> 26 == 0b100101])
        # the bit is set by two buttons only: this one (spaghetti) and the foreign-object window's
        callers = []
        for at in range(0x4A000, 0x360000, 4):
            w = struct.unpack_from("<I", stock, at)[0]
            if w >> 26 == 0b100101 and bl_target(w, LOAD_BASE + at) == SET_MUTE_BIT:
                callers.append(at)
        self.assertEqual(len(callers), 2, [hex(c) for c in callers])
        self.assertIn(offset, callers)

    def test_resume_clears_the_old_alarm_before_it_resumes(self):
        _, result, _ = self.built(MACROS)
        text = result.decode("utf-8").replace("\r\n", "\n")
        body = re.split(r"\n\[", text.split("[gcode_macro RESUME]\n", 1)[1], maxsplit=1)[0]
        lines = [line.split("#")[0].strip() for line in body.split("\n") if line.split("#")[0].strip()]
        paused = next(i for i, line in enumerate(lines) if "is_paused|int == 1" in line)
        self.assertEqual(lines[paused + 1], CLEAR)
        self.assertEqual(lines.count(CLEAR), 1)
        self.assertTrue([line for line in lines[paused + 2:] if "RESUME_PRINT" in line], lines)
        self.assertEqual(text.count(CLEAR), 1)

    def test_resume_clears_with_a_box_without_one_and_with_one_switched_off(self):
        if jinja2 is None:
            self.skipTest("jinja2 is not installed")
        _, result, _ = self.built(MACROS)
        text = result.decode("utf-8").replace("\r\n", "\n")
        body = re.split(r"\n\[", text.split("[gcode_macro RESUME]\n", 1)[1], maxsplit=1)[0]
        template = jinja2.Environment("{%", "%}", "{", "}").from_string(textwrap.dedent(body.split("gcode:\n", 1)[1]))

        def run(box, paused=True, filament=True):
            variables = {"no Box": {"box_count": 0, "enable_box": 0},
                         "Box switched off": {"box_count": 1, "enable_box": 0},
                         "Box switched on": {"box_count": 1, "enable_box": 1}}[box]
            printer = {"pause_resume": types.SimpleNamespace(is_paused=paused),
                       "save_variables": types.SimpleNamespace(variables=types.SimpleNamespace(**variables)),
                       "filament_switch_sensor filament_switch_sensor":
                           types.SimpleNamespace(filament_detected=filament)}
            if box != "no Box":
                printer["box_extras"] = {"present": True}
            lines = template.render(printer=printer).split("\n")
            return [line.split("#")[0].strip() for line in lines if line.split("#")[0].strip()]

        for box, way in RESUME_WAYS.items():
            self.assertEqual(run(box), [CLEAR, way], box)
            self.assertEqual(run(box, paused=False), [], box)
            self.assertEqual(run(box, filament=False)[0], CLEAR, box)


# --- the AI service's own byte code ------------------------------------------------------------------------------

class FactoryProgram(object):
    """Code objects out of QIDI's PyInstaller program. The ARM program itself is never started."""

    def __init__(self, raw):
        at = raw.rfind(b"MEI\x0c\x0b\x0a\x0b\x0e")
        _, total, toc_at, toc_length, version, _ = struct.unpack_from("!8sIIii64s", raw, at)
        assert version == 309
        start = at + 88 - total
        toc = raw[start + toc_at:start + toc_at + toc_length]
        entries, offset = {}, 0
        while offset < len(toc):
            length, where, size, _, packed, _ = struct.unpack_from("!iIIIBc", toc, offset)
            entries[toc[offset + 18:offset + length].rstrip(b"\0").decode()] = (where, size, packed)
            offset += length

        def data(name):
            where, size, packed = entries[name]
            blob = raw[start + where:start + where + size]
            return zlib.decompress(blob) if packed else blob

        self.main = marshal.loads(data("main"))
        self.pyz = data("PYZ.pyz")
        self.modules = dict(marshal.loads(self.pyz[struct.unpack_from("!i", self.pyz, 8)[0]:]))

    def code(self, name):
        _, offset, size = self.modules[name]
        return marshal.loads(zlib.decompress(self.pyz[offset:offset + size]))


class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self, program, names):
        self.program, self.names = program, names

    def find_spec(self, name, path=None, target=None):
        return importlib.util.spec_from_loader(name, self) if name in self.names else None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        exec(self.program.code(module.__name__), module.__dict__)


@unittest.skipUnless(sys.version_info[:2] == (3, 9), "QIDI's byte code needs Python 3.9")
class OriginalByteCode(unittest.TestCase):
    """QIDI's own constructor, main loop and Moonraker client, with q2rearm put in the way the service loads it.
    Camera, model, video files, the printer and HTTP are stand-ins."""

    @classmethod
    def setUpClass(cls):
        if not firmware.INDEX.is_file():
            raise unittest.SkipTest("QIDI's files are not here")
        cls.program = FactoryProgram(firmware.extract_many([ALGO])[ALGO])

    def setUp(self):
        forget_src()
        saved = {n: sys.modules.get(n) for n in ("requests", "numpy", "cv2")}
        self.addCleanup(self.restore, saved)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sent = sent = []

        class Response(object):
            def raise_for_status(self):
                pass

            def json(self):
                return {}

        class Session(object):
            def request(self, method, url, json=None, timeout=None):
                sent.append((method, url, json))
                return Response()

        def package(name, **members):
            module = types.ModuleType(name)
            module.__path__ = []
            module.__dict__.update(members)
            sys.modules[name] = module
            return module

        class VideoSaver(object):
            allow_save_flag = False

            def __init__(self, *args, **kwargs):
                pass

            def save_frame(self, frame):
                pass

            clear_dir_video = create_file = delete_file = pause = stop = release = lambda self, *args: None

        quiet = logging.getLogger("q2rearm-factory")
        quiet.addHandler(logging.NullHandler())
        quiet.propagate = False
        self.errors = errors = []
        handler = logging.Handler(logging.ERROR)
        handler.emit = lambda record: errors.append(record.getMessage())
        quiet.addHandler(handler)
        self.addCleanup(quiet.removeHandler, handler)
        package("requests", Session=Session, exceptions=types.SimpleNamespace(
            ConnectionError=OSError, Timeout=TimeoutError, HTTPError=RuntimeError))
        package("numpy")
        package("cv2")
        package("src")
        package("src.logger_config", get_logger=lambda *args: quiet)
        package("src.video_save", VideoSaver=VideoSaver)
        package("src.pei_detector", pei_box_draw=None)
        package("src.onnx")
        package("src.onnx.utils", draw_init=lambda model: (True, ["noodle"], [(0, 0, 0)]),
                detect_res_deal=lambda result, vis, score, frame: ({"total_score": score}, [], frame),
                layer_compare_diff=None, draw_foreign_check=None)
        self.finder = Finder(self.program, ("src.algo_interface", "src.detect_post_deal"))
        sys.meta_path.append(self.finder)
        self.hook = load_hook("q2rearm_factory")
        self.skipped = 0
        self.conf = Path(self.tmp.name) / "rearm.conf"
        self.assertTrue(self.hook.install(environ={"Q2_REARM_CONF": str(self.conf)}))

    def restore(self, saved):
        self.hook.uninstall()
        sys.meta_path.remove(self.finder)
        forget_src()
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def play(self, steps, conf_count=5):
        """The original constructor and loop over `steps` (printer state, score of a new frame or 0)."""
        ns = types.SimpleNamespace
        post = importlib.import_module("src.detect_post_deal")
        printer_code = [c for c in self.program.code("src.printer_status_control").co_consts
                        if isinstance(c, types.CodeType) and c.co_name == "PrinterStatusControl"][0]
        namespace = {"logger": logging.getLogger("q2rearm-factory"), "__builtins__": __builtins__}
        methods = {c.co_name: types.FunctionType(c, namespace, c.co_name) for c in printer_code.co_consts
                   if isinstance(c, types.CodeType) and c.co_name in ("is_paused", "is_printing_check", "update_status")}
        printer = type("Printer", (), methods)()
        config = ns(com=ns(force_printer_status=False, printer_addr="127.0.0.1", moonraker_port=7125),
                    det=ns(algo_type="onnx", model_path="m", model_name="n", class_vis="[True]", is_pei_check=False,
                           is_foreign_check=False, is_md_check=False, start_layer=1, da=ns(conf_count=conf_count)),
                    vi=ns(is_video_file=False),
                    vo=ns(is_save_raw_video=False, is_save_layer_best_view=False, is_save_detect_video=False,
                          save_detect_pic_to_video=False, vo_videos_customer_dir="c", vo_video_file_dir="v",
                          save_raw_video_interval=1, save_detect_video_interval=1))
        printer.config = config
        printer.dis_status = ns(print_state="standby", current_layer=3)
        printer.is_printing = printer.is_printing_last = False
        printer.is_printing_begin = printer.is_printing_beging_before = False
        cursor = {"at": -1, "frame": 0, "given": -1}
        trace = []

        class Frame(object):
            def copy(self):
                return self

        def result():
            at = cursor["at"]
            score = steps[at][1]
            if score and cursor["given"] != at:
                cursor["given"], cursor["frame"] = at, cursor["frame"] + 1
            elif not score:
                return None
            return {"detect_count": cursor["frame"], "frame": Frame(), "application": "noodle_detection",
                    "results": score, "current_layer": 3, "xyz": {"y": 1.0}}

        class Stop(object):
            def is_set(inner):
                if cursor["at"] >= 0:
                    trace.append((owner.total_detect_find_count, self.reports()[before[0]:]))
                before[0] = len(self.reports())
                cursor["at"] += 1
                if cursor["at"] >= len(steps):
                    return True
                printer.dis_status.print_state = steps[cursor["at"]][0]
                printer.update_status()
                return False

        class NoThread(object):
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

        post.threading = ns(Thread=NoThread, Lock=lambda: __import__("threading").RLock(), Event=Stop,
                            current_thread=lambda: ns(name="test"))
        post.time = ns(time=lambda: 1000.0, sleep=lambda seconds: None, perf_counter=lambda: 1000.0)
        before = [0]
        self.hook._now = lambda: 8.5 * (cursor["at"] + self.skipped)
        owner = post.DetectPosDeal(config, ns(get_detect_result=result, detector=object(), detect_frame_count=0),
                                   printer)
        owner.run()
        self.assertEqual(self.errors, [])
        self.assertEqual(len(trace), len(steps))
        return trace

    def reports(self):
        """(count, status) of every spaghetti report that went to the printer."""
        found = []
        for method, url, data in self.sent:
            m = re.search(r'noodle=(\d+) status=(\d)', (data or {}).get("script", ""))
            if m:
                found.append((int(m.group(1)), int(m.group(2))))
        return found

    def notices(self):
        return [data["script"] for _, _, data in self.sent if (data or {}).get("script", "").startswith("RESPOND")]

    def test_the_program_loads_opencv_before_the_module_we_patch(self):
        import dis
        names = [i.argval for i in dis.get_instructions(self.program.main) if i.opname == "IMPORT_NAME"]
        self.assertLess(names.index("cv2"), names.index("src.detect_post_deal"))
        self.assertLess(names.index("cv2"), names.index("src.detection_deal"))

    def test_ai_libraries_changes_none_of_the_code_we_work_on(self):
        """A default install changes one number in the AI program (MEDIUM needs 8 frames): another module of it."""
        edits = [m for m in build.load_modules() if m["id"] == "ai-libraries"][0]["files"][ALGO]["byte_edits"]
        raw = firmware.extract_many([ALGO])[ALGO]
        installed = FactoryProgram(build.apply_byte_edits(raw, edits, "ai-libraries"))
        changed = sorted(n for n in self.program.modules
                         if self.program.code(n) != installed.code(n))
        self.assertEqual(changed, ["src.moonraker_subscribe"])
        self.assertEqual(self.program.main, installed.main)

    def test_the_original_code_passes_the_shape_check(self):
        post = importlib.import_module("src.detect_post_deal")
        self.assertTrue(hasattr(post.DetectPosDeal._DetectPosDeal__video_save_resume, "_q2rearm_original"))
        self.assertTrue(hasattr(post.DetectPosDeal._DetectPosDeal__video_save_start_all, "_q2rearm_original"))

    def test_three_pauses_then_one_message_in_the_original_loop(self):
        bad, pause, go = ("printing", .5), ("paused", 0), ("printing", 0)
        cycle = [bad] * 5 + [pause, go]
        steps = cycle * 3 + [bad] * 7 + [("complete", 0)] + [bad] * 5
        trace = self.play(steps)
        for number in range(3):
            first = number * 7
            self.assertEqual([c for c, _ in trace[first:first + 5]], [1, 2, 3, 4, 5], number)
            self.assertEqual(trace[first + 4][1], [(5, 1)], number)
            self.assertEqual(trace[first + 6][0], 0, number)
        after = 21
        self.assertEqual([r for i in range(after, after + 7) for r in trace[i][1]],
                         [(n, 0) for n in range(1, 8)])
        self.assertEqual(len(self.notices()), 1)
        self.assertEqual(trace[-1][1], [(5, 1)])  # the next print is watched again

    def test_a_manual_pause_in_the_original_loop_keeps_the_count(self):
        bad, pause, go = ("printing", .5), ("paused", 0), ("printing", 0)
        trace = self.play([bad] * 3 + [pause, go] + [bad] * 2)
        self.assertEqual([c for c, _ in trace], [1, 2, 3, 3, 3, 4, 5])
        self.assertEqual(trace[-1][1], [(5, 1)])

    def test_an_alarm_that_stops_nothing_uses_up_nothing_in_the_original_loop(self):
        self.conf.write_text("limit=1", encoding="utf-8")
        bad, pause, go = ("printing", .5), ("paused", 0), ("printing", 0)
        quiet = [go] * 12  # the print runs on for well over a minute after the alarm
        trace = self.play([bad] * 5 + quiet + [pause, go] + [bad, pause, go] + [bad] * 5)
        self.assertEqual(trace[4][1], [(5, 1)])
        self.assertEqual(trace[18][0], 5)            # the manual pause long after it cleared nothing
        self.assertEqual(trace[19][1], [(6, 1)])     # the next alarm: this one pauses ...
        self.assertEqual(trace[21][0], 0)            # ... and counts
        self.assertEqual(trace[-1][1], [(5, 0)])     # so the limit of one is reached now
        self.assertEqual(len(self.notices()), 1)

    def test_without_the_hook_one_frame_after_the_resume_raises_it_again(self):
        self.conf.write_text("off", encoding="utf-8")
        bad, pause, go = ("printing", .5), ("paused", 0), ("printing", 0)
        trace = self.play([bad] * 5 + [pause, go, bad])
        self.assertEqual(trace[-1], (6, [(6, 1)]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
