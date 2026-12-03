# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""q2rearm - the camera AI of the QIDI Q2 (service algo_app) counts spaghetti from zero after a resume, written for
Python 3.9.

Installed as <algo_app>/_internal/cv2/q2rearm/__init__.py. OpenCV's own loader (cv2/__init__.py) imports every
sub-folder of the cv2 package at the very end of `import cv2`; the service's start script imports cv2 before its own
modules, so this file runs before QIDI's `src.detect_post_deal` exists. No file of QIDI's or of OpenCV's is changed.
(OpenCV's loader catches only ImportError from here: nothing in this file may raise.)

The problem: the service adds up the frames with spaghetti and their points from the start of a print and never takes
anything away. It reports an alarm ("status=1") with every further bad frame once the sum is reached. QIDI's screen
program hides that by ignoring every report after "Continue Printing", so a print is paused for spaghetti only once.
The module ai-spaghetti-rearm takes that muting out of the screen program, and this file does the service's part:

  * When a print is resumed from a pause that an alarm went before, the counters are set to zero (what QIDI does at
    the start of a print): the next pause needs the full number of bad frames again.
  * Such a pause uses up one of LIMIT (3) per print only when it really was the alarm's own: the service saw the print
    pause within PAUSE_WINDOW (60 s) of the first alarm and then saw it go on. An alarm the print did not stop for uses
    up nothing.
  * With LIMIT pauses used up, further alarms are not passed on (the report goes out with status=0), and one message in
    the console says so. A new print starts from zero.
  * A pause with no alarm in the 60 s before it (a pause by hand, filament) clears nothing.

It works on four places of QIDI's code, by their names: DetectPosDeal.__video_save_start_all (called when a print
starts), DetectPosDeal.__video_save_paused_all (called when the print is seen to pause),
DetectPosDeal.__video_save_resume (called when a paused print goes on) and the method
result_manager.algo_interface_set_noodle(status, is_noodle) of the object the main loop reports through.

Safety:
  * Nothing is patched unless these places still look like the ones this was written for (their parameters and the
    names the main loop uses). A new QIDI version that changed them is left alone, with a warning in the log.
  * An error of our own never reaches the service: the report goes out unchanged and a warning is logged.
  * QIDI's own methods are always called, and their errors are theirs.

Settings (all optional). Environment variables of the service:
    Q2_REARM=off         do not touch anything (read once, when the service starts; also 0 / no / false)
    Q2_REARM_LIMIT=N     pauses for spaghetti per print, 0 = no limit (default 3)
    Q2_REARM_CONF        path of the file below (default /etc/q2-ai-rearm.conf)
A file /etc/q2-ai-rearm.conf (not installed by the module; made by hand) is read each time it is needed, so it works
without a restart. Words separated by spaces, commas or lines; "#" starts a comment:
    off                  the counters and the reports are left as QIDI has them (also: on)
    limit=N              as Q2_REARM_LIMIT (the environment wins)
Note: with the screen program patched and this file switched off, every further bad frame after a resume pauses the
print again. To get QIDI's behaviour back, uninstall the module.

