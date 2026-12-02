#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""update-notice: every 12 hours asks GitHub for the latest release of this project and, when it is newer than the version
installed on the printer, shows ONE message per release (red line in the Fluidd console, the window on the printer screen
and, when phone-notifications is installed, a phone message). It never downloads or installs anything. With the
self-update module and a release that carries an update bundle, it also opens a window in Fluidd with an Install button
(which runs the update module's own command, after the owner's click).

What leaves the printer: one HTTPS GET of the public "latest release" address (User-Agent "q2-update-notice"), nothing else.
The message is only built from a tag that is plain digits (x.y.z), so nothing from the internet reaches a G-code line.
Never while a print runs or is paused, and when Moonraker does not answer that counts as "busy".
Off switch: create the file "disabled" in the state folder (Q2_UPDATE_DIR, default /var/lib/q2-update-notice).
Python 3.9, standard library only.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RELEASE_URL = "https://api.github.com/repos/muchak1994-lpg/qidi-q2-0204-tweaked/releases/latest"
MOONRAKER = "http://127.0.0.1:7125"
STATE_DIR = "/var/lib/q2-update-notice"
USER_AGENT = "q2-update-notice"
FIRST_DELAY = 300        # seconds after the service starts before the first look
CHECK_EVERY = 12 * 3600  # one request every 12 hours
RETRY_FETCH = 3600       # GitHub did not answer: try again in an hour
BUSY_RETRY = 600         # a print is running (or Moonraker is silent): ask again in 10 minutes
LOOP_SECONDS = 10
WATCH_SECONDS = 2        # how often the Moonraker log is looked at for somebody opening Fluidd
MOONRAKER_LOG = "/home/qidi/printer_data/logs/moonraker.log"
SETTLE = 4               # seconds between "somebody opened Fluidd" and the window (Fluidd must be listening)
MIN_GAP = 600            # seconds: a page that reconnects soon after a window does not use up the next one
MAX_SHOWS = 2            # windows per release when Fluidd is opened; after that only the red console line

_TAG = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})$")


