#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The installer's printer operations, run ON the printer (as root) instead of over SSH.

`install.SSHPrinter` does everything through a handful of methods (sha, read, install, action, restart, ...). This class
keeps all of them with the same meaning, but the files are read and written directly and commands are run by the local
system. That lets the update from Fluidd use the same plan and install code as the PC. There is no SSH connection here:
every method that would use one (self.client, self.sftp) is replaced.

root:    a folder that stands for "/" (tests); the real printer uses "/".
runner:  replaces running a shell command (tests); called as runner(command_text) and returns bytes, or raises
         install.InstallError.
"""
import hashlib
import http.client
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import install  # noqa: E402

try:  # not on Windows (the tests there fall back to "root root")
    import grp
    import pwd
except ImportError:  # pragma: no cover
    grp = pwd = None


class LocalPrinter(install.SSHPrinter):
    backup_place = "on the printer"

    def __init__(self, root="/", runner=None, moonraker="http://127.0.0.1:7125"):
        # no SSH connection: the parent's __init__ is deliberately not called
        self.root = str(root)
        self.runner = runner
        self.moonraker = moonraker
        self.password = None
        self.staging = None
        self.hash_cache = None
        self.rehash = False
        self._units = None

    # --- paths ---------------------------------------------------------------------------------------------------
    def _real(self, path):
        if self.root in ("/", ""):
            return path
        return os.path.join(self.root, path.lstrip("/"))

    # --- running things ------------------------------------------------------------------------------------------
    def _run(self, command, sudo=False, check=True, raw=False):
        """Commands run as the current user (this runs as root on the printer, so sudo is not needed)."""
        if self.runner is not None:
            try:
                data = self.runner(command)
            except install.InstallError:
                if raw:
                    return None
                if check:
                    raise
                return b""
            return data if data is not None else b""
        done = subprocess.run(["sh", "-c", command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=900)
        if raw:
            return done.stdout if done.returncode == 0 else None
        if check and done.returncode != 0:
            raise install.InstallError("command failed (%d): %s\n%s" % (done.returncode, command[:160],
                                                                          done.stderr.decode("utf-8", "replace").strip()[:400]))
        return done.stdout

    def sudo_works(self):
        return True

    def known_as(self, host):
        return False

    # --- files ---------------------------------------------------------------------------------------------------
    def sha(self, path):
        try:
            h = hashlib.sha256()
            with open(self._real(path), "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            return h.hexdigest()
        except OSError:
            return None

    def sha_many(self, paths):
        return {p: self.sha(p) for p in paths}

    def read(self, path):
        real = self._real(path)
        if not os.path.isfile(real):
            return None
        with open(real, "rb") as f:
            return f.read()

    def read_many(self, paths):
        return {p: self.read(p) for p in paths}

    def stat(self, path):
        try:
            st = os.stat(self._real(path))
        except OSError:
            return None
        owner = pwd.getpwuid(st.st_uid).pw_name if pwd else "root"
        group = grp.getgrgid(st.st_gid).gr_name if grp else "root"
        return [owner, group, "%o" % (st.st_mode & 0o7777)]

    def stat_many(self, paths):
        return {p: self.stat(p) for p in paths}

    def install(self, data, path, owner, group, mode):
        """Write beside the target and rename over it, as the PC installer does: a power cut leaves the old file or the
        new one, never a part of it."""
        real = self._real(path)
        os.makedirs(os.path.dirname(real), exist_ok=True)
        tmp = real + install.TMP_SUFFIX
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, int(str(mode), 8))
            if pwd is not None and os.geteuid() == 0:
                os.chown(tmp, pwd.getpwnam(owner).pw_uid, grp.getgrnam(group).gr_gid)
            os.replace(tmp, real)
        finally:
            if os.path.isfile(tmp):
                os.unlink(tmp)
        if self.sha(path) != hashlib.sha256(data).hexdigest():
            raise install.InstallError("verification failed after writing " + path)
        self._units = None

    def install_many(self, items, sending, written):
        """The PC installer's batch call: here every file is written directly, one after another."""
        sending()
        for path, data, owner, group, mode in items:
            self.install(data, path, owner, group, mode)
            written(path)

    def remove(self, path):
        self._units = None
        for name in (path, path + install.TMP_SUFFIX):
            try:
                os.unlink(self._real(name))
            except FileNotFoundError:
                pass

    def remove_tree(self, path):
        if not path.startswith(install.THR_SAVE_DIR + "/") or ".." in path:
            raise install.InstallError("refusing to remove " + path)
        import shutil
        shutil.rmtree(self._real(path), ignore_errors=True)

    # --- Moonraker (plain HTTP on this machine) -----------------------------------------------------------------
    def http_json(self, url_path):
        """Like the SSH installer's curl: Moonraker's answer, also an error answer; InstallError when there is none (the
        installer waits through that while services restart)."""
        try:
            with urllib.request.urlopen(self.moonraker + url_path, timeout=10) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read()
        except (OSError, http.client.HTTPException) as exc:
            raise install.InstallError("Moonraker does not answer: %s" % exc)
        return json.loads(body.decode("utf-8"))

    def gcode(self, script, timeout=300):
        body = json.dumps({"script": script}).encode("utf-8")
        req = urllib.request.Request(self.moonraker + "/printer/gcode/script", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def close(self):
        pass