The log lines go to the logger "app.q2rearm", a child of QIDI's logger "app" (file /var/log/algo_app/app_*.log).
"""
import logging
import os
import sys
import threading
import time

LOGGER_NAME = "app.q2rearm"
TARGET = "src.detect_post_deal"
DEFAULT_LIMIT = 3
MAX_LIMIT = 100
PAUSE_WINDOW = 60  # seconds from an alarm to a pause that can be its own (the screen pauses at once; a frame ~9 s)
DEFAULT_CONF = "/etc/q2-ai-rearm.conf"
OFF_WORDS = ("off", "0", "no", "false", "disable", "disabled")
ON_WORDS = ("on", "1", "yes", "true", "enable", "enabled")
NOTICE = ("Tweaked AI: spaghetti reported again. This print was already paused %d time(s) for spaghetti, so it is "
          "not paused for it any more. Look at the print.")

START = "_DetectPosDeal__video_save_start_all"
PAUSED = "_DetectPosDeal__video_save_paused_all"
RESUME = "_DetectPosDeal__video_save_resume"
PUBLISH = "algo_interface_set_noodle"
COUNTERS = ("total_detect_find_count", "total_conf_count", "frame_scores")
HISTORY = "history_frames"

# What QIDI's code looks like (from the service's own byte code): names each of the methods uses.
START_NAMES = frozenset(("det_video_saver", "allow_save_flag", "clear_dir_video", "create_file"))
PAUSED_NAMES = frozenset(("layer_video_saver", "det_video_saver", "vi_video_saver", "pos_video_saver", "pause",
                          "delete_file"))
RESUME_NAMES = frozenset(("det_video_saver", "create_file", "config", "vo", "vo_videos_customer_dir"))
RUN_NAMES = frozenset(COUNTERS + (HISTORY, "clear", "conf_count", "result_manager", PUBLISH, START, PAUSED, RESUME,
                                  "is_paused", "is_printing"))
PUBLISH_PARAMETERS = ("self", "status", "is_noodle")
_now = time.monotonic  # the tests put their own clock here


def _log():
    return logging.getLogger(LOGGER_NAME)


def _say(level, *message):
    """Log without ever raising."""
    try:
        getattr(_log(), level)(*message)
    except Exception:
        pass


def _limit(text):
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if 0 <= value <= MAX_LIMIT else None


class Settings(object):
    """The off switch and the limit: defaults, then the file, then the environment."""

    def __init__(self, environ=None):
        source = os.environ if environ is None else environ
        self.conf_path = source.get("Q2_REARM_CONF") or DEFAULT_CONF
        self.env_off = str(source.get("Q2_REARM", "")).strip().lower() in OFF_WORDS
        self.env_limit = _limit(source.get("Q2_REARM_LIMIT"))

    def read(self):
        """(enabled, limit) as they are now."""
        try:
            with open(self.conf_path, "r") as handle:
                text = handle.read(4096)
        except (OSError, ValueError):  # no file (the normal case), or not readable text
            text = ""
        enabled, limit = True, DEFAULT_LIMIT
        for line in text.splitlines():
            for word in line.split("#", 1)[0].replace(",", " ").split():
                key, equals, value = word.partition("=")
                key = key.lower()
                if not equals:
                    if key in OFF_WORDS:
                        enabled = False
                    elif key in ON_WORDS:
                        enabled = True
                elif key == "limit" and _limit(value) is not None:
                    limit = _limit(value)
        if self.env_limit is not None:
            limit = self.env_limit
        return enabled, limit


class State(object):
    """What is remembered about one print of one detection object."""

    def __init__(self, settings):
        self.settings = settings
        self.new_print()

    def new_print(self):
        self.pauses = 0      # pauses that alarms really caused in this print
        self.told = False    # the message about the limit was sent
        self.forget()

    def forget(self):
        """Nothing is waiting for a pause or a resume."""
        self.first = None     # when the latest unbroken row of alarms began (None: no alarm is waiting for a pause)
        self.last = None      # when its latest alarm came
        self.paused = False   # the print was seen to pause and not yet to go on
        self.follows = False  # an alarm goes with this pause: count from zero at the resume
        self.counts = False   # ... and the pause is that alarm's own: it uses up one of the limit

    def alarm(self):
        """An alarm is about to be reported. True when it must not be passed on."""
        enabled, limit = self.settings.read()
        if enabled and limit and self.pauses >= limit:
            return True
        if self.paused:
            self.follows = True  # a late frame: the print is paused already
            return False
        now = _now()
        if self.last is None or now - self.last > PAUSE_WINDOW:
            self.first = now
        self.last = now
        return False

    def pause_seen(self):
        """The print is seen to pause. It is an alarm's own pause when it came soon after the first alarm of a row;
        alarms that went on for longer than that were evidently not pausing the print."""
        if self.paused:
            return
        now = _now()
        self.paused = True
        self.follows = self.last is not None and now - self.last <= PAUSE_WINDOW
        self.counts = self.follows and now - self.first <= PAUSE_WINDOW
        self.first = self.last = None

    def tell(self, manager):
        """Once per print: say in the console that the alarm is no longer passed on. Never raises."""
        if self.told:
            return
        self.told = True
        try:
            _say("info", "q2rearm: the alarm is not passed on, this print was paused %d time(s) for spaghetti",
                 self.pauses)
            manager.client._make_request("POST", "/printer/gcode/script",
                                         {"script": 'RESPOND MSG="%s"' % (NOTICE % self.pauses)})
        except Exception as exc:
            _say("warning", "q2rearm: could not send the message to the console: %r", exc)

    def resumed(self, detection):
        """The paused print goes on: if an alarm went with the pause, count from zero again."""
        follows, counts = self.follows, self.counts
        self.forget()
        if not follows:
            return
        enabled, limit = self.settings.read()
        if not enabled:
            return
        missing = [name for name in COUNTERS if not hasattr(detection, name)]
        history = getattr(detection, HISTORY, None)
        if missing or not callable(getattr(history, "clear", None)):
            _say("warning", "q2rearm: the detection object lacks %s, nothing is cleared",
                 ", ".join(missing) or HISTORY)
            return
        if counts:
            self.pauses += 1
        for name in COUNTERS:
            setattr(detection, name, 0)
        history.clear()
        _say("info", "q2rearm: print resumed after %s (%d of %s used), counting starts again from zero",
             "a pause for a spaghetti alarm" if counts else "a pause that the alarm did not cause", self.pauses,
             limit or "no limit")


def _publisher(state, manager, original):
    """Stands in for result_manager.algo_interface_set_noodle(status, is_noodle)."""

    def algo_interface_set_noodle(*args, **kwargs):
        hold = False
        try:
            if (args[0] if args else kwargs.get("status")) == 1:
                hold = state.alarm()
        except Exception as exc:
            _say("warning", "q2rearm: error of our own, the report is passed on unchanged: %r", exc)
        if not hold:
            return original(*args, **kwargs)
        if args:
            args = (0,) + args[1:]
        else:
            kwargs = dict(kwargs, status=0)
        result = original(*args, **kwargs)
        state.tell(manager)
        return result

    algo_interface_set_noodle._q2rearm_state = state
    algo_interface_set_noodle._q2rearm_original = original
    return algo_interface_set_noodle


def _state_of(detection, settings):
    """The State of this detection object, with its reports going through it."""
    state = getattr(detection, "_q2rearm", None)
    if state is None:
        state = State(settings)
        detection._q2rearm = state
    manager = detection.result_manager
    current = getattr(manager, PUBLISH)
    if getattr(current, "_q2rearm_state", None) is not state:
        manager.algo_interface_set_noodle = _publisher(state, manager, getattr(current, "_q2rearm_original", current))
    return state


def _start_method(original, settings):
    def video_save_start_all(self, *args, **kwargs):
        try:
            _state_of(self, settings).new_print()
        except Exception as exc:
            _say("warning", "q2rearm: error at the start of a print, QIDI's behaviour stays: %r", exc)
        return original(self, *args, **kwargs)

    video_save_start_all._q2rearm_original = original
    return video_save_start_all


def _pause_method(original, settings):
    def video_save_paused_all(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        try:
            _state_of(self, settings).pause_seen()
        except Exception as exc:
            _say("warning", "q2rearm: error at a pause, nothing will be cleared for it: %r", exc)
        return result

    video_save_paused_all._q2rearm_original = original
    return video_save_paused_all


def _resume_method(original, settings):
    def video_save_resume(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        try:
            _state_of(self, settings).resumed(self)
        except Exception as exc:
            _say("warning", "q2rearm: error at a resume, nothing is cleared: %r", exc)
        return result

    video_save_resume._q2rearm_original = original
    return video_save_resume


def _has(function, parameters, names):
    code = getattr(function, "__code__", None)
    if code is None or code.co_argcount != len(parameters):
        return False
    return tuple(code.co_varnames[:len(parameters)]) == parameters and names <= set(code.co_names)


def _what_differs(module):
    """None when QIDI's code is the one this was written for, else the first place that is not."""
    members = module.DetectPosDeal.__dict__
    for name, names in ((START, START_NAMES), (PAUSED, PAUSED_NAMES), (RESUME, RESUME_NAMES)):
        function = members.get(name)
        if not _has(function, ("self",), names) or function.__code__.co_varnames != ("self",):
            return "DetectPosDeal." + name
    if not _has(members.get("run"), ("self",), RUN_NAMES):
        return "DetectPosDeal.run"
    publish = module.algo_if.DetectionResultManager.__dict__.get(PUBLISH)
    if not _has(publish, PUBLISH_PARAMETERS, frozenset()):
        return "DetectionResultManager." + PUBLISH
    return None