def parse_version(text):
    """'v1.4.0' or '1.4.0' -> (1, 4, 0); anything else (also with extra text, a newline inside, a suffix) -> None."""
    if not isinstance(text, str):
        return None
    m = _TAG.match(text.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def text_of(version):
    return ".".join(str(x) for x in version)


def message(latest, current, can_update=False):
    if can_update:  # the self-update module is installed and the release carries an update bundle
        return ("New TWEAKED version %s (currently %s). Open Fluidd and press Install in the window, or run "
                "TWEAKED_UPDATE_CHECK." % (text_of(latest), text_of(current)))
    return ("New TWEAKED version %s (currently %s). Download and install with the help of a computer."
            % (text_of(latest), text_of(current)))


def window(latest, current, shown=None):
    """The question in Fluidd's window with two buttons: the same one the updater opens (q2_update.offer).
    shown = how many times the window has been opened for this release when somebody opened Fluidd (0 = the first
    time): the text then says what happens when it is closed. No semicolon, quote or hash in any line: QIDI's Klipper
    cuts a G-code line there."""
    lines = ['action:prompt_begin Tweaked update',
             'action:prompt_text New version %s is ready (you have %s). Install it now? The printer must be idle.'
             % (text_of(latest), text_of(current))]
    if shown == 0:
        lines.append('action:prompt_text If you close this window it comes back one more time when you open Fluidd again.')
    elif shown is not None:
        lines.append('action:prompt_text Last reminder. After this only the red line in the console stays. '
                     'TWEAKED_UPDATE_CHECK opens this window again any time.')
    return lines + ['action:prompt_button Install|TWEAKED_UPDATE CONFIRM=YES|primary',
                    'action:prompt_footer_button Not now|TWEAKED_UPDATE_LATER',
                    'action:prompt_show']


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_script(moonraker, script):
    body = json.dumps({"script": script}).encode("utf-8")
    req = urllib.request.Request(moonraker + "/printer/gcode/script", data=body,
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp.read()


class Notice:
    def __init__(self, release_url=RELEASE_URL, moonraker=MOONRAKER, state_dir=STATE_DIR, clock=time.monotonic,
                 moonraker_log=MOONRAKER_LOG, wall=time.time):
        self.release_url = release_url
        self.moonraker = moonraker
        self.dir = Path(state_dir)
        self.next_fetch = clock() + FIRST_DELAY
        self.next_busy = 0
        self.pending = None
        self.bundle = False
        self.log_path = Path(moonraker_log)
        self.wall = wall
        self.show_at = None
        self.log_ino, self.log_pos = self._log_end()  # visits from before the service started do not count

    # --- small helpers -------------------------------------------------------------------------------------------
    def _read(self, name):
        try:
            return (self.dir / name).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def installed(self):
        return parse_version(self._read("VERSION"))

    def latest(self):
        """The newest published release as a tuple, or None (drafts, pre-releases and odd tags do not count);
        raises when GitHub cannot be reached. self.bundle: it carries the files the update from Fluidd needs."""
        self.bundle = False
        try:
            data = _get_json(self.release_url, 10)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:  # no release at all: not a failure, look again at the usual time
                return None
            raise
        if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
            return None
        found = parse_version(data.get("tag_name"))
        if found is not None:
            names = {"q2-update-%s.%s" % (text_of(found), end) for end in ("manifest.json", "manifest.json.sig", "zip")}
            assets = data.get("assets") if isinstance(data.get("assets"), list) else []
            self.bundle = names <= {a.get("name") for a in assets if isinstance(a, dict)}
        return found

    def busy(self):
        try:
            q = _get_json(self.moonraker + "/printer/objects/query?print_stats", 5)
            state = q["result"]["status"]["print_stats"]["state"]
        except Exception:
            return True
        return state in ("printing", "paused")

    def has_object(self, name):
        try:
            return name in _get_json(self.moonraker + "/printer/objects/list", 5)["result"]["objects"]
        except Exception:
            return False

    def has_phone_module(self):
        return self.has_object("gcode_macro _TWEAKED_NOTIFY")

    def announce(self, latest, current):
        can_update = self.bundle and self.has_object("gcode_macro TWEAKED_UPDATE")
        text = message(latest, current, can_update)
        _post_script(self.moonraker, 'RESPOND TYPE=error MSG="%s"' % text)  # raises: nothing is marked as done
        try:
            if self.has_phone_module():
                t = "\t"
                _post_script(self.moonraker, "RUN_SHELL_COMMAND CMD=q2_notify PARAMS=\"--tsv 'New Tweaked version%s%s%s3%s'\""
                             % (t, text, t, t * 6))
        except Exception:
            pass  # the phone message is a bonus; the screen already got the news
        if can_update:
            try:
                for line in window(latest, current):
                    _post_script(self.moonraker, 'RESPOND TYPE=command MSG="%s"' % line)
            except Exception:
                pass  # the red line says what to do
        (self.dir / "announced").write_text(text_of(latest) + "\n", encoding="utf-8")

    # --- the window when somebody opens Fluidd --------------------------------------------------------------------
    def _offer(self):
        """{'version': (X, Y, Z), 'shown': n, 'last': seconds} of the release that can be installed from Fluidd, or None."""
        try:
            data = json.loads((self.dir / "offer.json").read_text(encoding="utf-8"))
            version = parse_version(data["version"])
            return {"version": version, "shown": int(data["shown"]), "last": float(data["last"])} if version else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_offer(self, version, shown, last):
        body = json.dumps({"version": text_of(version), "shown": shown, "last": last})
        tmp = self.dir / "offer.json.tmp"
        tmp.write_text(body + "\n", encoding="utf-8")
        tmp.replace(self.dir / "offer.json")

    def _remember_offer(self, found, current):
        """After a look at GitHub: keep the count of windows while the same release waits, start it for a new one,
        forget it when there is nothing to install from Fluidd."""
        old = self._offer()
        if found is not None and found > current and self.bundle:
            if old is None or old["version"] != found:
                self._save_offer(found, 0, 0.0)
        elif old is not None:
            try:
                (self.dir / "offer.json").unlink()
            except OSError:
                pass

    def _log_end(self):
        try:
            st = self.log_path.stat()
            return st.st_ino, st.st_size
        except OSError:
            return None, 0

    def _visits(self):
        """How many web clients identified themselves to Moonraker since the last look (Fluidd does that right after
        it connects). The log is rotated at midnight: a different file or a shorter one is read from its start."""
        ino, size = self._log_end()
        if ino is None:
            self.log_ino, self.log_pos = None, 0
            return 0
        if ino != self.log_ino or size < self.log_pos:
            self.log_ino, self.log_pos = ino, 0
        if size - self.log_pos > 2000000:  # a huge backlog: only the end matters
            self.log_pos = size - 65536
        try:
            with open(self.log_path, "rb") as f:
                f.seek(self.log_pos)
                data = f.read(max(0, size - self.log_pos))
        except OSError:
            return 0
        self.log_pos += len(data)
        text = data.decode("utf-8", "replace")
        return sum(1 for line in text.splitlines() if "Client Identified" in line and "Type: web" in line)

    def watch(self, now):
        """Called every few seconds. Somebody opened Fluidd while a release waits: open the window (twice at most per
        release, never closer than MIN_GAP to the last one, never during a print). Returns what happened."""
        if (self.dir / "disabled").exists():
            return "off"
        offer = self._offer()
        installed = self.installed()
        if offer is None or installed is None or offer["version"] <= installed:
            self._visits()
            self.show_at = None
            return "no-offer"
        if self.show_at is None:
            if not self._visits():
                return "no-client"
            if offer["shown"] >= MAX_SHOWS:
                return "limit"
            if self.wall() - offer["last"] < MIN_GAP:
                return "gap"
            if self.busy():
                return "busy"
            if not self.has_object("gcode_macro TWEAKED_UPDATE"):
                return "no-updater"
            self.show_at = now + SETTLE
            return "settling"
        if now < self.show_at:
            return "settling"
        self.show_at = None
        try:
            for line in window(offer["version"], installed, offer["shown"]):
                _post_script(self.moonraker, 'RESPOND TYPE=command MSG="%s"' % line)
            self._save_offer(offer["version"], offer["shown"] + 1, self.wall())
        except Exception:
            return "show-failed"
        return "shown"

    # --- one decision --------------------------------------------------------------------------------------------
    def step(self, now):
        if (self.dir / "disabled").exists():
            return "off"
        current = self.installed()
        if current is None:
            return "no-version"
        if self.pending is not None and self.pending <= current:
            self.pending = None  # the owner installed it in the meantime
            return "up-to-date"
        if self.pending is None:
            if now < self.next_fetch:
                return "waiting"
            try:
                found = self.latest()
            except Exception:
                self.next_fetch = now + RETRY_FETCH
                return "fetch-failed"
            self.next_fetch = now + CHECK_EVERY
            self._remember_offer(found, current)
            if found is None or found <= current or text_of(found) == self._read("announced"):
                return "up-to-date"
            self.pending = found
        if now < self.next_busy:
            return "waiting"
        if self.busy():
            self.next_busy = now + BUSY_RETRY
            return "busy"
        try:
            self.announce(self.pending, current)
        except Exception:
            self.next_busy = now + BUSY_RETRY
            return "announce-failed"
        self.pending = None
        return "announced"


def main(environ=None):
    env = os.environ if environ is None else environ
    n = Notice(env.get("Q2_UPDATE_URL", RELEASE_URL), env.get("Q2_UPDATE_MOONRAKER", MOONRAKER),
               env.get("Q2_UPDATE_DIR", STATE_DIR))
    last = None
    next_step = 0
    while True:
        now = time.monotonic()
        if now >= next_step:
            next_step = now + LOOP_SECONDS
            result = n.step(now)
            if result != last and result not in ("waiting", "up-to-date"):
                print("q2-update-notice: %s" % result, flush=True)
            last = result
        try:
            shown = n.watch(now)
            if shown in ("shown", "show-failed"):
                print("q2-update-notice: window %s" % shown, flush=True)
        except Exception as exc:  # the window is a bonus: never stop the loop for it
            print("q2-update-notice: watch failed (%s)" % exc.__class__.__name__, flush=True)
        time.sleep(WATCH_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
