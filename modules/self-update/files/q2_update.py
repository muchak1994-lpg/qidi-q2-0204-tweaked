#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""self-update: install a newer Tweaked release on the printer itself, started from Fluidd.

Runs as root, only on a request file: written by a Fluidd macro when the owner asks, or at the start of the printer
by the unit q2-update-resume when an update is not finished.
    q2_update.py serve      process the request files (what the systemd path unit starts)
Python 3.9, standard library plus the installer files that are installed next to this script.

At the start of the printer, an unfinished update is finished or undone by itself only while Klipper is in error or
shut down (nothing can print then, and the macros do not work). With a ready Klipper the owner is told to run it.

What an update does, in order (nothing on the printer changes before step 5):
  1. an earlier update that still waits for a restart, or was cut off, is finished or undone first
  2. the newest published release is asked for; its manifest is believed only after its Ed25519 signature is checked
     with the public key installed with this module
  3. the printer must be idle, on the firmware the release is for, with enough free disk space; the zip is downloaded
     to the disk and must have the size and SHA-256 the signed manifest names
  4. all or nothing: when a part of the release cannot be installed here (a module in a state this update does not
     know, and with it every module that shares a QIDI code file with it; a module new to every install that only the
     installer on the PC can add, see printer_can_add in tools/install.py; a release marked for the computer),
     nothing is changed and the owner is sent to the installer on the PC
  5. the old files are saved and the new ones written with the installer's own code (tools/install.py), module actions
     run and services restart - never while a print runs: then the files stay and the restart waits for the next run
  6. Klipper must be ready again; if not, or if anything fails after step 5 began, the saved files of this run are put
     back. After a finished update nothing of it is left on the printer except the new files and
     modules.json in the state folder: the list of installed modules, which the uninstall from the PC reads.