def patch(module, settings=None):
    """Wrap the three methods in QIDI's module. True when done now; False when not (already done, not the code this was
    written for, or any problem - this function never raises)."""
    try:
        cls = getattr(module, "DetectPosDeal", None)
        if cls is None:
            return False
        if getattr(cls.__dict__.get(RESUME), "_q2rearm_original", None) is not None:
            return False
        settings = settings or Settings()
        differs = _what_differs(module)
        if differs is not None:
            _say("warning", "q2rearm: %s is not what this was written for, not patched: after a resume every bad frame "
                 "can pause the print again until the module ai-spaghetti-rearm is updated or removed", differs)
            return False
        wrapped = [(name, wrap(cls.__dict__[name], settings))
                   for name, wrap in ((START, _start_method), (PAUSED, _pause_method), (RESUME, _resume_method))]
        for name, method in wrapped:
            setattr(cls, name, method)
        enabled, limit = settings.read()
        _say("info", "q2rearm: active - after a resume from a spaghetti alarm the AI counts from zero, %s",
             ("switched off by %s" % settings.conf_path) if not enabled else
             ("at most %d such pause(s) per print" % limit) if limit else "no limit of pauses")
        return True
    except Exception as exc:
        _say("warning", "q2rearm: not patched: %r", exc)
        return False


