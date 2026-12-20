#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""update-notice: every 12 hours asks GitHub for the latest release of this project and, when it is newer than the version
installed on the printer, announces it twice at most (at once and about a day later): the window on the printer screen, a
plain line in the Fluidd console and, when phone-notifications is installed, a phone message. It never downloads or
installs anything. TWEAKED_UPDATE_CHECK (module self-update) has it
announce at once (see Notice.asked). Fluidd also gets a window, twice at most per release: with an Install button (which runs the update module's own
command, after the owner's click) when this release can be installed from Fluidd, without any button and with
"installation requires a computer" when it cannot.

When it starts it also turns Fluidd console filters left by an earlier release of this project into today's (the update
from Fluidd cannot do that itself); see Notice.tidy_console.

What leaves the printer: one HTTPS GET of the public "latest release" address (User-Agent "q2-update-notice"), nothing else.
The message is only built from a tag that is plain digits (x.y.z), so nothing from the internet reaches a G-code line.
Never while a print runs or is paused, and when Moonraker does not answer that counts as "busy". No announcement at night
(20:00-7:00 by the printer's clock): it waits for the morning. This is about this notice only, not about print messages.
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
BUSY_RETRY = 600         # a print is running (or Moonraker is silent, or it is night): ask again in 10 minutes
QUIET_FROM = 20          # no announcement from 20:00 ...
QUIET_UNTIL = 7          # ... until 7:00, by the printer's clock
LOOP_SECONDS = 10
WATCH_SECONDS = 2        # how often the Moonraker log is looked at for somebody opening Fluidd
MOONRAKER_LOG = "/home/qidi/printer_data/logs/moonraker.log"
FILTERS_FILE = Path(__file__).with_name("console_filters.json")  # the project's console filters, as the installer has them
UPDATE_STATE = "/var/lib/q2-update"  # self-update's folder: pending.json there = an update is not finished yet
SETTLE = 4               # seconds between "somebody opened Fluidd" and the window (Fluidd must be listening)
MIN_GAP = 600            # seconds: a page that reconnects soon after a window does not use up the next one
MAX_SHOWS = 2            # windows in Fluidd per release, whatever opened them: the announcement or a visit
MAX_ROUNDS = 2           # announcements (screen, console, phone) per release: at once and once more
ROUND_GAP = 24 * 3600 - 900  # the second one comes about a day after the first (checks are 12 h apart: a little slack)

_TAG = re.compile(r"^v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})$")


def parse_version(text):
    """'v1.4.0' or '1.4.0' -> (1, 4, 0); anything else (also with extra text, a newline inside, a suffix) -> None."""
    if not isinstance(text, str):
        return None
    m = _TAG.match(text.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def text_of(version):
    return ".".join(str(x) for x in version)


def message(latest, current, can_update=False, last=False):
    """The text of the window on the printer screen and of the phone message (a Fluidd console filter hides the red
    console copy of it: see console_line). No semicolon, quote or hash: QIDI's Klipper cuts a G-code line there.
    Two variants only: it can be installed from Fluidd (can_update), or it needs the computer, whatever the reason."""
    if can_update:  # the update module is here, the release carries an update bundle and is not marked for the computer
        text = ("New TWEAKED version %s (currently %s). Open Fluidd and press Install in the window. No window? "
                "Run TWEAKED_UPDATE_CHECK." % (text_of(latest), text_of(current)))
    else:
        text = "New TWEAKED version %s is ready. Attention: installation requires a computer." % text_of(latest)
    return text + (" Last reminder." if last else "")


def console_line(latest, current, can_update=False, last=False):
    """The line for Fluidd's console: a plain one. Red there is for errors, and an update is not one. It must not
    contain the words of the red copy ('New TWEAKED version'), which the console filter hides."""
    if can_update:
        text = ("Tweaked update: version %s is ready (currently %s). Open Fluidd and press Install in the window. No window? "
                "Run TWEAKED_UPDATE_CHECK." % (text_of(latest), text_of(current)))
    else:
        text = "Tweaked update: version %s is ready. Attention: installation requires a computer." % text_of(latest)
    return text + (" Last reminder." if last else "")


def window(latest, current, shown=None, can_update=True):
    """The question in Fluidd's window with two buttons: the same one the updater opens (q2_update.offer).
    shown = how many windows this release has had already (0 = this is the first): the text then says what happens
    when it is closed. No semicolon, quote or hash in any line: QIDI's Klipper cuts a G-code line there.
    Without can_update: the same window with the owner's sentence and no button at all (Fluidd's own X closes it)."""
    if not can_update:
        return ['action:prompt_begin Tweaked update',
                'action:prompt_text New version %s is ready. Attention: installation requires a computer.'
                % text_of(latest),
                'action:prompt_show']
    lines = ['action:prompt_begin Tweaked update',
             'action:prompt_text New version %s is ready (you have %s). Install it now? The printer must be idle.'
             % (text_of(latest), text_of(current))]
    if shown == 0:
        lines.append('action:prompt_text If you close this window you get one more reminder, then no more.')
    elif shown is not None:
        lines.append('action:prompt_text Last reminder. After this there are no more windows for this version. '
                     'TWEAKED_UPDATE_CHECK opens this window again any time.')
    return lines + ['action:prompt_button Install|TWEAKED_UPDATE CONFIRM=YES|primary',
                    'action:prompt_footer_button Not now|TWEAKED_UPDATE_LATER',
                    'action:prompt_show']


def local_hour():
    return time.localtime().tm_hour


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10) as resp:
        resp.read()


def _post_script(moonraker, script):
    _post_json(moonraker + "/printer/gcode/script", {"script": script})


class Notice:
    def __init__(self, release_url=RELEASE_URL, moonraker=MOONRAKER, state_dir=STATE_DIR, clock=time.monotonic,
                 moonraker_log=MOONRAKER_LOG, wall=time.time, filters_file=FILTERS_FILE, update_state=UPDATE_STATE):
        self.filters_file = Path(filters_file)
        self.update_state = Path(update_state)
        self.tidied = False
        self.release_url = release_url
        self.moonraker = moonraker
        self.dir = Path(state_dir)
        self.next_fetch = clock() + FIRST_DELAY
        self.next_busy = 0
        self.pending = None
        self.bundle = False
        self.pc_only = False  # the release (or one the printer skipped) can only be installed from the computer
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
        self.pc_only = False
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
            names = {"q2-update2-%s.%s" % (text_of(found), end) for end in ("manifest.json", "manifest.json.sig", "zip")}
            assets = data.get("assets") if isinstance(data.get("assets"), list) else []
            self.bundle = names <= {a.get("name") for a in assets if isinstance(a, dict)}
            if self.bundle:
                self.pc_only = self._needs_pc(assets, found)
        return found

    def _needs_pc(self, assets, found):
        """Does the release's manifest list a release newer than the one installed (the release itself or one the
        printer skipped) as one only the computer can install? Only this one yes/no is read: it decides which words
        and buttons the window gets (a wrong answer can hide Install, never install anything), and the updater
        itself checks the signed manifest again before it changes a file. Anything unreadable: no (as before)."""
        have = self.installed()
        name = "q2-update2-%s.manifest.json" % text_of(found)
        try:
            url = next(a["browser_download_url"] for a in assets if isinstance(a, dict) and a.get("name") == name)
            listed = _get_json(url, 10).get("needs_pc")
            if have is None or not isinstance(listed, dict):
                return False
            return any((parse_version(v) or (0, 0, 0)) > have for v in listed)
        except Exception:
            return False

    def is_quiet(self):
        hour = local_hour()
        return hour >= QUIET_FROM or hour < QUIET_UNTIL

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
        offer = self._offer()
        last = bool(offer and offer["version"] == latest and offer["rounds"] >= 1)  # this is the second round
        can_update = self._can_update(self.bundle, self.pc_only)
        self._send(latest, current, can_update, last)
        if offer is None or offer["version"] != latest:
            offer = None
        shown = offer["shown"] if offer else None
        windows = 0
        if shown is None or shown < MAX_SHOWS:
            try:
                self._open_window(latest, current, shown, can_update)
                windows = 1
            except Exception:
                pass  # the console line says what to do
        (self.dir / "announced").write_text(text_of(latest) + "\n", encoding="utf-8")
        if offer is not None:
            now = self.wall()
            self._save_offer(dict(offer, rounds=offer["rounds"] + 1, round_at=now, shown=offer["shown"] + windows,
                                  last=now if windows else offer["last"]))

    def _send(self, latest, current, can_update, last):
        """The news on the printer screen, in the console and on the phone."""
        text = message(latest, current, can_update, last)
        # the red 'error' line is what makes the window on the printer screen (the console filter hides its copy there)
        _post_script(self.moonraker, 'RESPOND TYPE=error MSG="%s"' % text)  # raises: nothing is marked as done
        try:
            _post_script(self.moonraker, 'RESPOND MSG="%s"' % console_line(latest, current, can_update, last))
        except Exception:
            pass  # the screen and the phone are the news; the console line is a bonus
        try:
            if self.has_phone_module():
                t = "\t"
                # when it can be installed, the window's two buttons: phone-notifications' listener acts on their words
                buttons = ["Install=update install", "Not now=update later"] if can_update else ["", ""]
                fields = ["New Tweaked version", text, "3", "", "", ""] + buttons + [""]
                _post_script(self.moonraker, "RUN_SHELL_COMMAND CMD=q2_notify PARAMS=\"--tsv '%s'\"" % t.join(fields))
        except Exception:
            pass  # the phone message is a bonus; the screen already got the news

    def asked(self):
        """TWEAKED_UPDATE_CHECK: the update module found a newer signed release and left "X.Y.Z 0" (1: only the computer
        can install it) in the file "ask". The owner asked, so it is told now in all the places of the automatic
        announcement: at any hour, however often it was told before, and it uses up none of the two reminders. During a
        print only the window in Fluidd (the screen is left alone). The file is removed once the news is out: while it
        stays, the update module takes it that nobody did it and shows its own window. Returns what happened."""
        ask = self.dir / "ask"
        try:
            words = ask.read_text(encoding="utf-8", errors="replace").split()
        except OSError:
            return "none"
        if (self.dir / "disabled").exists():
            return "off"
        latest = parse_version(words[0]) if words else None
        current = self.installed()
        result = "nothing"
        if latest is not None and current is not None and latest > current:
            can_update = self._can_update(True, words[1:] == ["1"])
            try:
                if self.busy():
                    self._open_window(latest, current, None, can_update)
                    result = "window-only"
                else:
                    self._send(latest, current, can_update, False)
                    result = "announced"
                    try:
                        self._open_window(latest, current, None, can_update)
                    except Exception:
                        pass  # the console line says what to do
            except Exception:
                return "failed"
        try:
            ask.unlink()
        except OSError:
            pass
        return result

    def _can_update(self, bundle, pc_only):
        """Can this release be installed from Fluidd here? If not, for whatever reason, it needs the computer."""
        return bool(bundle and not pc_only and self.has_object("gcode_macro TWEAKED_UPDATE"))

    def _open_window(self, latest, current, shown, can_update):
        for line in window(latest, current, shown, can_update):
            _post_script(self.moonraker, 'RESPOND TYPE=command MSG="%s"' % line)

    # --- the window when somebody opens Fluidd --------------------------------------------------------------------
    def _offer(self):
        """What waits to be installed: {'version': (X, Y, Z), 'bundle': can it be installed from Fluidd, 'shown': windows
        shown when somebody opened Fluidd, 'last': when (seconds), 'rounds': announcements made, 'round_at': when}, or
        None. The file of the older version (no 'rounds') counts one round as done when it announced this release."""
        try:
            data = json.loads((self.dir / "offer.json").read_text(encoding="utf-8"))
            version = parse_version(data["version"])
            if not version:
                return None
            rounds = data.get("rounds")
            if rounds is None:
                rounds = 1 if self._read("announced") == text_of(version) else 0
            return {"version": version, "shown": int(data["shown"]), "last": float(data["last"]),
                    "rounds": int(rounds), "round_at": float(data.get("round_at") or self.wall()),
                    "bundle": bool(data.get("bundle", True)), "pc": bool(data.get("pc", False))}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _save_offer(self, offer):
        body = json.dumps({"version": text_of(offer["version"]), "bundle": offer["bundle"], "shown": offer["shown"],
                           "last": offer["last"], "rounds": offer["rounds"], "round_at": offer["round_at"],
                           "pc": offer["pc"]})
        tmp = self.dir / "offer.json.tmp"
        tmp.write_text(body + "\n", encoding="utf-8")
        tmp.replace(self.dir / "offer.json")

    def _remember_offer(self, found, current):
        """After a look at GitHub: keep the counts while the same release waits, start them for a new one, forget them
        when nothing newer waits."""
        old = self._offer()
        if found is not None and found > current:
            if old is None or old["version"] != found:
                done = self._read("announced") == text_of(found)  # announced by the older version of this program
                self._save_offer({"version": found, "bundle": self.bundle, "shown": 0, "last": 0.0,
                                  "rounds": 1 if done else 0, "round_at": self.wall() if done else 0.0,
                                  "pc": self.pc_only})
            elif old["bundle"] != self.bundle or old["pc"] != self.pc_only:
                self._save_offer(dict(old, bundle=self.bundle, pc=self.pc_only))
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
        """Called every few seconds. Somebody opened Fluidd while an announced release waits: open the window, if it has
        not had its two (never closer than MIN_GAP to the last one, never during a print). Returns what happened."""
        if (self.dir / "disabled").exists():
            return "off"
        offer = self._offer()
        installed = self.installed()
        if (offer is None or installed is None or offer["version"] <= installed
                or offer["rounds"] < 1):  # not announced yet (a print was running): the announcement comes first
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
            self.show_at = now + SETTLE
            return "settling"
        if now < self.show_at:
            return "settling"
        self.show_at = None
        try:
            self._open_window(offer["version"], installed, offer["shown"], self._can_update(offer["bundle"], offer["pc"]))
            self._save_offer(dict(offer, shown=offer["shown"] + 1, last=self.wall()))
        except Exception:
            return "show-failed"
        return "shown"

    # --- Fluidd's console filters ----------------------------------------------------------------------------------
    def tidy_console(self):
        """Turn console filters an earlier release left in Fluidd's settings into today's. Returns "tidied", "nothing"
        (nothing of an earlier release there), "later" (an update is not finished, or Moonraker does not answer yet) or
        "done" (settled since this service started: nothing more is asked)."""
        if self.tidied:
            return "done"
        try:
            wanted = json.loads(self.filters_file.read_text(encoding="utf-8"))
            import console_filters  # lies next to this program on the printer
        except (OSError, ValueError, ImportError):
            self.tidied = True
            return "nothing"
        if (self.update_state / "pending.json").exists():
            return "later"  # it may still be taken back
        try:
            data = _get_json(self.moonraker + "/server/database/item?namespace=fluidd&key=console.consoleFilters", 5)
            saved = data["result"]["value"]
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                return "later"
            saved = None  # Fluidd has no saved filters
        except Exception:
            return "later"
        new = console_filters.merged(json.dumps(saved), wanted) if console_filters.outdated(saved, wanted) else None
        if new is None:
            self.tidied = True
            return "nothing"
        try:
            _post_json(self.moonraker + "/server/database/item",
                       {"namespace": "fluidd", "key": "console.consoleFilters", "value": new})
        except Exception:
            return "later"
        self.tidied = True
        return "tidied"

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
            if found is None or found <= current:
                return "up-to-date"
            offer = self._offer()
            if offer is None or offer["rounds"] >= MAX_ROUNDS:
                return "up-to-date"  # told twice: whoever ignored both does not want it
            if offer["rounds"] >= 1 and self.wall() - offer["round_at"] < ROUND_GAP:
                return "up-to-date"  # the second round comes about a day after the first
            self.pending = found
        if now < self.next_busy:
            return "waiting"
        if self.is_quiet():
            self.next_busy = now + BUSY_RETRY
            return "quiet"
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
               env.get("Q2_UPDATE_DIR", STATE_DIR), update_state=env.get("Q2_UPDATE_STATE", UPDATE_STATE))
    last = None
    next_step = 0
    while True:
        now = time.monotonic()
        if now >= next_step:
            next_step = now + LOOP_SECONDS
            try:
                if n.tidy_console() == "tidied":
                    print("q2-update-notice: console filters of an earlier release replaced", flush=True)
            except Exception as exc:  # cosmetic: never stop the notices for it
                n.tidied = True
                print("q2-update-notice: console filters left as they are (%s)" % exc.__class__.__name__, flush=True)
            result = n.step(now)
            if result != last and result not in ("waiting", "up-to-date"):
                print("q2-update-notice: %s" % result, flush=True)
            last = result
        try:
            asked = n.asked()
            if asked != "none" and asked != "off":
                print("q2-update-notice: asked by hand, %s" % asked, flush=True)
        except Exception as exc:
            print("q2-update-notice: the request could not be followed (%s)" % exc.__class__.__name__, flush=True)
        try:
            shown = n.watch(now)
            if shown in ("shown", "show-failed"):
                print("q2-update-notice: window %s" % shown, flush=True)
        except Exception as exc:  # the window is a bonus: never stop the loop for it
            print("q2-update-notice: watch failed (%s)" % exc.__class__.__name__, flush=True)
        time.sleep(WATCH_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