"""
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ed25519  # noqa: E402

RELEASE_URL = "https://api.github.com/repos/muchak1994-lpg/qidi-q2-0204-tweaked/releases/latest"
DOWNLOAD_PREFIX = "https://github.com/muchak1994-lpg/qidi-q2-0204-tweaked/releases/download/"
LIB = "/usr/local/lib/q2-update"
STATE = "/var/lib/q2-update"
NOTICE_STATE = "/var/lib/q2-update-notice"  # update-notice's folder (it runs as the user qidi)
HANDOVER_WAIT = 20  # seconds: update-notice looks every 2 s
PHONE_SEND = "/home/qidi/q2-notify/q2_notify_send.sh"  # phone-notifications' sender
MOONRAKER = "http://127.0.0.1:7125"
USER_AGENT = "q2-update"
SELF = "self-update"
HOST = "this-printer"
MB = 1024 * 1024
MAX_MANIFEST = 8 * MB
MAX_ZIP = 300 * MB
MAX_CHANGED = 64 * MB  # the new files are held in memory while they are written: more goes with the PC installer
DISK_SPARE = 200 * MB  # free space left over after the download (backups and temporary copies need some of it)
KLIPPER_WAIT = 240  # seconds: QIDI's Klipper needed about 90 s to be ready again after a restart
_VERSION = re.compile(r"^(\d{1,4})\.(\d{1,4})\.(\d{1,4})$")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


class UpdateError(Exception):
    pass


def parse_version(text):
    m = _VERSION.match(text.strip()) if isinstance(text, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


def version_text(version):
    return ".".join(str(x) for x in version)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def safe(text):
    """Only characters that cannot break a G-code RESPOND line."""
    return re.sub(r"[^A-Za-z0-9 .,:()_/=+%-]", "", str(text))


def clean(text):
    return safe(text)[:200]


def first_line(exc):
    lines = str(exc).splitlines()
    return lines[0] if lines else exc.__class__.__name__


def odd_path(path):
    return (not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or posixpath.normpath(path) != path or any(c in path for c in "\x00\n\r\\"))


def restarts_klipper(modules):
    return any("klipper" in m.get("restart", []) for m in modules)


class Updater:
    def __init__(self, printer, public_key, fetch=None, download=None, say=None, state=STATE, lib=LIB,
                 release_url=RELEASE_URL, prefix=DOWNLOAD_PREFIX, sleep=time.sleep, free_space=None,
                 install=None, firmware=None, max_changed=MAX_CHANGED):
        import install as _install
        import firmware as _firmware
        self.install = install or _install
        self.firmware = firmware or _firmware
        self.p = printer
        self.public = public_key
        self._fetch = fetch or self._http
        self._download = download or self._http_to_file
        self.say = say or (lambda text: print(text, flush=True))
        self.state = Path(state)
        self.pending_file = self.state / "pending.json"
        self.lib = lib
        self.release_url = release_url
        self.prefix = prefix
        self.sleep = sleep
        self.free_space = free_space or (lambda path: shutil.disk_usage(path).free)
        self.max_changed = max_changed

    # --- network -------------------------------------------------------------------------------------------------
    @staticmethod
    def _http(url, limit):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read(limit + 1)
        if len(data) > limit:
            raise UpdateError("the download is larger than allowed")
        return data

    @staticmethod
    def _http_to_file(url, target, limit):
        """Download to a file in pieces; returns (SHA-256, size). The zip never has to fit into memory."""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        digest, size = hashlib.sha256(), 0
        with urllib.request.urlopen(req, timeout=60) as resp, open(str(target), "wb") as out:
            for block in iter(lambda: resp.read(MB), b""):
                size += len(block)
                if size > limit:
                    raise UpdateError("the download is larger than announced")
                digest.update(block)
                out.write(block)
        return digest.hexdigest(), size

    def _get(self, url, limit):
        try:
            return self._fetch(url, limit)
        except UpdateError:
            raise
        except Exception as exc:
            raise UpdateError("the download failed: %s" % first_line(exc))

    # --- the release ---------------------------------------------------------------------------------------------
    def installed_version(self):
        data = self.p.read(self.lib + "/VERSION")
        return parse_version(data.decode("utf-8", "replace")) if data else None

    def _have(self):
        have = self.installed_version()
        if have is None:
            raise UpdateError("the installed version is not known (no %s/VERSION)" % self.lib)
        return have

    def _need_key(self):
        if self.public == bytes(32):
            raise UpdateError("this copy has no release key yet, so it cannot update itself: use the installer on the PC")

    def release(self):
        """(version, assets) of the newest published release; None when there is none."""
        try:
            data = json.loads(self._fetch(self.release_url, MAX_MANIFEST).decode("utf-8"))
        except UpdateError:
            raise
        except Exception as exc:  # 404 (no release yet), no network, rubbish
            if getattr(exc, "code", None) == 404:
                return None
            raise UpdateError("cannot reach the release address: %s" % first_line(exc))
        if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
            return None
        version = parse_version(str(data.get("tag_name", "")).lstrip("v"))
        return None if version is None else (version, data.get("assets") or [])

    def signed(self, version, assets):
        """(manifest, addresses) of a release, believed only after the signature is checked."""
        text = version_text(version)
        # "update2": from 1.5.0 on. The updater up to 1.4.6 would install such a release only in part; under these
        # names it finds nothing, changes nothing, and its notice asks for the computer.
        names = {"manifest": "q2-update2-%s.manifest.json" % text, "sig": "q2-update2-%s.manifest.json.sig" % text,
                 "zip": "q2-update2-%s.zip" % text}
        urls = {}
        for asset in assets:
            for kind, name in names.items():
                if isinstance(asset, dict) and asset.get("name") == name:
                    url = asset.get("browser_download_url", "")
                    if not isinstance(url, str) or not url.startswith(self.prefix):
                        raise UpdateError("an asset address is not from this project's releases")
                    urls[kind] = url
        if set(urls) != set(names):
            raise UpdateError("the release %s has no complete update bundle (manifest, signature and zip)" % text)
        body = self._get(urls["manifest"], MAX_MANIFEST)
        signature = self._get(urls["sig"], 1024)
        if not ed25519.verify(self.public, body, signature):
            raise UpdateError("the signature of release %s is not valid: nothing was changed" % text)
        manifest = json.loads(body.decode("ascii"))
        if manifest.get("format") != 1 or manifest.get("version") != text:
            raise UpdateError("the manifest does not match its release")
        self._check_names(manifest)
        return manifest, urls

    @staticmethod
    def _check_names(manifest):
        paths = set(manifest.get("files", {})) | set(manifest.get("originals", {})) | set(manifest.get("since", {}))
        paths |= {d.get("path") for d in manifest.get("dropped", [])}
        for module in manifest.get("modules", []):
            if not isinstance(module, dict) or not _ID.match(str(module.get("id", ""))):
                raise UpdateError("the manifest holds an odd module name")
            paths |= set(module.get("files", {}))
        if any(odd_path(path) for path in paths):
            raise UpdateError("the manifest holds an odd file name")
        size = manifest.get("zip", {}).get("size")
        if not isinstance(size, int) or not 0 < size <= MAX_ZIP:
            raise UpdateError("the manifest names an odd zip size")

    def check(self):
        """(new version, installed version) when a newer, signed release is published; otherwise None.
        self.for_computer: that release, or one the printer skipped, can only be installed with the computer."""
        self.for_computer = False
        have = self._have()
        self._need_key()
        found = self.release()
        if found is None or found[0] <= have:
            return None
        manifest, _ = self.signed(*found)
        self.for_computer = any(parse_version(v) > have for v in (manifest.get("needs_pc") or {}))
        return manifest["version"], have

    # --- before anything changes ---------------------------------------------------------------------------------
    def preflight(self, manifest):
        if manifest["firmware"] != self.firmware.VERSION:
            raise UpdateError("release %s is for QIDI firmware %s, this printer has %s: update the printer first"
                              % (manifest["version"], manifest["firmware"], self.firmware.VERSION))
        try:
            self.install.check_printer(self.p)
        except self.install.InstallError as exc:
            raise UpdateError(first_line(exc))
        self.state.mkdir(parents=True, exist_ok=True)
        need, free = manifest["zip"]["size"] + DISK_SPARE, self.free_space(str(self.state))
        if free < need:
            raise UpdateError("not enough free space on the printer: %d MB needed, %d MB free"
                              % (need // MB + 1, free // MB))

    def get_zip(self, manifest, url):
        folder = self.state / "download"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / ("q2-update2-%s.zip" % manifest["version"])
        wanted = manifest["zip"]
        try:
            digest, size = self._download(url, target, wanted["size"])
        except UpdateError:
            self._unlink(target)
            raise
        except Exception as exc:
            self._unlink(target)
            raise UpdateError("the download failed: %s" % first_line(exc))
        if size != wanted["size"] or digest != wanted["sha256"]:
            self._unlink(target)
            raise UpdateError("the downloaded file is not the one the manifest names")
        return target

    # --- what is installed here ----------------------------------------------------------------------------------
    @staticmethod
    def _pc_only(module):
        """Modules only the PC installer can handle: generated files, the screen program, the PC's time zone."""
        if module.get("generate") or any("generator" in s for s in module.get("files", {}).values()):
            return True
        return any(a and a[0] in ("pc-timezone", "timezone") for a in module.get("actions", []))

    def _byte_state(self, path, edits):
        try:
            with open(self.p._real(path), "rb") as f:
                seen = []
                for offset, old_hex, new_hex in edits:
                    f.seek(offset)
                    seen.append((f.read(len(old_hex) // 2).hex(), old_hex.lower(), new_hex.lower()))
        except OSError:
            return "foreign", "%s is missing" % path
        if all(have == new for have, _, new in seen):
            return "installed", ""
        if all(have == old for have, old, _ in seen):
            return "needed", ""
        return "foreign", "%s is in a state this update does not know" % path

    def _strip_config(self, data, editors):
        """Take our lines out of a configuration file, newest module first, as the installer does; also which modules'
        lines were there."""
        build, found = self.install.build, set()
        for mid, spec in reversed(editors):
            for edits in [spec["edits"]] + spec.get("previous", []):
                try:
                    data = build.apply_edits(data, [[new, old] for old, new in reversed(edits)], mid, any_eol=True)
                except build.BuildError:
                    continue
                found.add(mid)
                break
        return data, found

    def _original(self, data, candidates, wanted):
        """(QIDI's original, modules whose changes were in `data`), or None when taking out our changes does not give
        QIDI's file. Tries every module and every released version of its changes."""
        build, seen = self.install.build, set()

        def walk(data, left):
            digest = sha256(data)
            if digest == wanted:
                return data, frozenset()
            if (digest, left) in seen:
                return None
            seen.add((digest, left))
            for mid in reversed(left):
                for edits in candidates[mid]:
                    if not edits:
                        continue
                    try:
                        stripped = build.apply_edits(data, [[new, old] for old, new in reversed(edits)], mid)
                    except (build.BuildError, UnicodeDecodeError):
                        continue
                    found = walk(stripped, tuple(x for x in left if x != mid))
                    if found:
                        return found[0], found[1] | {mid}
            return None

        return walk(data, tuple(candidates))

    def classify(self, manifest, have):
        """(installed, left alone, code files, configuration files). Reads files; changes nothing.

        installed: {id: module}; left alone: {id: reason}; code: {path: (original, present, editors)} for QIDI code files
        in a known state; configuration files: {path: [(id, spec)]}."""
        modules = manifest["modules"]
        history, stock, since = manifest.get("history", {}), manifest.get("stock_index", {}), manifest.get("since", {})
        states = {m["id"]: [] for m in modules if not self._pc_only(m)}

        def note(mid, state, why=""):
            if mid in states:
                states[mid].append((state, why))

        def new_here(mid, path):  # a change this release brought: the installed one could not have it
            first = parse_version(since.get(path, {}).get(mid))
            return first is not None and first > have

        own = {}  # {id: states of its files that are ours as a whole}: they show whether the module is here at all
        shipped = sorted(manifest["files"])
        digests = self.p.sha_many(shipped)
        for path in shipped:  # files that are ours as a whole (and library files)
            info, digest = manifest["files"][path], digests[path]
            if digest is None:
                state = ("new", "")
            elif digest == info["sha256"] or digest in history.get(path, []):
                state = ("installed", "")
            elif digest == stock.get(path, {}).get("sha256"):
                state = ("needed", "")  # still QIDI's file: only the PC installer replaces those
            else:
                state = ("foreign", "%s is not a file of this project" % path)
            for mid in info["modules"]:
                note(mid, *state)
                own.setdefault(mid, set()).add(state[0])

        originals = manifest.get("originals", {})
        configs, changers = {}, {}
        for module in modules:
            for path, spec in module.get("files", {}).items():
                if spec.get("byte_edits"):
                    note(module["id"], *self._byte_state(path, spec["byte_edits"]))
                if not spec.get("edits") or "source" in spec:
                    continue
                if path in originals:
                    changers.setdefault(path, []).append((module["id"], spec))
                elif spec.get("base") == "printer":
                    configs.setdefault(path, []).append((module["id"], spec))
                else:
                    note(module["id"], "foreign", "the release names no original for %s" % path)

        for path, editors in sorted(configs.items()):
            data = self.p.read(path)
            if data is None:
                for mid, _ in editors:
                    note(mid, "foreign", "%s is missing" % path)
                continue
            work, found = self._strip_config(data, editors)
            for mid, spec in editors:
                try:
                    applied = self.install.build.apply_edits(work, spec["edits"], mid, any_eol=True)
                except self.install.build.BuildError:
                    note(mid, "foreign", "%s: its lines are not found (changed by hand?)" % path)
                    continue
                if mid in found:
                    note(mid, "installed")
                    work = applied
                else:
                    note(mid, "new" if new_here(mid, path) else "needed")

        code = {}
        for path in sorted(originals):
            editors = changers.get(path, [])
            gone = {d["id"]: d["versions"] for d in manifest.get("dropped", []) if d["path"] == path}
            candidates = dict(gone)  # the search tries the last ones first: today's modules before dropped changes
            candidates.update((mid, [spec["edits"]] + spec.get("previous", [])) for mid, spec in editors)
            data = self.p.read(path)
            found = None if data is None else self._original(data, candidates, originals[path])
            if found is None:
                why = "%s is missing" % path if data is None else "%s is changed in a way this update does not know" % path
                for mid in candidates:
                    note(mid, "foreign", why)
                continue
            original, present = found
            for mid, _ in editors:
                note(mid, "installed" if mid in present else ("new" if new_here(mid, path) else "needed"))
            for mid in gone:
                if mid in present:
                    note(mid, "installed")
            code[path] = (original, present, editors)

        installed, left = {}, {}
        for module in modules:
            mid = module["id"]
            kinds = {s for s, _ in states.get(mid, [])}
            if "installed" not in kinds and mid in own and own[mid] <= {"new", "needed"}:
                continue  # none of its own files is here: not installed, whatever became of the lines it would edit
            if "foreign" in kinds:
                left[mid] = next(why for s, why in states[mid] if s == "foreign")
            elif "installed" not in kinds:
                continue  # not installed here: not ours to add (the PC installer asks the questions)
            elif "needed" in kinds:
                left[mid] = "partly installed: finish it with the installer on the PC"
            else:
                installed[mid] = module

        added = manifest.get("added", {})
        self.added_now = []  # modules new to every install that this update puts on the printer
        for module in modules:
            mid = module["id"]
            first = parse_version(added.get(mid))
            kinds = {s for s, _ in states.get(mid, [])}
            if (first and first > have and kinds and kinds <= {"new", "needed"}
                    and self.install.printer_can_add(module, stock)):
                installed[mid] = module
                self.added_now.append(mid)

        while True:
            self._share_fate(installed, left, code)
            problem = self._cannot_build(installed, code, configs)
            if problem is None:
                return installed, left, code, configs
            mid, why = problem
            del installed[mid]
            left[mid] = why

    def _share_fate(self, installed, left, code):
        """A QIDI code file is built from its original: if a change in it stays as it is, nothing in it may change."""
        again = True
        while again:
            again = False
            for path, (_, present, editors) in code.items():
                staying = sorted(mid for mid in present if mid not in installed)
                if not staying:
                    continue
                for mid in sorted({m for m, _ in editors} | present):
                    if mid in installed:
                        del installed[mid]
                        left[mid] = "shares %s with %s, which stays as it is" % (path, staying[0])
                        again = True

    def _cannot_build(self, installed, code, configs):
        """(module, reason) for the first module whose changes do not fit, or None."""
        build = self.install.build
        for path, (original, _, editors) in sorted(code.items()):
            data = original
            for mid, spec in editors:
                if mid in installed:
                    try:
                        data = build.apply_edits(data, spec["edits"], mid)
                    except build.BuildError:
                        return mid, "its change does not fit %s" % path
        for path, editors in sorted(configs.items()):
            mine = [installed[mid] for mid, _ in editors if mid in installed]
            if not mine:
                continue
            data = self.p.read(path)
            data = self.install.strip_config_edits(data, mine, path)
            for module in mine:
                try:
                    data = self.install.apply_config_edits(data, [module], path)
                except build.BuildError:
                    return module["id"], "its lines do not fit %s" % path
        return None

    def code_changes(self, installed, code):
        """[(path, new content, kind, modules)] for QIDI code files."""
        changes = []
        for path, (original, present, editors) in sorted(code.items()):
            mine = [(mid, spec) for mid, spec in editors if mid in installed]
            owners = [mid for mid, _ in mine] + sorted(m for m in present if m in installed and m not in dict(mine))
            if not owners:
                continue
            data = original
            for mid, spec in mine:
                data = self.install.build.apply_edits(data, spec["edits"], mid)
            if data != self.p.read(path):
                changes.append((path, data, "upgrade", owners))
        return changes

    def selection(self, manifest, installed, code_changes, zip_path):
        """(modules for the installer, (files, owners)): the installer's own shape. Only files that change are read."""
        selected = []
        for module in manifest["modules"]:
            if module["id"] in installed:
                files = {path: spec for path, spec in module.get("files", {}).items()
                         if spec.get("base") == "printer" and spec.get("edits")}
                selected.append(dict(json.loads(json.dumps(module)), files=json.loads(json.dumps(files))))
        files, owners = {}, {}
        for module in selected:
            for path in module["files"]:
                files[path] = b""  # the installer edits the printer's own copy
                owners.setdefault(path, []).append(module["id"])
        changed = []
        for path, info in sorted(manifest["files"].items()):
            mine = [m["id"] for m in selected if m["id"] in info["modules"]]
            if mine and self.p.sha(path) != info["sha256"]:
                changed.append((path, info, mine))
        size = sum(info["size"] for _, info, _ in changed) + sum(len(new) for _, new, _, _ in code_changes)
        if size > self.max_changed:
            raise UpdateError("%d MB of files change, more than the printer should hold in memory: use the installer "
                              "on the PC" % (size // MB + 1))
        with zipfile.ZipFile(str(zip_path)) as zf:
            for path, info, mine in changed:
                name = "files/" + path.lstrip("/")
                try:
                    entry = zf.getinfo(name)
                except KeyError:
                    raise UpdateError("%s is missing in the zip" % path)
                data = zf.read(name) if entry.file_size == info["size"] else None
                if data is None or sha256(data) != info["sha256"]:
                    raise UpdateError("%s in the zip is not what the manifest says" % path)
                files[path] = data
                owners[path] = mine
        return selected, (files, owners)

    # --- the whole thing -----------------------------------------------------------------------------------------
    @contextmanager
    def _installer_data(self, history, stock_index):
        """The installer reads the project's files for these two; here the signed manifest gives them."""
        install, firmware = self.install, self.firmware
        old = (install.load_history, firmware.load_index)
        install.load_history = lambda: history
        firmware.load_index = lambda: {"files": stock_index}
        try:
            yield
        finally:
            install.load_history, firmware.load_index = old

    def run_update(self):
        """A result text. Raises UpdateError when the update could not be done (nothing changed, or it was undone)."""
        notes = []
        if self.pending_file.is_file():
            notes.append(self.finish_pending())
        self._cleanup()
        notes.append(self._update())
        return " ".join(notes)

    def _update(self):
        have = self._have()
        self._need_key()
        found = self.release()
        if found is None:
            return "No newer release is published."
        if found[0] <= have:
            return "Already up to date (%s)." % version_text(have)
        manifest, urls = self.signed(*found)
        self.preflight(manifest)
        self.whole(manifest, have)  # before the download: a release for the computer is not fetched at all
        self.say("Tweaked update %s: downloading..." % manifest["version"])
        zip_path = self.get_zip(manifest, urls["zip"])
        try:
            return self._apply(manifest, have, zip_path)
        finally:
            self._unlink(zip_path)
            self._rmdir(zip_path.parent)

    def whole(self, manifest, have):
        """(modules installed here, code files) of a release that can be installed completely; otherwise UpdateError
        and nothing changes. An update in part left printers with old and new modules side by side (5.12.2026)."""
        version = manifest["version"]
        # {release: why} of every release that could only be installed from the PC: one that was skipped counts too.
        missed = sorted((parse_version(v), why) for v, why in (manifest.get("needs_pc") or {}).items()
                        if parse_version(v) > have)
        if missed:
            raise UpdateError("use the installer on the PC for release %s, nothing was changed: %s"
                              % (version, missed[-1][1]))
        installed, left, code, _ = self.classify(manifest, have)
        if SELF not in installed:
            raise UpdateError("the update from Fluidd cannot update itself here (%s): use the installer on the PC"
                              % left.get(SELF, "not installed"))
        added = manifest.get("added", {})
        for module in manifest["modules"]:
            mid = module["id"]
            first = parse_version(added.get(mid))
            if mid not in installed and mid not in left and module.get("default", True) and first and first > have:
                left[mid] = "new in this release"
        if left:
            for mid in sorted(left):
                self.say("Tweaked update: %s cannot be updated from Fluidd (%s)." % (mid, left[mid]))
            raise UpdateError("use the installer on the PC for release %s, nothing was changed. In the way: %s"
                              % (version, ", ".join(sorted(left))))
        return installed, code

    def _apply(self, manifest, have, zip_path):
        installed, code = self.whole(manifest, have)  # again: the download took a while
        # modules that left the project: do_install takes their files off (only versions of ours, after its idle check)
        self.install.RETIRED = tuple(manifest.get("retired") or ())
        edited = self.code_changes(installed, code)
        selected, built = self.selection(manifest, installed, edited, zip_path)
        with self._installer_data(manifest.get("history", {}), manifest.get("stock_index", {})):
            try:
                changes = self.install.plan(self.p, selected, built=built)
            except self.install.InstallError as exc:
                raise UpdateError(" ".join(str(exc).splitlines()[:2]))
            for path, _, kind, _ in changes:
                if kind == "replace":
                    raise UpdateError("%s is still QIDI's original: use the installer on the PC" % path)
            changes.extend(edited)
            changes.sort(key=lambda c: c[0] == self.lib + "/VERSION")  # last: until then the old version is installed
            if self.added_now:
                self.say("Tweaked update: New in this release: %s." % ", ".join(sorted(self.added_now)))
            self.say("Tweaked update %s: %d file(s) change." % (manifest["version"], len(changes)))
            waiting = self._install(manifest, selected, changes)
        if waiting:
            return waiting
        return "Tweaked %s installed: %d file(s) changed." % (manifest["version"], len(changes))

    def _install(self, manifest, selected, changes):
        """Write, restart, wait. Returns a text when the restart has to wait, None when everything is done."""
        touched = sorted({mid for _, _, _, mids in changes for mid in mids})
        defs = [{"id": m["id"], "files": {}, "restart": m.get("restart", []), "actions": m.get("actions", [])}
                for m in selected if m["id"] in touched]
        (self.state / "run").mkdir(parents=True, exist_ok=True)
        run = Path(tempfile.mkdtemp(prefix="run-", dir=str(self.state / "run")))
        pending = {"stage": "installing", "version": manifest["version"], "run": run.name, "modules": touched,
                   "defs": defs, "list": {"modules": [m["id"] for m in selected], "added": sorted(self.added_now)}}
        self._save_pending(pending)
        try:
            self.install.do_install(self.p, selected, changes, HOST, backups=run, resumed=set())
        except self.install.PrinterBusy as exc:
            record = self._record(run)
            written = record and any(e.get("installed") or e.get("pending") for e in record[1]["files"].values())
            if not written:
                self._forget(run)
                raise UpdateError("the printer is busy (%s): nothing was changed. Try again when it is idle."
                                  % first_line(exc))
            if self._all_written(record):
                self._save_pending(dict(pending, stage="restart"))
                return ("Tweaked %s: the new files are in place, the restart waits because the printer is busy. After "
                        "the print run TWEAKED_UPDATE CONFIRM=YES." % pending["version"])
            raise self._take_back(pending, "the update")
        except Exception as exc:
            self.say("Tweaked update failed: %s - putting the old files back." % first_line(exc))
            raise self._take_back(pending, "the update")
        if restarts_klipper(defs):
            try:
                self.wait_klipper()
            except UpdateError as exc:
                self.say("Tweaked update failed: %s - putting the old files back." % exc)
                raise self._take_back(pending, "the update", klipper_down=True)
        self._note_modules(pending)
        self._forget(run)
        return None

    def _take_back(self, pending, what, klipper_down=False):
        """Undo, and the error that says how far that got."""
        note = self._undo(pending, klipper_down)
        stage = None
        if self.pending_file.is_file():
            stage = json.loads(self.pending_file.read_text(encoding="utf-8")).get("stage")
        if stage == "undoing":
            return UpdateError("%s failed and not everything could be put back: %s" % (what, note))
        return UpdateError("%s was undone: %s" % (what, note))

    def wait_klipper(self):
        for _ in range(max(1, KLIPPER_WAIT // 3)):
            self.sleep(3)
            try:
                if self.p.http_json("/printer/info")["result"]["state"] == "ready":
                    return
            except Exception:
                pass
        raise UpdateError("Klipper is not ready %d s after the restart" % KLIPPER_WAIT)

    # --- an update that is not finished -----------------------------------------------------------------------------
    def resume(self):
        """After a start of the printer with an unfinished update. Klipper in error or shut down: nothing can print and
        the macros do not work, so it is finished or undone now. Ready: the owner decides, because a restart could end a
        print that is being resumed after a power cut. An update whose files Klipper has once started with is never
        undone by itself: a later fault is not its doing."""
        shutil.rmtree(str(self.state / "download"), ignore_errors=True)  # a zip left by the cut-off run
        done = "Tweaked update, after the start of the printer: %s"
        try:
            pending = json.loads(self.pending_file.read_text(encoding="utf-8"))
            pending["stage"]
        except (OSError, ValueError, KeyError, TypeError):
            return done % self.finish_pending()  # it removes a damaged note
        state = self._state_after_start()
        if state == "ready":
            if self._files_in_place(pending):
                self._save_pending(dict(pending, started=True))
            return ("Tweaked update: an earlier update is not finished. When the printer is idle, run "
                    "TWEAKED_UPDATE CONFIRM=YES.")
        if state is None:
            raise UpdateError("Klipper did not finish starting in %d s: the earlier update still waits" % KLIPPER_WAIT)
        if pending.get("started"):
            raise UpdateError("Klipper is not ready, but it has started with the files of the earlier update before: "
                              "nothing is undone, look at the printer screen")
        return done % self.finish_pending()

    def _files_in_place(self, pending):
        """True when every file of the unfinished update is written."""
        if pending["stage"] == "restart":
            return True
        record = self._record(self.state / "run" / pending["run"]) if pending.get("run") else None
        return pending["stage"] == "installing" and record is not None and self._all_written(record)

    def _state_after_start(self):
        """"ready", "error" or "shutdown" once Klipper has finished starting; None when it has not."""
        for _ in range(max(1, KLIPPER_WAIT // 3)):
            state = self.install.klipper_state(self.p)
            if state in ("ready", "error", "shutdown"):
                return state
            self.sleep(3)
        return None

    def finish_pending(self):
        """Finish or undo an earlier update. Raises UpdateError when that cannot be done now."""
        try:
            pending = json.loads(self.pending_file.read_text(encoding="utf-8"))
            stage = pending["stage"]
        except (OSError, ValueError, KeyError, TypeError):
            self._forget(None)
            return "A damaged note about an earlier update was removed."
        try:
            self.install.check_idle(self.p)
        except self.install.InstallError as exc:
            raise UpdateError("the printer is busy (%s): the earlier update still waits" % first_line(exc))
        run = self.state / "run" / pending["run"] if pending.get("run") else None
        record = self._record(run) if run else None
        if stage == "installing" and record and self._all_written(record):
            stage = "restart"
        if stage != "restart":
            note = self._undo(pending)
            if self.pending_file.is_file():
                raise UpdateError("an earlier update was cut off: %s" % note)
            return "An earlier update was cut off and was undone: %s." % note
        try:
            self._restart(pending)
        except self.install.InstallError as exc:
            raise UpdateError("the restart of the earlier update failed: %s" % first_line(exc))
        if restarts_klipper(pending["defs"]):
            try:
                self.wait_klipper()
            except UpdateError as exc:
                if run is None:
                    self._forget(None)
                    raise UpdateError("%s: look at the printer screen" % exc)
                raise self._take_back(pending, "the earlier update", klipper_down=True)
        self._note_modules(pending)
        self._forget(run)
        return "Restarted the services the earlier update was waiting for."

    def _undo(self, pending, klipper_down=False):
        """Put back what this run saved, then restart what was touched. Returns what happened."""
        run = self.state / "run" / pending["run"] if pending.get("run") else None
        record = self._record(run) if run else None
        if record is None:
            self._forget(run)
            return "nothing had been changed"
        self._save_pending(dict(pending, stage="undoing"))
        folder = record[0]
        self.install.confirm_pending(self.p, [folder])
        data = json.loads((folder / "install.json").read_text(encoding="utf-8"))
        touched, failed, changed = set(), [], []
        for path, entry in data["files"].items():
            if not entry.get("installed"):
                continue
            current = self.p.sha(path)
            ours = current in (entry.get("new_sha256"), entry.get("old_sha256")) or (
                current is None and entry["kind"] == "new")
            try:
                if not ours:
                    changed.append(path)  # written since by somebody else (the installer on the PC?): it stays
                elif entry["kind"] == "new":
                    if path.startswith("/etc/systemd/system/"):  # while the unit is still there to be switched off
                        self.p.action(["systemctl", "disable", "--now", path.rsplit("/", 1)[1]], check=False)
                    self.p.remove(path)
                elif current != entry.get("old_sha256"):
                    owner, group, mode = entry.get("stat") or self.install.default_owner(path)
                    self.p.install((folder / "files" / path.lstrip("/")).read_bytes(), path, owner, group, mode)
            except Exception as exc:
                failed.append("%s (%s)" % (path, first_line(exc)))
                continue
            touched.update(entry.get("modules", []))
            entry["installed"] = False
            (folder / "install.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
        for action in reversed(data.get("actions", [])):
            undo = self.install.undo_action(action)
            if undo:
                try:
                    self.p.action(undo, check=False)
                except Exception as exc:
                    self.say("Tweaked update: could not undo %s (%s)." % (" ".join(undo), first_line(exc)))
        if failed:
            return ("putting back failed for %s. The old files are saved in %s; use the installer on the PC"
                    % (", ".join(failed), folder))
        back = "the old files are back"
        if changed:
            back += " (left as they are, changed since: %s)" % ", ".join(changed)
        touched.update(data.get("resumed", []))
        gone = set(pending.get("list", {}).get("added", []))  # taken out again: only systemd has to hear of it
        defs = [dict(d, actions=[a for a in d.get("actions", []) if not self.install.is_state_action(a)
                                 and (d["id"] not in gone or a[:2] == ["systemctl", "daemon-reload"])])
                for d in pending["defs"] if d["id"] in touched]
        if not defs:
            self._forget(run)
            return back
        restart = {"stage": "restart", "version": pending.get("version"), "run": None,
                   "modules": [d["id"] for d in defs], "defs": defs}
        self._save_pending(restart)
        shutil.rmtree(str(run), ignore_errors=True)
        try:
            self._restart(restart, klipper_down)
        except self.install.PrinterBusy:
            return back + ", the restart waits because the printer is busy"
        except Exception as exc:
            return back + ", but the restart failed (%s): switch the printer off and on" % first_line(exc)
        self._forget(None)
        if restarts_klipper(defs):
            try:
                self.wait_klipper()
            except UpdateError as exc:
                return back + ", but %s: look at the printer screen" % exc
        return back

    def _restart(self, pending, klipper_down=False):
        """Run what the installer runs after writing, for the named modules (it refuses while a print runs).
        klipper_down: Klipper was not ready for the whole wait, so the check lets a Klipper that says it is not
        running be restarted (the printer status cannot be read then)."""
        (self.state / "run").mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix="restart-", dir=str(self.state / "run")))
        check = self.install.check_idle
        try:
            if klipper_down:
                self.install.check_idle = lambda p: self._check_unless_down(p, check)
            with self._installer_data({}, {}):
                self.install.do_install(self.p, pending["defs"], self.install.Plan(), HOST, backups=scratch,
                                        resumed=set(pending["modules"]))
        finally:
            self.install.check_idle = check
            shutil.rmtree(str(scratch), ignore_errors=True)

    @staticmethod
    def _check_unless_down(p, check):
        try:
            state = p.http_json("/printer/info")["result"]["state"]
        except Exception:
            state = None  # nobody can say what Klipper is doing: only the normal check may allow a restart
        if state not in ("error", "shutdown", "startup"):
            check(p)

    # --- the notes of a run (all removed when it is finished) --------------------------------------------------------
    def _record(self, run):
        """(backup folder, record) the installer made in `run`, or None when it did not get that far."""
        for folder in sorted(run.glob("printer-*"), reverse=True):
            try:
                return folder, json.loads((folder / "install.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
        return None

    def _all_written(self, record):
        self.install.confirm_pending(self.p, [record[0]])
        found = self._record(record[0].parent)
        files = found[1]["files"] if found else {}
        return bool(files) and all(e.get("installed") for e in files.values())

    def _save_pending(self, pending):
        self.state.mkdir(parents=True, exist_ok=True)
        tmp = self.pending_file.with_name("pending.json.tmp")
        with open(str(tmp), "w", encoding="utf-8") as f:
            f.write(json.dumps(pending, indent=1))
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp), str(self.pending_file))

    def _note_modules(self, pending):
        """Add what a finished update left installed to the list on the printer. The uninstall from the PC reads it:
        no backup on the PC knows a module the printer added by itself. Written last, so only whole modules get in."""
        wanted = pending.get("list")
        if not wanted:
            return
        path = self.state / "modules.json"
        try:
            try:
                old = path.read_bytes()
            except FileNotFoundError:
                old = None
            modules, added = self.install.parse_module_list(old)
            data = self.install.module_list_bytes(set(modules) | set(wanted["modules"]),
                                                  set(added) | set(wanted["added"]))
            tmp = path.with_name("modules.json.tmp")
            with open(str(tmp), "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(str(tmp), str(path))
        except OSError as exc:
            self.say("Tweaked update: the list of modules could not be written (%s)." % first_line(exc))

    def _forget(self, run):
        self._unlink(self.pending_file)
        if run is not None:
            shutil.rmtree(str(run), ignore_errors=True)
        self._rmdir(self.state / "run")

    def _cleanup(self):
        """Nothing of an earlier run stays behind (a pending one is finished before this)."""
        for folder in (self.state / "download", self.state / "run"):
            shutil.rmtree(str(folder), ignore_errors=True)
        self._unlink(self.pending_file.with_name("pending.json.tmp"))
        self._unlink(self.pending_file.with_name("modules.json.tmp"))

    @staticmethod
    def _unlink(path):
        try:
            os.unlink(str(path))
        except FileNotFoundError:
            pass

    @staticmethod
    def _rmdir(path):
        try:
            os.rmdir(str(path))
        except OSError:
            pass


# ------------------------------------------------------------------------------------------------ on the printer
def respond(script):
    body = json.dumps({"script": script}).encode("utf-8")
    req = urllib.request.Request(MOONRAKER + "/printer/gcode/script", data=body,
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception:  # Klipper may be restarting: the journal has every line anyway
        pass


def say(text):
    print(text, flush=True)
    for line in textwrap.wrap(safe(text), 190):
        respond('RESPOND MSG="%s"' % line)


def offer(latest, current, respond=respond, for_computer=False):
    """The question in Fluidd's window with two buttons (Klipper's 'prompt' commands). A release for the computer gets
    the same window with one sentence and no button (as update-notice shows it)."""
    if for_computer:
        for line in ('RESPOND TYPE=command MSG="action:prompt_begin Tweaked update"',
                     'RESPOND TYPE=command MSG="action:prompt_text New version %s is ready. Attention: installation '
                     'requires a computer."' % clean(latest),
                     'RESPOND TYPE=command MSG="action:prompt_show"'):
            respond(line)
        return
    have = version_text(current) if isinstance(current, tuple) else clean(current)
    for line in ('RESPOND TYPE=command MSG="action:prompt_begin Tweaked update"',
                 'RESPOND TYPE=command MSG="action:prompt_text New version %s is ready (you have %s). '
                 'Install it now? The printer must be idle."' % (clean(latest), have),
                 'RESPOND TYPE=command MSG="action:prompt_button Install|TWEAKED_UPDATE CONFIRM=YES|primary"',
                 'RESPOND TYPE=command MSG="action:prompt_footer_button Not now|TWEAKED_UPDATE_LATER"',
                 'RESPOND TYPE=command MSG="action:prompt_show"'):
        respond(line)


def on_printer(state, lib, say):
    import local_printer
    public = bytes.fromhex(Path(lib, "release.public").read_text(encoding="utf-8").strip())
    return Updater(local_printer.LocalPrinter(), public, say=say, state=state, lib=lib)


def tell_phone(text, script=PHONE_SEND):
    """How an install ended, on the phone too (module phone-notifications, when it is there). Never raises."""
    try:
        if os.path.isfile(script):
            # The script belongs to the user qidi: never run it with this service's root rights.
            as_qidi = ["runuser", "-u", "qidi", "--"] if getattr(os, "geteuid", lambda: -1)() == 0 else []
            subprocess.run(as_qidi + ["sh", script, "Tweaked update", text, "--prio", "3"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=30)
    except Exception:
        pass


def hand_to_notice(latest, for_computer, folder=NOTICE_STATE, sleep=time.sleep):
    """A check by hand found a release: update-notice tells it where its own announcement goes (printer screen, phone,
    Fluidd). True when it took it over; False when it is not there, switched off or does not answer."""
    folder = Path(folder)
    if not folder.is_dir() or (folder / "disabled").exists():
        return False
    ask, new = str(folder / "ask"), str(folder / "ask.new")
    try:
        for name in (new, ask):
            if os.path.lexists(name):
                os.unlink(name)
        # The folder belongs to the user qidi and this runs as root: O_EXCL never writes through a link put there.
        fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write("%s %d\n" % (clean(latest), bool(for_computer)))
        os.replace(new, ask)  # whole or not at all
        for _ in range(HANDOVER_WAIT):
            sleep(1)
            if not os.path.lexists(ask):
                return True
        os.unlink(ask)  # nothing is left that would be told later
    except OSError:
        pass
    return False


def serve(state=STATE, lib=LIB, make=None, say=say, phone=tell_phone, notice=NOTICE_STATE, sleep=time.sleep):
    """Handle the request files: 'check' looks for a release and offers it, 'apply' installs it (finishing an earlier
    one first), 'resume' (from the start of the printer) finishes or undoes an unfinished one."""
    request = Path(state) / "request"
    names = sorted(x.name for x in request.iterdir()) if request.is_dir() else []
    for name in names:
        path = request / name
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(str(path))
            else:
                path.unlink()
        except OSError:
            pass
    if not {"apply", "check", "resume"} & set(names):
        return 0
    def report(text):  # the end of an install: the console and the phone
        say(text)
        phone(text)

    installing = "apply" in names or "resume" in names
    try:
        updater = make() if make else on_printer(state, lib, say)
        if "apply" in names:
            report(updater.run_update())
            return 0
        if "resume" in names and updater.pending_file.is_file():
            report(updater.resume())
        installing = False  # what follows is only a look
        if "check" in names:
            found = updater.check()
            if updater.pending_file.is_file():
                say("Tweaked update: an earlier update is not finished yet, run TWEAKED_UPDATE CONFIRM=YES.")
            if found is None:
                say("Tweaked is up to date.")
            else:
                latest, current = found
                for_computer = bool(getattr(updater, "for_computer", False))
                if for_computer:
                    say("Tweaked update: version %s is ready. Attention: installation requires a computer." % clean(latest))
                else:
                    say("Tweaked update: version %s is ready (installed: %s). A window in Fluidd asks to install it."
                        % (latest, version_text(current)))
                if not hand_to_notice(latest, for_computer, notice, sleep):
                    offer(*found, **({"for_computer": True} if for_computer else {}))
    except UpdateError as exc:
        (report if installing else say)("Tweaked update stopped: %s" % exc)
        return 1
    except Exception as exc:
        traceback.print_exc()
        (report if installing else say)("Tweaked update stopped by an unexpected error: %s" % first_line(exc))
        return 1
    return 0


if __name__ == "__main__":
    if sys.argv[1:] != ["serve"]:
        print("usage: q2_update.py serve (started by the q2-update service)")
        sys.exit(2)
    sys.exit(serve())