class _Loader(object):
    """Stands in for the real loader of src.detect_post_deal for the moment of its import: runs the real one, then
    patches. It puts the real loader back into the module before running it, so the module never keeps us."""

    def __init__(self, real, settings):
        self._real = real
        self._settings = settings

    def create_module(self, spec):
        create = getattr(self._real, "create_module", None)
        return create(spec) if create is not None else None

    def exec_module(self, module):
        real = self._real
        try:
            module.__spec__.loader = real
            module.__loader__ = real
        except Exception:
            pass
        real.exec_module(module)
        patch(module, self._settings)

    def __getattr__(self, name):
        return getattr(self._real, name)


class _Finder(object):
    _q2rearm_finder = True

    def __init__(self, settings):
        self._settings = settings
        self._local = threading.local()

    def find_spec(self, fullname, path=None, target=None):
        if fullname != TARGET or getattr(self._local, "busy", False):
            return None
        self._local.busy = True
        try:
            spec = None
            for finder in list(sys.meta_path):
                if finder is self:
                    continue
                find = getattr(finder, "find_spec", None)
                if find is None:
                    continue
                spec = find(fullname, path, target)
                if spec is not None:
                    break
        finally:
            self._local.busy = False
        if spec is not None and spec.loader is not None and hasattr(spec.loader, "exec_module"):
            spec.loader = _Loader(spec.loader, self._settings)
        return spec


def install(environ=None):
    """Put the finder in place (and patch QIDI's module at once if it was imported already). True when done now;
    False when not (switched off, already there, or any problem - this function never raises)."""
    try:
        settings = Settings(environ)
        if settings.env_off:
            return False
        if any(getattr(finder, "_q2rearm_finder", False) for finder in sys.meta_path):
            return False
        sys.meta_path.insert(0, _Finder(settings))
        module = sys.modules.get(TARGET)
        if module is not None:
            if getattr(module, "DetectPosDeal", None) is None:
                _say("warning", "q2rearm: %s was being imported already, not patched", TARGET)
            else:
                patch(module, settings)
        return True
    except Exception as exc:
        _say("warning", "q2rearm: not installed: %r", exc)
        return False


def uninstall():
    """Take the finder out again (the tests use this; the service never does)."""
    sys.meta_path[:] = [finder for finder in sys.meta_path if not getattr(finder, "_q2rearm_finder", False)]


install()
