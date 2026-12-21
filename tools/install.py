#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""QIDI Q2 02.04 Tweaked - install / uninstall on the printer.

    python tools/install.py plan      --host IP     what would change (changes nothing)
    python tools/install.py install   --host IP     backup on the PC, then install
    python tools/install.py uninstall --host IP     put the backed-up originals back
    Every module comes with every install; --with MODULE adds an optional one

install:
  0. first of all, for every command: the whole configuration folder of the printer is copied to the PC
     (backups/config-...). The command "backup" does only this.
  1. checks: firmware 01.01.02.04; printer idle (not printing, paused or heating)
  2. builds every file on the PC (tools/build.py) and compares with the printer:
     each file must be the 02.04 original or already our version - otherwise stop
  3. backup on the PC (backups/printer-...): every file that will change, with
     owner and mode, plus a record of what was done
  4. uploads into a private temporary folder, installs with sudo, checks each
     file's SHA-256, runs the module actions, restarts the affected services and
     removes the temporary folder. Nothing else of ours stays on the printer.
Configuration files that hold your calibration (printer.cfg, macros) are not
replaced: the same edits are applied to the file that is on your printer.
"""
import argparse
import base64
import getpass
import hashlib
import os
import io
import json
import posixpath
import re
import shlex
import sys
import tarfile
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import firmware  # noqa: E402
import kernel  # noqa: E402
import notify_setup  # noqa: E402
import orca_profiles  # noqa: E402
import tailscale_setup  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
VERSION = (REPO / "VERSION").read_text(encoding="utf-8").strip() if (REPO / "VERSION").is_file() else "dev"
BACKUPS = REPO / "backups"
CONFIG_DIR = "/home/qidi/printer_data/config"
SERVICES = {"klipper": "klipper.service", "moonraker": "moonraker.service",
            "algo_app": "algo_app.service", "qidi-client": "qidi-client.service"}
RESTART_ORDER = ["klipper", "moonraker", "algo_app", "qidi-client"]
FACTORY_ENABLED = {"algo_app.service"}  # QIDI's package enables these: an uninstall leaves them on, never switches them off
UNDO_ACTIONS = {  # how to reverse a module action on uninstall
    ("chattr", "+i"): lambda a: ["chattr", "-i"] + a[2:],
    ("systemctl", "enable"): lambda a: (["systemctl", "enable", a[-1]] if a[-1] in FACTORY_ENABLED
                                        else ["systemctl", "disable", "--now"] + a[3:]),
    ("systemctl", "disable"): lambda a: ["systemctl", "enable", "--now"] + a[3:],
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def db_url(namespace, key):
    """Moonraker's address of one database entry, with the names encoded for a URL."""
    from urllib.parse import urlencode
    return "http://127.0.0.1:7125/server/database/item?" + urlencode({"namespace": namespace, "key": key})


class InstallError(Exception):
    pass


class PrinterBusy(InstallError):
    pass


# ------------------------------------------------------------------ printer
HASH_CHUNK = 40      # files per sha256sum command
HASH_WORKERS = 3     # commands that run at the same time (separate SSH channels)
FIND_FORMAT = "'%p|%s|%C@|%i\n'"   # path | size | ctime (nanoseconds) | inode: the printer's own identity of a file
# A new file is first written beside its place under this ending (nothing on the printer reads such a name: not Klipper's
# *.cfg and *.py, not systemd, not Fluidd), then swapped in with one rename. So a file is the old one or the new one.
TMP_SUFFIX = ".q2tmp"
BATCH_BYTES = 16 * 1024 * 1024   # files that travel in one upload: at most this much (a bigger file goes alone)
BATCH_FILES = 50                 # and at most this many


class HashCache:
    """What the printer's files hashed to last time, kept on the PC (work/hash-cache-<printer>.json).

    A file counts as unchanged only when its identity (size, ctime in nanoseconds, inode) is exactly what it was when the hash was
    taken. ctime changes on every write, rename or chmod and cannot be set with touch; anything else is hashed again. path=None:
    only in memory. A file that cannot be read or is not the expected shape is ignored."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.data = {}
        self.dirty = False
        if self.path and self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data = {k: v for k, v in loaded.items()
                                 if isinstance(v, dict) and isinstance(v.get("key"), str) and isinstance(v.get("sha"), str)}
            except (OSError, ValueError):
                self.data = {}

    def get(self, path, key):
        entry = self.data.get(path)
        return entry["sha"] if entry and entry["key"] == key else None

    def put(self, path, key, digest):
        if self.data.get(path) != {"key": key, "sha": digest}:
            self.data[path] = {"key": key, "sha": digest}
            self.dirty = True

    def drop(self, path):
        if self.data.pop(path, None) is not None:
            self.dirty = True

    def save(self):
        if not (self.path and self.dirty):
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(self.data, indent=0), encoding="utf-8")
            tmp.replace(self.path)
            self.dirty = False
        except OSError:
            pass  # a cache is a help, never a reason to stop


def place_command(source, path, owner, group, mode):
    """Shell commands (as root) that put the file `source` at `path`: copy beside it, make sure the copy is on the disk,
    rename it over the old file. A cut at any moment leaves the old file or the new one, never a part of it."""
    part = shlex.quote(path + TMP_SUFFIX)
    return "mkdir -p %s && install -o %s -g %s -m %s %s %s && sync %s && mv -fT %s %s" % (
        shlex.quote(posixpath.dirname(path)), shlex.quote(owner), shlex.quote(group), shlex.quote(mode),
        shlex.quote(source), part, part, part, shlex.quote(path))


def batches(items):
    """The (path, data, ...) items cut into uploads of limited size and number, in the same order."""
    batch, size = [], 0
    for item in items:
        if batch and (len(batch) >= BATCH_FILES or size + len(item[1]) > BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += len(item[1])
    if batch:
        yield batch


def hash_cache_file(printer_id, host):
    """work/hash-cache-<printer>.json for this printer."""
    name = re.sub(r"[^0-9A-Za-z_.-]", "_", printer_id or host)
    return REPO / "work" / ("hash-cache-%s.json" % name)


class SSHPrinter:
    """Operations on the real printer over SSH. sudo uses the SSH password (None: sudo needs none)."""
    hash_cache = None
    rehash = False
    _units = None
    backup_place = "on the PC"  # where do_install keeps the originals, for its message

    def __init__(self, host, user, password, port=22, client=None):
        import printer
        self.client = client or printer.connect(host, user, port, password=password)
        self.password = password
        self.sftp = self.client.open_sftp()
        self.staging = None

    @classmethod
    def open(cls, host, user, port=22):
        """With the user's SSH key and passwordless sudo when the printer allows both (set up by the owner,
        never by this project); otherwise the password is asked once, as before, for login and sudo."""
        import printer
        client = printer.connect_with_key(host, user, port)
        if client is not None:
            p = cls(host, user, None, port, client=client)
            if p._run("sudo -n true", check=False, raw=True) is not None:
                detail("Logged in with the SSH key (sudo needs no password).")
                return p
            for _ in range(3):  # checked here, not halfway through the install
                p.password = getpass.getpass("sudo password for %s@%s: " % (user, host))
                if p.sudo_works():
                    print("Logged in with the SSH key.")
                    return p
                print("Wrong sudo password, try again.")
            raise InstallError("sudo password not accepted by the printer")
        password = getpass.getpass("SSH password for %s@%s: " % (user, host))
        return cls(host, user, password, port)

    def sudo_works(self):
        """True when sudo accepts self.password (the password goes on stdin, never on the command line)."""
        stdin, out, _ = self.client.exec_command("sudo -S -p '' true", timeout=60)
        stdin.write(self.password + "\n")
        stdin.flush()
        out.read()
        return out.channel.recv_exit_status() == 0

    def _sudo_start(self, command):
        """Start `command` as root; the three streams of the running command."""
        if self.password is None:
            command = "sudo -n sh -c %s" % shlex.quote(command)
        else:
            command = "sudo -S -p '' sh -c %s" % shlex.quote(command)
        stdin, out, err = self.client.exec_command(command, timeout=900)
        if self.password is not None:
            stdin.write(self.password + "\n")
            stdin.flush()
        return stdin, out, err

    def _run(self, command, sudo=False, check=True, raw=False):
        """raw: run as is and return None on a non-zero exit."""
        if raw:
            _, out, _ = self.client.exec_command(command, timeout=60)
            data = out.read()
            return data if out.channel.recv_exit_status() == 0 else None
        if sudo:
            stdin, out, err = self._sudo_start(command)
        else:
            stdin, out, err = self.client.exec_command(command, timeout=900)
        data = out.read()
        error = err.read().decode("utf-8", "replace")
        code = out.channel.recv_exit_status()
        if check and code != 0:
            raise InstallError("printer command failed (%d): %s\n%s" % (code, command[:160], error.strip()[:400]))
        return data

    def printer_id(self):
        """This printer's own ID (the processor's serial number), the same over any address and after a
        reflash - so backups made over the home network and over Tailscale belong to one printer."""
        out = self._run("sed -n 's/.*androidboot.serialno=\\([0-9A-Za-z]*\\).*/\\1/p' /proc/cmdline; "
                        "cat /etc/machine-id 2>/dev/null; true").decode().split()
        if not out:
            return None
        return ("serial:" if len(out) > 1 or len(out[0]) != 32 else "machine:") + out[0]

    def known_as(self, host):
        """True when the SSH key saved for that address is this printer's key (backups from before printer IDs)."""
        key = self.client.get_transport().get_remote_server_key()
        for store in (self.client.get_host_keys(), getattr(self.client, "_system_host_keys", None)):
            entry = store.lookup(host) if store is not None else None
            if entry and key.get_name() in entry and entry[key.get_name()] == key:
                return True
        return False

    def sha(self, path):
        out = self._run("sha256sum %s 2>/dev/null || true" % shlex.quote(path), sudo=True).decode()
        return out.split()[0] if out.strip() else None

    def use_hash_cache(self, cache, rehash=False):
        """Remember hashes between runs (see HashCache); rehash: ignore what is remembered this time."""
        self.hash_cache, self.rehash = cache, rehash

    def file_keys(self, paths):
        """{path: "size|ctime|inode"} of the files that exist, in one command."""
        keys = {}
        paths = list(paths)
        for i in range(0, len(paths), 300):
            chunk = " ".join(shlex.quote(p) for p in paths[i:i + 300])
            out = self._run("find -L %s -maxdepth 0 -printf %s 2>/dev/null; true" % (chunk, FIND_FORMAT), sudo=True).decode()
            for line in out.splitlines():
                parts = line.rsplit("|", 3)  # the path comes first and may itself contain a "|"
                if len(parts) == 4:
                    keys[parts[0]] = "|".join(parts[1:])
        return keys

    def _hash_chunk(self, chunk):
        out = self._run("sha256sum %s 2>/dev/null || true" % " ".join(shlex.quote(p) for p in chunk), sudo=True).decode()
        found = {}
        for line in out.splitlines():
            digest, _, path = line.partition("  ")
            found[path] = digest
        return found

    def sha_many(self, paths):
        """{path: sha256 or None}. With a hash cache only files whose identity changed are hashed (in parallel chunks)."""
        paths = list(paths)
        result = {p: None for p in paths}
        cache, keys, todo = self.hash_cache, {}, paths
        if cache is not None:
            keys = self.file_keys(paths)
            todo = []
            for path in paths:
                if path not in keys:
                    cache.drop(path)  # not there (any more)
                    continue
                cached = None if self.rehash else cache.get(path, keys[path])
                if cached:
                    result[path] = cached
                else:
                    todo.append(path)
        chunks = [todo[i:i + HASH_CHUNK] for i in range(0, len(todo), HASH_CHUNK)]
        if len(chunks) > 1:
            with ThreadPoolExecutor(max_workers=HASH_WORKERS) as pool:
                found_all = list(pool.map(self._hash_chunk, chunks))
        else:
            found_all = [self._hash_chunk(c) for c in chunks]
        for found in found_all:
            for path, digest in found.items():
                if path in result:
                    result[path] = digest
                    if cache is not None and path in keys:
                        cache.put(path, keys[path], digest)
        if cache is not None:
            cache.save()
        return result

    def config_files(self):
        """{relative path: bytes} of the whole configuration folder; {} when the printer has none. Read only, as root
        (some files are readable by their owner only). tar's 1 = a file changed while being read: the rest is good."""
        folder = shlex.quote(CONFIG_DIR)
        data = self._run("test -d %s || exit 0; tar -C %s -chf - .; test $? -le 1" % (folder, folder), sudo=True)
        files = {}
        if data:
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                for member in tar:
                    name = posixpath.normpath(member.name)
                    if member.isfile() and not posixpath.isabs(member.name) and ".." not in member.name.split("/"):
                        files[name] = tar.extractfile(member).read()
        return files

    def read(self, path):
        out = self._run("test -f %s && base64 -w0 %s || echo -n MISSING" % ((shlex.quote(path),) * 2), sudo=True)
        return None if out == b"MISSING" else base64.b64decode(out)

    def stat(self, path):
        out = self._run("stat -c '%%U %%G %%a' %s 2>/dev/null || true" % shlex.quote(path), sudo=True).decode()
        return out.split() or None

    def _staging(self):
        if self.staging is None:
            self.staging = self._run("mktemp -d /tmp/q2t.XXXXXXXX").decode().strip()
        return self.staging

    def _written(self, path, data, digest, key):
        """Check what the printer says it holds now, and remember it in the hash cache."""
        if digest != sha(data):
            raise InstallError("verification failed after writing " + path)
        if self.hash_cache is not None:
            if key.count("|") == 2:
                self.hash_cache.put(path, key, digest)
            else:
                self.hash_cache.drop(path)

    def install(self, data, path, owner, group, mode):
        tmp = posixpath.join(self._staging(), "upload")
        self.sftp.putfo(io.BytesIO(data), tmp)
        self._units = None  # what was remembered about services may be out of date now
        # one command: write, then print the digest and the identity of the file as it is on the printer
        out = self._run("%s && rm -f %s && sha256sum %s && find -L %s -maxdepth 0 -printf %s" % (
            place_command(tmp, path, owner, group, mode), shlex.quote(tmp), shlex.quote(path), shlex.quote(path),
            FIND_FORMAT), sudo=True).decode().splitlines()
        digest = out[0].partition("  ")[0] if out else ""
        parts = out[1].rsplit("|", 3) if len(out) > 1 else []
        self._written(path, data, digest, "|".join(parts[1:]))

    def install_many(self, items, sending, written):
        """Put many files [(path, data, owner, group, mode)] on the printer: one upload for all of them, then one
        command that writes them one after another. sending() is called when the printer is about to start writing,
        written(path) after each file the printer reports back and that matches."""
        staging = self._staging()
        folder = posixpath.join(staging, "batch")
        pack = posixpath.join(staging, "batch.tar")
        apply = posixpath.join(folder, "apply.sh")
        script = ["set -e"]
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w", format=tarfile.GNU_FORMAT) as tar:
            def add(name, content):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(content), 0o600
                tar.addfile(info, io.BytesIO(content))

            for n, (path, data, owner, group, mode) in enumerate(items):
                add(str(n), data)
                source = posixpath.join(folder, str(n))
                # "|| exit": set -e does not act on a step that fails in the middle of an && chain
                script.append(place_command(source, path, owner, group, mode) + " || exit 1")
                script.append("rm -f %s" % shlex.quote(source))
                script.append('echo; echo "Q2 %d $(sha256sum %s | cut -c1-64) $(find -L %s -maxdepth 0 -printf \'%%s|%%C@|%%i\')"'
                              % (n, shlex.quote(path), shlex.quote(path)))
            add("apply.sh", ("\n".join(script) + "\n").encode("utf-8"))
        archive.seek(0)
        self.sftp.putfo(archive, pack)
        # -b 2048: tar writes in 1 MiB pieces instead of 10 KiB, several times faster on the printer's "sync" disk
        self._run("rm -rf %s && mkdir %s && tar -b 2048 -xf %s -C %s && rm -f %s" % tuple(
            shlex.quote(x) for x in (folder, folder, pack, folder, pack)))
        self._units = None
        sending()
        # 2>&1: one stream to read, so error text can never fill a second one and stall the printer's shell
        _, out, err = self._sudo_start("sh %s 2>&1" % shlex.quote(apply))
        done, said = 0, ""
        for line in out:
            text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
            fields = text.split()
            if len(fields) < 3 or fields[0] != "Q2" or fields[1] != str(done) or done >= len(items):
                if fields:
                    said = (said + text)[-400:]  # the end of what the commands said, for the error message
                continue
            path, data = items[done][0], items[done][1]
            self._written(path, data, fields[2], fields[3] if len(fields) > 3 else "")
            written(path)
            done += 1
        said += err.read().decode("utf-8", "replace")  # sudo's own complaints
        code = out.channel.recv_exit_status()
        if code != 0 or done < len(items):
            raise InstallError("writing failed on the printer (%d) after %d of %d file(s), at %s\n%s" % (
                code, done, len(items), items[min(done, len(items) - 1)][0], said.strip()[-400:]))

    def remove(self, path):
        self._units = None
        if self.hash_cache is not None:
            self.hash_cache.drop(path)
        self._run("rm -f %s %s" % (shlex.quote(path), shlex.quote(path + TMP_SUFFIX)), sudo=True)

    def action(self, argv, check=True):
        self._units = None  # an action may change a service: ask again next time
        if argv[0] == "moonraker-db":
            # ["moonraker-db", namespace, key, JSON value(, JSON value on uninstall)]: one Moonraker database entry
            body = json.dumps({"namespace": argv[1], "key": argv[2], "value": json.loads(argv[3])})
            self._run("curl -sf -X POST -H 'Content-Type: application/json' -d %s "
                      "http://127.0.0.1:7125/server/database/item >/dev/null" % shlex.quote(body), check=check)
            return
        if argv[0] == "moonraker-db-delete":
            # ["moonraker-db-delete", namespace, key]: the entry was not there before the install
            self._run("curl -s -X DELETE %s >/dev/null" % shlex.quote(db_url(argv[1], argv[2])), check=check)
            return
        if argv[0] == "timezone":
            self._run("timedatectl set-timezone %s" % shlex.quote(argv[1]), sudo=True, check=check)
            return
        if argv[:2] == ["chattr", "+i"]:
            # a freshly flashed printer has no /home/qidi/download yet: make it, then lock it
            self._run("mkdir -p %s && chattr +i %s" % (shlex.quote(argv[2]), shlex.quote(argv[2])),
                      sudo=True, check=check)
            return
        self._run(" ".join(shlex.quote(a) for a in argv), sudo=True, check=check)

    def db_value(self, namespace, key):
        """The JSON text of one Moonraker database entry, or None when it is not set."""
        out = self._run("curl -s %s || true" % shlex.quote(db_url(namespace, key))).decode()
        try:
            return json.dumps(json.loads(out)["result"]["value"])
        except (ValueError, KeyError, TypeError):
            return None

    def has_timezone(self, zone):
        return self._run("test -f /usr/share/zoneinfo/%s && echo yes || echo no" % shlex.quote(zone)
                         ).decode().strip() == "yes"

    def timezone(self):
        return self._run("timedatectl show -p Timezone --value 2>/dev/null || true").decode().strip() or None

    def prefetch_units(self, units):
        """Ask about all these services in ONE command; needs() then answers from it until something is written."""
        units = sorted(set(units))
        if not units:
            return
        out = self._run("for u in %s; do p=$(systemctl cat \"$u\" >/dev/null 2>&1 && echo present || echo missing); "
                        "e=$(systemctl is-enabled \"$u\" 2>/dev/null); a=$(systemctl is-active \"$u\" 2>/dev/null); "
                        "echo \"$u|$p|$e|$a\"; done" % " ".join(shlex.quote(u) for u in units), sudo=True).decode()
        states = {}
        for line in out.splitlines():
            parts = (line.split("|") + ["", "", ""])[:4]
            states[parts[0]] = (parts[1], parts[2], parts[3])
        self._units = dict(self._units or {}, **states)

    def _unit_state(self, unit):
        if not self._units or unit not in self._units:
            self.prefetch_units([unit])
        return (self._units or {}).get(unit, ("missing", "", ""))

    def read_many(self, paths):
        """{path: bytes or None (not there)} for several files in ONE command."""
        paths = list(paths)
        if not paths:
            return {}
        out = self._run("for f in %s; do echo \"@@$f\"; if [ -f \"$f\" ]; then base64 -w0 \"$f\"; echo; else echo MISSING; fi; done"
                        % " ".join(shlex.quote(p) for p in paths), sudo=True).decode()
        result, current = {p: None for p in paths}, None
        for line in out.splitlines():
            if line.startswith("@@") and line[2:] in result and current is None:
                current = line[2:]
            elif current is not None:
                result[current] = None if line == "MISSING" else base64.b64decode(line)
                current = None
        return result

    def stat_many(self, paths):
        """{path: [owner, group, mode] or None} for several files in ONE command."""
        paths = list(paths)
        result = {p: None for p in paths}
        if not paths:
            return result
        out = self._run("stat -c '%%n|%%U|%%G|%%a' %s 2>/dev/null || true" % " ".join(shlex.quote(p) for p in paths),
                        sudo=True).decode()
        for line in out.splitlines():
            parts = line.rsplit("|", 3)
            if len(parts) == 4 and parts[0] in result:
                result[parts[0]] = parts[1:]
        return result

    def needs(self, argv):
        """False when a state-type action is already in effect (so it is skipped)."""
        if argv[0] == "timezone":
            return self.timezone() != argv[1]
        if argv[0] == "moonraker-db":
            current = self.db_value(argv[1], argv[2])
            return current is None or json.loads(current) != json.loads(argv[3])
        if argv[:2] == ["chattr", "+i"]:
            out = self._run("lsattr -d %s 2>/dev/null || true" % shlex.quote(argv[2]), sudo=True).decode()
            return not out.strip() or "i" not in out.split()[0]
        if argv[:2] == ["systemctl", "enable"] or argv[:2] == ["systemctl", "disable"]:
            present, enabled, active = self._unit_state(argv[-1])
            if present == "missing":
                return False  # this printer has no such service: nothing to do (and nothing to undo)
            if argv[1] == "enable":
                return not (enabled == "enabled" and active == "active")
            return not (enabled in ("disabled", "masked", "") and active != "active")
        return True

    def restart(self, name):
        self._units = None
        self._run("systemctl restart %s" % SERVICES[name], sudo=True)

    def http_json(self, url_path):
        return json.loads(self._run("curl -s -m 10 'http://127.0.0.1:7125%s'" % url_path))

    def gcode(self, script, timeout=300):
        """Run one G-code command through Moonraker and wait for it (Moonraker's JSON answer)."""
        body = json.dumps({"script": script})
        return json.loads(self._run("curl -s -m %d -X POST -H 'Content-Type: application/json' -d %s "
                                    "http://127.0.0.1:7125/printer/gcode/script" % (timeout, shlex.quote(body))))

    def remove_tree(self, path):
        """A folder of the toolhead check under THR_SAVE_DIR, then that folder too when it is empty."""
        if not path.startswith(THR_SAVE_DIR + "/") or ".." in path:
            raise InstallError("refusing to remove " + path)
        self._run("rm -rf %s; rmdir %s 2>/dev/null; true" % (shlex.quote(path), shlex.quote(THR_SAVE_DIR)), sudo=True)

    def close(self):
        if self.hash_cache is not None:
            self.hash_cache.save()
        if self.staging:
            self._run("rm -rf %s" % shlex.quote(self.staging), sudo=True, check=False)
            self.staging = None
        self.client.close()


# ------------------------------------------------------------------ checks and plan
MANIFEST = "/home/qidi/update/firmware_manifest.json"


def printer_firmware(p):
    """Firmware version as the printer reports it in its manifest, or None if unknown."""
    try:
        data = p.read(MANIFEST)
    except Exception:
        return None
    if not data:
        return None
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data)
    try:
        found = []

        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if isinstance(value, str) and "version" in key.lower() and re.fullmatch(r"\d\d\.\d\d\.\d\d\.\d\d", value):
                        found.append(value)
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(json.loads(text))
        if found:
            return found[0]
    except ValueError:
        pass
    match = re.search(r"\b01\.01\.\d\d\.\d\d\b", text)
    return match.group(0) if match else None


def check_printer(p, require_idle=True):
    if p.sha("/home/qidi/update/firmware_manifest.json") != firmware.MANIFEST_SHA256:
        raise InstallError("this printer is not on firmware 01.01.02.04 - nothing was changed")
    if require_idle:
        check_idle(p)


IDLE_WAIT, IDLE_STEP = 150, 3  # seconds: QIDI's Klipper needed about 90 s to be ready again after a restart


def klipper_state(p):
    """What Klipper says it is: "ready", "startup", "shutdown" or "error"; None when nobody answers."""
    try:
        return p.http_json("/printer/info")["result"]["state"]
    except (InstallError, ValueError, KeyError, TypeError, AttributeError):
        return None


MOVING_WAIT = 30  # seconds a movement or a short command is waited out before the printer counts as busy
IDLE_QUERY = ("/printer/objects/query?print_stats&extruder&heater_bed&idle_timeout&virtual_sdcard"
              "&multi_color_controller=drying&heaters&manual_probe&bed_screws")


def printer_status(p):
    """What the printer is doing, or None for a Klipper in error. A Klipper that does not answer (it may be restarting
    after the step before) is waited for. A Klipper in error (a configuration it cannot load) has no status to give and
    can neither print nor heat: then nothing is in the way."""
    for attempt in range(IDLE_WAIT // IDLE_STEP + 1):
        try:
            status = p.http_json(IDLE_QUERY)["result"]["status"]
            targets = {name: status[name].get("target", 0) for name in ("extruder", "heater_bed")}
            # the chamber and the heaters of a Box: whatever Klipper lists as a heater
            others = [n for n in status["heaters"]["available_heaters"] if n not in targets]
            if others:
                query = "&".join(n.replace(" ", "%20") + "=target" for n in others)
                answer = p.http_json("/printer/objects/query?" + query)["result"]["status"]
                targets.update({name: answer[name].get("target", 0) for name in others})
            drying = status["multi_color_controller"].get("drying") or {}
            return {"print": status["print_stats"]["state"], "heating": any(targets.values()),
                    "drying": int((drying.get("extra") or {}).get("dry_state", 0)) == 1,
                    "file": status["virtual_sdcard"]["is_active"],
                    "moving": status["idle_timeout"]["state"] == "Printing",
                    # a calibration that waits for a click: the head stands still, Klipper calls itself ready
                    "waiting": any((status.get(n) or {}).get("is_active") for n in ("manual_probe", "bed_screws"))}
        except (InstallError, ValueError, KeyError, TypeError, AttributeError):
            if klipper_state(p) == "error":
                if not getattr(p, "klipper_error_named", False):  # asked several times in a run: said once
                    print("Klipper reports an error, so it cannot print or heat: going on.", flush=True)
                    p.klipper_error_named = True
                return None
            if attempt == IDLE_WAIT // IDLE_STEP:
                raise InstallError("could not read what the printer is doing (is Klipper ready? see the screen or Fluidd)")
        if attempt == 0:
            print("Waiting for Klipper to answer (it may be restarting) ...", flush=True)
        time.sleep(IDLE_STEP)


def check_idle(p):
    """Raise when the printer is printing, paused, drying filament, heating, running a file or moving: an install ends
    with restarts, and a restart must not cut into any of it. A print can be started while the installer runs, so this is
    asked at the start, again before the first file is written and again before anything is restarted."""
    for attempt in range(MOVING_WAIT // IDLE_STEP + 1):
        now = printer_status(p)
        if now is None:
            return
        if now["print"] in ("printing", "paused"):
            raise PrinterBusy("the printer is %s - run this when it is idle" % now["print"])
        if now["drying"]:
            raise PrinterBusy("the printer is drying filament - run this when it is idle")
        if now["heating"]:
            raise PrinterBusy("a heater is on - turn the heaters off first")
        if now["waiting"]:
            raise PrinterBusy("a calibration is waiting for you - finish or abort it first")
        if now["file"]:
            raise PrinterBusy("the printer is running a file - run this when it is idle")
        if not now["moving"]:
            return
        if attempt < MOVING_WAIT // IDLE_STEP:
            time.sleep(IDLE_STEP)
    raise PrinterBusy("the printer is moving or running a task - run this when it is idle")


def check_idle_before_restart(p, command):
    """The files are on the printer; restarting now would end a print that was started in the meantime."""
    try:
        check_idle(p)
    except InstallError:
        print("\nNOT FINISHED. The files are on the printer, but nothing was restarted, because the printer is busy or\n"
              "cannot be asked. Leave it switched on and let it finish. Then run %s again (it does what is still\n"
              "missing)." % command)
        raise


def select(extra=()):
    """Every module; those marked "default": false only with --with. Nothing can be left out (the owner, 14.12.2026)."""
    mods = build.load_modules()
    unknown = set(extra) - {m["id"] for m in mods}
    if unknown:
        raise InstallError("unknown module(s): " + ", ".join(sorted(unknown)))
    return [m for m in mods if m.get("default", True) or m["id"] in extra]


def has_byte_edits(data, spec):
    """True when `data`, a program on the printer, carries all the byte patches of one version of a module (the current
    one or an earlier one)."""
    for edits in [spec.get("byte_edits", [])] + spec.get("previous", []):
        if edits and all(len(e) == 3 and data[e[0]:e[0] + len(e[2]) // 2] == bytes.fromhex(e[2]) for e in edits):
            return True
    return False


def keep_installed(p, selected):
    """The selection plus the optional modules the printer already has. An update used to drop them unless every --with
    was typed again: the 'Printer screen' window disappeared from Fluidd and the modules' files stayed old.

    A module with files of its own is there when one of them is on the printer in a version of ours; a module that only
    edits a configuration file, when its lines (current or earlier ones) are in that file; a module that only patches
    bytes of a program, when those bytes are in it."""
    chosen = [m["id"] for m in selected if not m.get("default", True)]
    candidates = [m for m in build.load_modules()
                  if not m.get("default", True) and m["id"] not in chosen]
    history = load_history()
    own = {m["id"]: {path: spec for path, spec in m.get("files", {}).items() if "source" in spec}
           for m in candidates}
    paths = sorted({path for files in own.values() for path in files})
    shas = p.sha_many(paths) if hasattr(p, "sha_many") else {f: p.sha(f) for f in paths}
    found = []
    for m in candidates:
        mid = m["id"]
        if own[mid]:
            present = [path for path in sorted(own[mid]) if shas.get(path)]
            if any(shas[path] in history.get(path, []) or shas[path] == sha(build.source_bytes(m, own[mid][path]))
                   for path in present):
                found.append(mid)
            elif present:
                print("  Optional module %s: %s on the printer is not a version of ours - the module is not updated."
                      % (mid, ", ".join(present)))
            continue
        for path, spec in m.get("files", {}).items():
            patched = bool(spec.get("byte_edits"))
            data = p.read(path) if patched or spec.get("base") == "printer" and spec.get("edits") else None
            if data is not None and (has_byte_edits(data, spec) if patched
                                     else strip_config_edits(data, [m], path) != data):
                found.append(mid)
                break
    if not found:
        return selected
    detail("Optional modules already on this printer are kept and updated: %s."
           % ", ".join(found))
    return select(chosen + found)


def apply_config_edits(data, mods, path, reverse=False):
    for m in (reversed(mods) if reverse else mods):
        edits = m["files"][path].get("edits", [])
        if reverse:
            edits = [[new, old] for old, new in reversed(edits)]
        data = build.apply_edits(data, edits, "%s: %s" % (m["id"], path), any_eol=True)
    return data


def strip_config_edits(data, mods, path):
    """Take out the edits of every module, in its current or any earlier version.

    A module whose edits are not found is treated as not installed; the forward
    step afterwards proves that its original lines are really there."""
    for m in reversed(mods):
        spec = m["files"][path]
        for edits in [spec.get("edits", [])] + spec.get("previous", []):
            undo = [[new, old] for old, new in reversed(edits)]
            try:
                data = build.apply_edits(data, undo, "%s: %s" % (m["id"], path), any_eol=True)
                break
            except build.BuildError:
                continue
    return data


def load_history():
    """Every result this project ever produced for a file: earlier releases (LOCK-history.json) and the
    current result with all modules (LOCK.json). The latter matters when a printer has an optional module
    and the installer now runs without it."""
    path = build.MODULES / "LOCK-history.json"
    history = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if build.LOCK.is_file():
        for name, digest in json.loads(build.LOCK.read_text(encoding="utf-8")).items():
            history.setdefault(name, []).append(digest)
    return history


def only_our_places_differ(path, current):
    """True when `current` is the 02.04 original of `path` and differs from it ONLY in the places our modules edit.

    A file that several modules edit (the Fluidd web page) used to be recognised only by its whole SHA-256 against a list
    of results we had produced. That list cannot know a printer that has just some optional modules, or an older release
    of one edit, so such a file was refused although every byte was ours (a user's report). Here every place any of our
    modules edits (the original text of each edit, found exactly once in the original) is cut out; the rest of the file
    must be identical to the original, and what stands in those places does not matter: it is replaced anyway. A change
    anywhere else - another tool, a hand edit, a different Fluidd - still stops the installer."""
    mods = [m for m in build.load_modules()
            if path in m.get("files", {}) and m["files"][path].get("edits")
            and "source" not in m["files"][path] and "generator" not in m["files"][path]
            and m["files"][path].get("base") != "printer"]
    if not mods:
        return False
    original = firmware.extract_many([path])[path]
    spans = []
    for m in mods:
        for old, _new in m["files"][path]["edits"]:
            old = old.encode("utf-8")
            if original.count(old) != 1:
                return False  # not a place we can name: do not guess
            at = original.index(old)
            spans.append((at, at + len(old)))
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    gaps, at = [], 0
    for start, end in merged:
        gaps.append(original[at:start])
        at = end
    gaps.append(original[at:])
    if not current.startswith(gaps[0]):
        return False
    here = len(gaps[0])
    for gap in gaps[1:-1]:
        found = current.find(gap, here)
        if found < 0:
            return False
        here = found + len(gap)
    last = gaps[-1]
    return len(current) - len(last) >= here and current.endswith(last)


OTHER_MODS_HINT = ("\nIf this printer has other modifications (other community fixes, manual edits), put the "
                   "official 01.01.02.04 back first - re-install it from USB, see docs/RECOVERY.md option 2 "
                   "(it replaces your configuration: have a copy first, install.py backup) - "
                   "and run the installer again."
                   "\nIt can also be a half-restored printer: the version check only reads a manifest file, so a printer "
                   "that was restored with another tool, or went back from 01.01.03.x, can pass it while some files "
                   "(for example the Fluidd web files) still come from another version. If you report this, include the "
                   "SHA-256 above and what System > Version shows on the screen.")


class Plan(list):
    """The changes, plus how many of the modules' files were already our version (0 on a first install)."""
    already_ours = 0


def plan(p, selected, built=None):
    """[(path, new_bytes, kind, modules)] that must change on the printer."""
    files, owners = built or build.build(selected)
    index = firmware.load_index()["files"]
    history = load_history()
    by_id = {m["id"]: m for m in selected}
    changes, problems = Plan(), []
    on_printer = {path for path in files
                  if any(by_id[mid].get("files", {}).get(path, {}).get("base") == "printer" for mid in owners[path])}
    hashed = sorted(set(files) - on_printer)  # the others are read and edited, not compared by hash
    shas = p.sha_many(hashed) if hasattr(p, "sha_many") else {f: p.sha(f) for f in hashed}
    reads = p.read_many(sorted(on_printer)) if hasattr(p, "read_many") else {}
    for path in sorted(files):
        mods = [by_id[mid] for mid in owners[path]]
        if path in on_printer:
            current = reads[path] if path in reads else p.read(path)
            if current is None:
                problems.append("%s is missing" % path)
                continue
            try:
                new = apply_config_edits(strip_config_edits(current, mods, path), mods, path)
            except build.BuildError as exc:
                problems.append(str(exc))
                continue
            if new != current:
                changes.append((path, new, "config", owners[path]))
            elif strip_config_edits(current, mods, path) != current:
                changes.already_ours += 1
            continue
        new = files[path]
        current = shas[path]
        if current == sha(new):
            if current != index.get(path, {}).get("sha256"):
                changes.already_ours += 1
            continue
        if current is None:
            changes.append((path, new, "new", owners[path]))
        elif current == index.get(path, {}).get("sha256"):
            changes.append((path, new, "replace", owners[path]))
        elif current in history.get(path, []) or only_our_places_differ(path, p.read(path) or b""):
            changes.append((path, new, "upgrade", owners[path]))  # an earlier version of ours
        else:
            problems.append("%s is neither the 02.04 original nor a version of ours (its SHA-256 is %s)" % (path, current))
    for m in selected:
        g = m.get("generate")
        if g and g.get("kind") == "ethernet-mac":
            new = ethernet_mac_file(p)
            current = p.sha(g["path"])
            if current != sha(new):
                changes.append((g["path"], new, "new" if current is None else "generated", [m["id"]]))
        if g and g.get("kind") == "dns-fallback":
            current = p.read(g["path"])
            new = dns_fallback_file(current) if current is not None else None
            if new is None:
                print("  left alone (not QIDI's 02.04 network hook):", g["path"])
            elif new != current:
                changes.append((g["path"], new, "generated", [m["id"]]))
    if problems:
        raise InstallError("the printer is not in a state this installer knows (nothing was changed):\n  "
                           + "\n  ".join(problems) + OTHER_MODS_HINT)
    return changes


def ethernet_mac_file(p):
    uuid = p.read("/root/uuid")
    if not uuid:
        raise InstallError("/root/uuid not found - cannot make the Ethernet MAC file")
    digest = hashlib.md5(uuid).hexdigest()  # as /root/.set_mac.sh: cat /root/uuid | md5sum
    mac = "02:" + ":".join(digest[i:i + 2] for i in range(0, 10, 2))
    return ("# QIDI Q2: use the existing UUID-derived Ethernet identity before DHCP.\n"
            "# Generated for this printer; do not copy a rendered MAC to another printer.\n"
            "[Match]\nOriginalName=eth0\nPath=platform-ff4e0000.ethernet\n\n[Link]\n"
            "NamePolicy=keep kernel database onboard slot path\n"
            "AlternativeNamesPolicy=database onboard slot path\nMACAddressPolicy=none\n"
            "MACAddress=%s\n" % mac).encode()


DNS_HOOK = "/etc/dhcpcd.exit-hook"
DNS_QIDI = b'RAW_DNS_LIST="${RAW_DNS_LIST}114.114.114.114\\n8.8.8.8\\n223.5.5.5\\n"'
DNS_OURS = (b'RAW_DNS_LIST="${RAW_DNS_LIST}1.1.1.1\\n8.8.8.8\\n"'
            b'  # q2-0204-tweaked: global fallback DNS as in QIDI 03.02 (was 114.114.114.114 and 223.5.5.5)')


def dns_fallback_file(data, reverse=False):
    """QIDI's network hook with the fallback DNS of QIDI 03.02 (international): 1.1.1.1 and 8.8.8.8.

    02.04 writes the hook from its package scripts with the Chinese public DNS 114.114.114.114 and
    223.5.5.5 as fallbacks. Only that one line changes; anything else in the file stays as it is.
    Returns None when the line is not there (a hook this installer does not know: left alone)."""
    old, new = (DNS_OURS, DNS_QIDI) if reverse else (DNS_QIDI, DNS_OURS)
    if data.count(old) == 1:
        return data.replace(old, new)
    if data.count(new) == 1:
        return data
    return None


def default_owner(path):
    if path.startswith(("/etc/", "/usr/", "/root/")):
        return "root", "root", ("755" if path.endswith((".sh", ".so")) or path.endswith("/algo_app/main") else "644")
    return "qidi", "netdev", ("755" if path.endswith(".sh") else "644")


STATE_ACTIONS = (("chattr", "+i"), ("systemctl", "enable"), ("systemctl", "disable"))


def is_state_action(action):
    """Lock a folder, enable/disable a service, set a Moonraker database entry or the time zone."""
    return (tuple(action[:2]) in STATE_ACTIONS
            or action[0] in ("moonraker-db", "timezone", "pc-timezone", "fluidd-card", "fluidd-console-filters"))


ADDABLE_ACTIONS = {("chattr", "+i"), ("systemctl", "enable"), ("systemctl", "disable"),
                   ("systemctl", "daemon-reload"), ("systemctl", "restart")}


def printer_can_add(module, stock_index):
    """A module new to every install that the update from Fluidd can put on a printer by itself. Everything else waits
    for the installer on the PC: a question for the owner, the screen program, files made from QIDI's own or fetched
    from elsewhere, and settings that need the PC."""
    files = module.get("files", {})
    if not files or not module.get("default", True):
        return False
    if any(module.get(key) for key in ("generate", "question", "sources")):
        return False
    for path, spec in files.items():
        if spec.get("byte_edits") or spec.get("generator") or ("source" in spec and path in stock_index):
            return False
    return all(tuple(a[:2]) in ADDABLE_ACTIONS for a in module.get("actions", []))


TZ_NAME = __import__("re").compile(r"^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+){0,2}$")


def clean_timezone(name):
    """An IANA zone name like Europe/Warsaw from what the PC reports, or None."""
    if not name:
        return None
    name = name.strip().lstrip(":")
    if "zoneinfo/" in name:
        name = name.split("zoneinfo/", 1)[1]
    if name.startswith("/") or not TZ_NAME.match(name):
        return None  # a POSIX rule or a path that is not under zoneinfo
    return name


def pc_timezone():
    """The IANA time zone of the PC the installer runs on, or None."""
    import subprocess
    if os.name == "nt":
        from windows_zones import WINDOWS_TO_IANA
        try:
            name = subprocess.run(["tzutil", "/g"], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
        if name.endswith("_dstoff"):
            name = name[:-len("_dstoff")]
        return WINDOWS_TO_IANA.get(name)
    zone = clean_timezone(os.environ.get("TZ", ""))
    if zone:
        return zone
    return clean_timezone(os.path.realpath("/etc/localtime"))


# Fluidd's own default dashboard (QIDI's Fluidd 1.30.5 bundle), used when the printer has none saved yet
FLUIDD_DEFAULT_DASHBOARD = {
    "container1": [{"id": i, "enabled": e, "collapsed": False} for i, e in (
        ("printer-status-card", True), ("box-card", True), ("spoolman-card", False), ("camera-card", True),
        ("toolhead-card", True), ("macros-card", False), ("outputs-card", True), ("runout-sensors-card", False),
        ("printer-limits-card", False), ("retract-card", False))],
    "container2": [{"id": i, "enabled": e, "collapsed": False} for i, e in (
        ("temperature-card", True), ("sensors-card", True), ("console-card", True), ("jobs-card", True),
        ("job-queue-card", False), ("gcode-preview-card", False), ("bed-mesh-card", False))],
}


def fluidd_layouts_with_card(current, card):
    """Fluidd's saved layouts with `card` switched on in every dashboard layout (None: already on)."""
    layouts = json.loads(current) if current else {}
    if not isinstance(layouts, dict):
        layouts = {}
    layouts = json.loads(json.dumps(layouts))
    if not any(name.startswith("dashboard") for name in layouts):
        layouts["dashboard"] = json.loads(json.dumps(FLUIDD_DEFAULT_DASHBOARD))
    changed = False
    for name, layout in layouts.items():
        if not name.startswith("dashboard") or not isinstance(layout, dict):
            continue
        cards = [c for col in layout.values() if isinstance(col, list) for c in col if isinstance(c, dict)]
        found = [c for c in cards if c.get("id") == card]
        if not found:
            last = [col for col in layout.values() if isinstance(col, list)]
            if last:
                last[-1].append({"id": card, "enabled": True, "collapsed": False})
                changed = True
        for c in found:
            if not c.get("enabled"):  # a card the user only collapsed stays as it is
                c["enabled"], c["collapsed"] = True, False
                changed = True
    return layouts if changed else None


def fluidd_console_filters_with(current, wanted):
    """Fluidd's saved console filters plus the `wanted` ones, or None when nothing has to change (console_filters.py)."""
    import console_filters  # here, not at the top: an update half written must still be able to load the installer
    return console_filters.merged(current, wanted)


def resolve_action(p, action):
    """Turn an action that depends on the PC or on the printer's current settings into a plain one.

    ["pc-timezone"] -> ["timezone", <the PC's zone>]
    ["fluidd-card", <card>] -> ["moonraker-db", "fluidd", "layout.layouts", <layouts with the card on>]
    ["fluidd-console-filters", <JSON list of {"id","name","value"[,"type","was","merged"]}>] -> ["moonraker-db", "fluidd", "console.consoleFilters", <filters>]
    None when there is nothing to do (or the PC's zone is not known)."""
    if action[0] == "pc-timezone":
        zone = pc_timezone()
        if zone and hasattr(p, "has_timezone") and not p.has_timezone(zone):
            print("Time zone %s of this PC is not known to the printer - left as it is." % zone)
            zone = None
        return ["timezone", zone] if zone else None
    if action[0] == "fluidd-console-filters":
        current = p.db_value("fluidd", "console.consoleFilters") if hasattr(p, "db_value") else None
        filters = fluidd_console_filters_with(current, json.loads(action[1]))
        return None if filters is None else ["moonraker-db", "fluidd", "console.consoleFilters", json.dumps(filters)]
    if action[0] == "fluidd-card":
        current = p.db_value("fluidd", "layout.layouts") if hasattr(p, "db_value") else None
        layouts = fluidd_layouts_with_card(current, action[1])
        return None if layouts is None else ["moonraker-db", "fluidd", "layout.layouts", json.dumps(layouts)]
    return action


def confirm_pending(p, found):
    """Files a run sent to the printer without hearing back (the connection was lost): ask the printer which of them
    it wrote, and mark those as installed, so that the next run and the uninstall know about them."""
    if p is None:
        return
    for backup in found:
        try:
            record = json.loads((backup / "install.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pending = [(path, e) for path, e in record.get("files", {}).items() if "pending" in e]
        if not pending:
            continue
        for path, entry in pending:
            current, old = p.sha(path), entry.get("old_sha256")
            # a config file may have been saved again by the printer since: anything but the file from before counts.
            # A record without these fields (another version, an edited file) proves nothing.
            if current is not None and (current == entry.get("new_sha256") or (
                    entry.get("kind") == "config" and old is not None and current != old)):
                entry["installed"] = True
            del entry["pending"]
        (backup / "install.json").write_text(json.dumps(record, indent=1), encoding="utf-8")


def unfinished_modules(host, backups=BACKUPS, p=None):
    """Modules whose files the newest run put on the printer before it stopped, or that it was itself
    finishing for an earlier run (restarts still owed)."""
    found = host_backups(host, backups, p)
    if not found:
        return set()
    confirm_pending(p, found)
    record = json.loads((found[-1] / "install.json").read_text(encoding="utf-8"))
    if record.get("complete", True):
        return set()
    return ({mid for e in record["files"].values() if e.get("installed") for mid in e.get("modules", [])}
            | set(record.get("resumed", [])))


def pending_actions(p, selected, changes, resumed=()):
    """[(module, action)] that still have to run.

    State actions (lock a folder, enable/disable a service, set a Moonraker
    database entry) run only when not already in effect; other actions (daemon-reload, restart a service) only for
    modules whose files change in this run."""
    touched = {mid for _, _, _, mods in changes for mid in mods} | set(resumed)
    out = []
    units = [a[-1] for m in selected for a in m.get("actions", []) if a[:2] in (["systemctl", "enable"], ["systemctl", "disable"])]
    if units and hasattr(p, "prefetch_units"):
        p.prefetch_units(units)  # one command instead of one per service
    for m in selected:
        for action in m.get("actions", []):
            if is_state_action(action):
                action = resolve_action(p, action)
                if action is not None and p.needs(action):
                    out.append((m["id"], action))
            elif m["id"] in touched:
                out.append((m["id"], action))
    return out


# ------------------------------------------------------------------ modules that left the project
# An update used to leave them running on the printer without a word (algo-app-recycle, seen on 27.11.2026). They are
# taken off now - but only files in a version this project released (LOCK-history.json). A release lists them in its
# signed manifest ("retired"), so the update from Fluidd takes them off too. Entry: {"id", "since", "service" (a systemd
# unit or None), "folder" (removed when empty, or None), "files"}; the last released files of a module stay in LOCK-history.json.
RETIRED = (
    {"id": "algo-app-recycle", "since": "1.4.1", "service": "q2-algo-recycle.service",
     "folder": "/usr/local/lib/q2-algo-recycle",
     "files": ("/etc/systemd/system/q2-algo-recycle.service",
               "/usr/local/lib/q2-algo-recycle/q2_algo_recycle.sh")},
)


def find_retired(p):
    """[(module, its files on the printer)] to take off. A module with a changed file is reported and left alone."""
    if not RETIRED:
        return []
    history = load_history()
    found = []
    for m in RETIRED:
        shas = {path: p.sha(path) for path in m["files"]}
        present = [path for path in m["files"] if shas[path] is not None]
        changed = [path for path in present if shas[path] not in history.get(path, [])]
        if changed:
            print("  left alone: %s left the project in %s, but this file is not a version of ours: %s"
                  % (m["id"], m["since"], ", ".join(changed)))
        elif present:
            found.append((m, present))
    return found


def remove_retired(p, found):
    if not found:
        return
    check_idle(p)  # the question before may have been open for a long time
    for m, present in found:
        if m.get("service"):
            p.action(["systemctl", "disable", "--now", m["service"]], check=False)
        for path in present:
            p.remove(path)
        if m.get("folder"):
            p.action(["rmdir", m["folder"]], check=False)  # stays when something else is in it
        p.action(["systemctl", "daemon-reload"], check=False)
        print("Removed %s (no longer part of the project since %s)." % (m["id"], m["since"]))


# ------------------------------------------------------------------ install / uninstall
def progress(what, n, total):
    """One line that counts up, e.g. "Backup  12/203  [#####-----]"; a new line at the end. Without a window (the
    printer's journal, a pipe) only the finished count is written."""
    if total <= 0:
        return
    if not sys.stdout.isatty():
        if n >= total:
            print("%s %d/%d" % (what, n, total), flush=True)
        return
    width = 30
    done = int(width * n / total)
    end = "\n" if n >= total else ""
    sys.stdout.write("\r%s %4d/%d  [%s%s]%s" % (what, n, total, "#" * done, "-" * (width - done), end))
    sys.stdout.flush()


def write_changes(p, changes, record, save):
    """The files of the plan onto the printer, each marked in the record when it is there."""
    items = []
    for path, new, _, _ in changes:
        st = record["files"][path].get("stat")
        items.append((path, new) + tuple(st if st else default_owner(path)))
    count = [0]

    def written(path):
        entry = record["files"][path]
        entry.pop("pending", None)
        entry["installed"] = True
        save()
        count[0] += 1
        progress("Installing", count[0], len(items))

    if not hasattr(p, "install_many"):  # one at a time
        for path, new, owner, group, mode in items:
            p.install(new, path, owner, group, mode)
            written(path)
        return
    progress("Installing", 0, len(items))
    for batch in batches(items):
        def sending(batch=batch):
            for item in batch:  # from now on the printer may hold these, whether or not we hear about it
                record["files"][item[0]]["pending"] = True
            save()

        p.install_many(batch, sending, written)


def do_install(p, selected, changes, host, backups=BACKUPS, actions=None, resumed=None):
    check_idle(p)  # before the first write: "Install now?" may be answered long after the check at the start
    remove_retired(p, find_retired(p))  # also on an update from Fluidd (the manifest lists them in install.RETIRED)
    if resumed is None:
        resumed = unfinished_modules(host, backups, p)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = backups / ("printer-%s-%s" % (host.replace(":", "_"), stamp))
    (backup / "files").mkdir(parents=True)
    index = firmware.load_index()["files"]
    record = {"host": host, "printer_id": _printer_id(p), "time": stamp, "version": VERSION,
              "already_ours": getattr(changes, "already_ours", None),
              "modules": [m["id"] for m in selected], "resumed": sorted(resumed),
              "files": {}, "actions": [], "complete": False}
    stock = [path for path, _, kind, _ in changes if kind == "replace" and path in index]
    if stock:
        print("Backup: reading %d original file(s) from QIDI's official package (one pass, can take a minute)..."
              % len(stock), flush=True)
        stock = firmware.extract_many(stock)
    else:
        stock = {}
    stats = p.stat_many([path for path, _, kind, _ in changes if kind != "new"]) if hasattr(p, "stat_many") else None
    for n, (path, new, kind, mods) in enumerate(changes, 1):
        progress("Backup", n, len(changes))
        entry = {"modules": mods, "kind": kind, "new_sha256": sha(new)}
        if kind != "new":
            old = stock[path] if path in stock else p.read(path)
            target = backup / "files" / path.lstrip("/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(old)
            entry.update(old_sha256=sha(old), stat=stats[path] if stats is not None else p.stat(path))
        record["files"][path] = entry
    (backup / "modules.json").write_text(json.dumps(
        {m["id"]: {k: v for k, v in m["files"].items() if v.get("base") == "printer"} for m in selected},
        indent=1), encoding="utf-8")
    save = lambda: (backup / "install.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    save()
    if changes:  # a run that only restarts services has nothing to name
        print("Backup %s (%d file(s)): %s" % (getattr(p, "backup_place", "on the PC"), len(changes), backup))
    touched = {mid for _, _, _, mods in changes for mid in mods} | set(resumed)
    restarts = {r for m in selected for r in m.get("restart", []) if m["id"] in touched}
    stopped_busy = False
    try:
        write_changes(p, changes, record, save)
        if changes:
            detail("Installed %d file(s)" % len(changes))
        # Look again now the files are on the printer: "enable this service" was judged "not there, nothing to do"
        # when the plan was made, before the service file existed.
        fresh = pending_actions(p, selected, changes, resumed)
        actions = fresh if actions is None else list(actions) + [a for a in fresh if a not in actions]
        if actions or restarts:
            stopped_busy = True
            check_idle_before_restart(p, "the installer")
            stopped_busy = False
        for n, (mid, action) in enumerate(actions, 1):
            done = True
            if action[0] == "moonraker-db" and hasattr(p, "db_value"):
                before = p.db_value(action[1], action[2])  # put back exactly this on uninstall
                # nothing there before: the module's factory value if it names one, else remove it again
                action = action[:4] + [before if before is not None else (action[4] if len(action) > 4 else None)]
            if action[0] == "timezone" and hasattr(p, "timezone"):
                action = action[:2] + [p.timezone()]  # the zone before, for uninstall
            if action[0] == "timezone":
                try:
                    p.action(action[:2])
                except InstallError as exc:  # a clock setting is not worth a half-finished install
                    print("Time zone not changed:", str(exc).splitlines()[0])
                    done = False
            else:
                p.action(action[:4] if action[0] == "moonraker-db" else action)
            if done:
                record["actions"].append(action)
                save()
                detail("Done: %s" % describe_action(action))
            if has_log():
                progress("Settings and services", n, len(actions))
        if restarts:  # again: the actions above can take a while
            stopped_busy = True
            check_idle_before_restart(p, "the installer")
            stopped_busy = False
        for name in RESTART_ORDER:
            if name in restarts:
                p.restart(name)
                detail("Restarted %s" % name)
        if restarts and has_log():
            print("Restarted: %s" % ", ".join(RESTART_NAMES.get(r, r) for r in RESTART_ORDER if r in restarts))
        record["complete"] = True
    finally:
        save()
        if not record["complete"] and not stopped_busy and (
                resumed or any(e.get("installed") or e.get("pending") for e in record["files"].values())):
            print("\nNOT FINISHED. Some files are already on the printer, but the services were not restarted.\n"
                  "Do not print yet: run the installer again (it continues where it stopped), or turn the\n"
                  "printer off and on. Backup of this run: %s" % backup)
    print("Done.")
    return backup


# ------------------------------------------------------------------ memory limits check (zram-swap)
LIMITS_COMMAND = (
    "echo Z=$(test -e /sys/block/zram0 && echo 1 || echo 0); "
    "echo SW=$(grep -c '^/dev/zram0 ' /proc/swaps); "
    "echo H=$(systemctl show algo_app -p MemoryHigh --value); "
    "echo S=$(cat /run/q2-zram.status 2>/dev/null | tr '\n' '|')")


# The printer's own check ran when its service was enabled, which can be before the installer's last restart of the AI
# service: its file may describe the old process. So it is started again, from a deleted file, before it is read.
LIMITS_RERUN = "rm -f /run/q2-zram.status; systemctl restart q2-zram-check.service"


def limits_check(p, selected, wait=60, sleep=time.sleep):
    """After the install: are the memory limits really in place? Reads what the printer's own check
    (q2-zram-check, /run/q2-zram.status) found and whether zram is swapping. Read only; any problem here
    is reported and never fails the install. Returns ok / problem / skipped / pending / error / None."""
    if not any(m["id"] == "zram-swap" for m in selected):
        return None
    try:
        p._run(LIMITS_RERUN, sudo=True, check=False)
        info = {}
        for _ in range(max(1, wait // 3)):
            data = p._run(LIMITS_COMMAND, sudo=True, check=False)
            info = dict(line.split("=", 1) for line in (data or b"").decode("utf-8", "replace").splitlines()
                        if "=" in line)
            if info.get("Z") == "0" or info.get("S"):
                break  # no zram on this kernel, or the check has written its result
            sleep(3)
        if info.get("Z") != "1":
            print("Memory limits: not checked (this is the factory kernel: it has no zram and the AI service "
                  "limit is QIDI's own).")
            return "skipped"
        status = [l for l in info.get("S", "").split("|") if l.strip()]
        if not status:
            print("Memory limits: the printer's check has not finished yet. Look at /run/q2-zram.status in a minute.")
            return "pending"
        problems = [l for l in status[1:]] if len(status) > 1 else []
        if info.get("SW") != "1":
            problems.append("zram swap is not active")
        if "all in place" in status[0] and not problems:
            high = info.get("H", "")
            mb = " (AI service limit %d MB)" % (int(high) // 1048576) if high.isdigit() else ""
            print("Memory limits: all in place - zram swap active%s." % mb)
            return "ok"
        print("Memory limits: PROBLEM - the printer reports:")
        for line in problems or status:
            print("  " + line)
        print("  The installer itself changed nothing. Details: /run/q2-zram.status on the printer.")
        return "problem"
    except Exception as exc:  # a check, never a reason to fail the install
        print("Memory limits could not be checked:", str(exc).splitlines()[0] if str(exc) else exc)
        return "error"


# ------------------------------------------------------------------ toolhead check (thr-accel-check)
THR_FILES = ("bootloader.bin", "application.bin", "report.json")
THR_SAVE_DIR = "/home/qidi/printer_data/config/q2_thr_backup"
THR_DOC = "docs/TOOLHEAD_ACCELEROMETER.md"
THR_INTRO = (
    "QIDI's Q2 toolhead firmware has a known bug: the accelerometer delivers about 390 samples a second instead of "
    "1600, so the input shaper calibration sees only part of the vibrations (QIDI_Q2 #39). Most Q2 printers have it.")


def toolhead_check(p, backups=BACKUPS, wait=90, sleep=time.sleep):
    """Run TWEAKED_THR_CHECK SAVE=1 once, print its result, keep the toolhead backup on the PC, remove it from
    the printer. Read only on the toolhead; any problem here is reported and never fails the install."""
    for _ in range(max(1, wait // 3)):
        try:
            if p.http_json("/printer/info")["result"]["state"] == "ready":
                break
        except (InstallError, ValueError, KeyError, TypeError):
            pass
        sleep(3)
    else:
        print("Toolhead check skipped: Klipper is not ready.")
        return None
    if "q2_thr_check" not in p.http_json("/printer/objects/list")["result"]["objects"]:
        print("Toolhead check skipped: TWEAKED_THR_CHECK is not loaded.")
        return None
    try:
        check_idle(p)  # the check sends G-code: never into a running print
    except InstallError as exc:
        print("Toolhead check skipped:", exc)
        return None
    print("Toolhead check (read only, about a minute) ...")
    p.gcode("TWEAKED_THR_CHECK SAVE=1")
    result = p.http_json("/printer/objects/query?q2_thr_check")["result"]["status"]["q2_thr_check"]
    if not result.get("done"):
        print("Toolhead check: no result.")
        return None
    for line in result.get("lines", []):
        print("  " + line)
    if result.get("state") == "bug":
        print("  What to do: nothing is required - the printer works as it is. Fixing it means rewriting the "
              "toolhead firmware by hand, at your own risk. Read " + THR_DOC + " first.")
    saved = result.get("saved")
    if not saved:
        return result
    target = Path(backups) / ("toolhead-%s-%s" % (result["bootloader_sha256"][:8], result["application_sha256"][:8]))
    if not all((target / name).is_file() for name in THR_FILES):
        target.mkdir(parents=True, exist_ok=True)
        for name in THR_FILES:
            data = p.read(posixpath.join(saved, name))
            if data is None:
                raise InstallError("toolhead backup incomplete: %s" % name)
            (target / name).write_bytes(data)
        print("  Toolhead backup on the PC:", target)
    else:
        print("  Toolhead backup already on the PC:", target)
    p.remove_tree(saved)
    return result


def toolhead_offer(p, mode="ask", read=input, backups=BACKUPS):
    """The installer's question: check this printer's toolhead? Read only; never fails the install."""
    if mode == "no":
        return None
    print()
    print(THR_INTRO)
    if mode == "ask":
        try:
            answer = read("Check whether this printer has it (read only, about a minute)? [Y/n] ")
        except (EOFError, KeyboardInterrupt):
            return None
        if answer.strip().lower() in ("n", "no"):
            print("Skipped. You can check any time: TWEAKED_THR_CHECK in the Fluidd console (%s)." % THR_DOC)
            return None
    return toolhead_check(p, backups)


def describe_action(action):
    if action[0] == "moonraker-db" and len(action[3]) > 60:
        return "moonraker-db %s %s (%d characters)" % (action[1], action[2], len(action[3]))
    if action[0] == "timezone":
        return "timezone %s" % action[1]
    return " ".join(str(a) for a in action[:4] if a is not None)


def undo_action(action):
    if action[0] == "moonraker-db":
        # 5th element: the value to put back on uninstall; None = there was none, so remove it again
        if len(action) > 4:
            return action[:3] + [action[4]] if action[4] is not None else ["moonraker-db-delete"] + action[1:3]
        return None
    if action[0] == "timezone":
        return ["timezone", action[2]] if len(action) > 2 and action[2] else None
    for key, fn in UNDO_ACTIONS.items():
        if tuple(action[:2]) == key:
            return fn(action)
    return None


def _folder_files(folder):
    return {f.relative_to(folder).as_posix(): f.read_bytes() for f in folder.rglob("*") if f.is_file()}


def save_config_copy(p, host, backups=None):
    """Copy the printer's whole configuration folder to the PC and say where; None when the printer has no such folder.

    Made before the installer checks or advises anything: QIDI's update package from USB empties that folder. When
    nothing changed since the last copy, that copy is returned. The name does not start with "printer-", so it is never
    taken for the backup of an install."""
    files = p.config_files()
    if not files:
        return None
    backups = Path(BACKUPS if backups is None else backups)
    stem = "config-%s-" % host.replace(":", "_")
    try:
        older = sorted(f for f in backups.glob(stem + "*") if f.is_dir() and not f.name.endswith(".part"))
        if older and _folder_files(older[-1]) == files:
            return older[-1]
        stamp = stem + time.strftime("%Y%m%d-%H%M%S")
        folder, number = backups / stamp, 1
        while folder.exists():
            number += 1
            folder = backups / ("%s-%d" % (stamp, number))
        part = folder.with_name(folder.name + ".part")  # a copy cut short never looks like a whole one
        for name, data in files.items():
            target = part / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        part.rename(folder)
    except OSError as exc:
        raise InstallError("could not save the copy of your configuration on this PC, so nothing was changed: %s" % exc)
    return folder


def _printer_id(p):
    get = getattr(p, "printer_id", None)
    try:
        return get() if get else None
    except Exception:  # an ID is a help, never a reason to stop
        return None


def host_backups(host, backups=BACKUPS, p=None):
    """This printer's backup folders, oldest first - whichever address (home network, Tailscale) was used.

    A backup belongs to the printer when it carries the same printer ID. Older backups (no ID yet) belong to
    it when they were made over the same address, or over an address whose saved SSH key is this printer's."""
    pid = _printer_id(p)
    known_as = getattr(p, "known_as", None)
    found = []
    for b in backups.glob("printer-*-*"):
        try:
            record = json.loads((b / "install.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        other = record.get("host") or b.name[len("printer-"):].rsplit("-", 2)[0]
        if pid and record.get("printer_id"):
            mine = record["printer_id"] == pid
        elif other.replace(":", "_") == host.replace(":", "_"):
            mine = True
        else:
            try:
                mine = bool(known_as and known_as(other))
            except Exception:
                mine = False
        if mine:
            found.append((record.get("time", ""), b.name, b))
    return [b for _, _, b in sorted(found)]


def is_first_install(record):
    """A run on a printer with QIDI's files (fresh or reflashed): it changed files and none was ours already.

    Runs record how many of the modules' files were already our version; a run that only added new modules
    to an installed printer is therefore not mistaken for a first install. Records without that number
    (1.0) are judged by their own files: no "upgrade" among them."""
    kinds = [e.get("kind") for e in record.get("files", {}).values() if e.get("installed")]
    if not kinds or "upgrade" in kinds:
        return False
    already = record.get("already_ours")
    return already is None or already == 0


def merged_record(found):
    """One uninstall plan from the backups of a printer (oldest first).

    Backups older than the newest first install (e.g. from before a reflash) no longer describe the
    printer and are left out. Each file goes back to what was there before OUR FIRST change of it
    (the oldest backup that installed it); "changed since install" is judged against our latest
    version (the newest one). Config files are cleaned of the edits of every module that changed them,
    each with its newest edits (also a module left out of a later run). Actions are undone
    newest run first. Returns (files, actions, complete) - complete is False when no first install
    is among the backups (the originals may then be missing)."""
    records = [(b, json.loads((b / "install.json").read_text(encoding="utf-8"))) for b in found]
    start, complete = 0, False
    for i in range(len(records) - 1, -1, -1):
        if is_first_install(records[i][1]):
            start, complete = i, True
            break
    files, actions = {}, []
    for backup, record in records[start:]:
        for path, entry in record["files"].items():
            if not entry.get("installed"):
                continue
            edits = dict(files[path]["_edits"]) if path in files else {}
            if entry["kind"] == "config":
                edits.update((mid, backup) for mid in entry.get("modules", []))
            if path not in files:
                files[path] = dict(entry, _backup=backup, _edits=edits)
            else:
                first = files[path]
                first["new_sha256"] = entry["new_sha256"]
                first["_edits"] = edits
                if entry["kind"] == "config" or first["kind"] == "config":
                    files[path] = dict(entry, _backup=backup, kind="config", _edits=edits)
        actions.append(record.get("actions", []))
    return files, [a for run in reversed(actions) for a in reversed(run)], complete


# ------------------------------------------------------------------ after an update from Fluidd (module self-update)
UPDATE_VERSION = "/usr/local/lib/q2-update/VERSION"  # the update writes this file last
UPDATE_SERVICES = ["q2-update.path", "q2-update.service", "q2-update-resume.service"]
UPDATE_FOLDERS = ("/var/lib/q2-update", "/usr/local/lib/q2-update")  # its notes and requests; the folder of its files
UPDATE_PENDING = UPDATE_FOLDERS[0] + "/pending.json"  # the note of an update that is not finished
# The modules that are installed, for the uninstall from the PC. The PC writes it after a run that finished, the
# update from Fluidd after each update; "added": put there by the update, so no backup on any PC knows them.
MODULE_LIST = UPDATE_FOLDERS[0] + "/modules.json"
UPDATE_BUSY = ("activating", "active", "reloading", "deactivating")


def parse_module_list(data):
    """(installed modules, those the update from Fluidd added); two empty lists for a missing or damaged list."""
    try:
        found = json.loads(data.decode("utf-8"))
        return tuple(sorted({str(mid) for mid in found[key]}) for key in ("modules", "added"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return [], []


def module_list_bytes(modules, added):
    return (json.dumps({"modules": sorted(modules), "added": sorted(added)}, indent=1) + "\n").encode("utf-8")


def read_module_list(p):
    return parse_module_list(p.read(MODULE_LIST)) if p.sha(MODULE_LIST) else ([], [])


def write_module_list(p, ids):
    """After a run of the installer that finished. Only a printer with the update from Fluidd keeps the list."""
    if "self-update" not in ids:
        return
    modules, added = read_module_list(p)
    data = module_list_bytes(set(modules) | set(ids), added)
    if p.sha(MODULE_LIST) != sha(data):
        p.install(data, MODULE_LIST, "root", "root", "644")


def check_updater_idle(p):
    """After a power cut the printer may finish an update on its own for several minutes: two writers at once would leave
    a mix of old and new files."""
    if not hasattr(p, "prefetch_units"):
        return  # a pretend printer without services
    p.prefetch_units(["q2-update.service"])  # a fresh answer: a question may have been open for a long time
    if p._unit_state("q2-update.service")[2] in UPDATE_BUSY:
        raise PrinterBusy("the printer is working on an update from Fluidd right now (after a power cut this can take "
                          "about 10 minutes): wait and run this again")


def close_unfinished_update(p):
    """The installer is about to set the files itself. A note left by an update from Fluidd that never finished would
    later make the printer put old files back over them: it acts by itself after a start."""
    if p.sha(UPDATE_PENDING) is None:
        return
    check_idle(p)  # nothing changes while a print runs
    p.remove(UPDATE_PENDING)
    p.action(["rm", "-rf", UPDATE_FOLDERS[0] + "/run"], check=False)
    print("An update from Fluidd that never finished is closed: this installation replaces it.")


def version_numbers(text):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", text.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def check_not_newer(p):
    """After an update from Fluidd the printer can be ahead of this copy of the project, which then cannot know its
    files: it would call them changed by somebody else, or leave half of them behind."""
    data = p.read(UPDATE_VERSION)
    there = version_numbers(data.decode("utf-8", "replace")) if data else None
    here = version_numbers(VERSION)
    if there and here and there > here:
        raise InstallError("this printer runs Tweaked %s and this copy of the project is %s: get the newest version of "
                           "the project and run it again (nothing was changed)."
                           % (".".join(map(str, there)), VERSION))


def is_our_version(p, path, mods, history):
    """True when the printer's file is a version of ours: one this copy lists as released, or QIDI's original with only
    our modules' changes in it (an update on a printer without some module makes results that are on no list)."""
    if p.sha(path) in history.get(path, []):
        return True
    stock = firmware.load_index()["files"].get(path, {}).get("sha256")
    editors = [m for m in mods if m.get("files", {}).get(path, {}).get("edits") and "source" not in m["files"][path]]
    return bool(stock and editors) and sha(strip_config_edits(p.read(path), editors, path)) == stock


def take_out(data, mods, path):
    """Reverse the change every module made to a configuration file, in the version the PC wrote or in the one a later
    update wrote (the longest that fits first: a shorter one can be part of it). BuildError: a module's lines are gone."""
    for m in reversed(mods):
        spec = m["files"][path]
        versions = [edits for edits in [spec.get("edits", [])] + spec.get("previous", []) if edits]
        problem = build.BuildError("%s: no change of %s is known" % (path, m["id"]))
        for edits in sorted(versions, key=lambda edits: -sum(len(new) for _, new in edits)):
            try:
                data = build.apply_edits(data, [[new, old] for old, new in reversed(edits)],
                                         "%s: %s" % (m["id"], path), any_eol=True)
                break
            except build.BuildError as exc:
                problem = exc
        else:
            raise problem
    return data


def remove_added_by_update(p, mods, listed, history):
    """What an update added or changed that no PC backup lists. Called only when the first install is among the backups:
    then none of these files was ours before, so our new files go, QIDI's files get their original back and our lines
    leave the configuration files."""
    index = firmware.load_index()["files"]
    paths = {}
    for m in mods:
        for path, spec in m.get("files", {}).items():
            if path not in listed and "generator" not in spec:
                paths.setdefault(path, []).append(m)
    for path, owners in sorted(paths.items()):
        config = [m for m in owners if m["files"][path].get("base") == "printer"]
        if config:
            data = p.read(path)
            if data is not None and strip_config_edits(data, config, path) != data:
                p.install(strip_config_edits(data, config, path), path, *(p.stat(path) or default_owner(path)))
                print("  restored (changed by an update):", path)
            continue
        current = p.sha(path)
        if current is None or current == index.get(path, {}).get("sha256"):
            continue
        sources = {sha(build.source_bytes(m, m["files"][path]))
                   for m in owners if "source" in m["files"][path]}
        if current not in sources and not is_our_version(p, path, owners, history):
            print("  left alone (not ours):", path)
        elif path in index:
            p.install(firmware.extract(path), path, *(p.stat(path) or default_owner(path)))
            print("  original back (changed by an update):", path)
        else:
            if path.startswith("/etc/systemd/system/"):
                p.action(["systemctl", "disable", "--now", path.rsplit("/", 1)[-1]], check=False)
            p.remove(path)
            print("  removed (added by an update):", path)


def remove_update_folders(p):
    p.action(["rm", "-rf", UPDATE_FOLDERS[0]], check=False)
    p.action(["rmdir", UPDATE_FOLDERS[1]], check=False)  # stays when something else is in it


def do_uninstall(p, backup):
    found = backup if isinstance(backup, list) else [backup]
    confirm_pending(p, found)
    files, all_actions, complete = merged_record(found)
    check_idle(p)
    check_not_newer(p)
    project, history = build.load_modules(), load_history()
    ids = {mid for b in found for mid in json.loads((b / "install.json").read_text(encoding="utf-8")).get("modules", [])}
    listed, added = read_module_list(p)
    ids |= set(listed)
    installed = [m for m in project if m["id"] in ids]
    fetched = [m for m in installed if m["id"] in added]  # added from Fluidd: ours, though no backup says so
    updater = "self-update" in ids
    # A later run of this installer may have backed up what the update put there: that is not an original to go back to.
    made = {path for m in fetched for path, spec in m.get("files", {}).items() if spec.get("base") != "printer"}
    made -= {path for m in installed if m not in fetched for path in m.get("files", {})}
    files = {path: entry for path, entry in files.items() if path not in made}
    remove_retired(p, find_retired(p))
    if updater:
        p.action(["systemctl", "stop"] + UPDATE_SERVICES, check=False)  # no update may run while the files go back
    if not complete:
        print("Note: no backup of a first install of this printer was found (lost, or made in another project\n"
              "folder). Files that were already ours before the oldest backup cannot be put back from it;\n"
              "afterwards run: py tools/install.py uninstall --from-stock --host <IP>  to be sure.")
    for path, entry in sorted(files.items()):
        backup = entry["_backup"]
        if entry["kind"] != "config" and p.sha(path) not in (entry["new_sha256"], None):
            if p.sha(path) == entry.get("old_sha256"):
                continue  # already put back (by a run that stopped because the printer was busy)
            if not is_our_version(p, path, project, history):  # a later version of ours goes back like this one
                print("  left alone (changed since install):", path)
                continue
        if entry["kind"] == "config":
            # take our edits out of the file as it is now (keeps calibration saved since)
            edits = entry.get("_edits") or {mid: backup for mid in entry["modules"]}
            mods = []  # in the order the modules were first installed
            for mid, b in edits.items():
                spec = dict(json.loads((b / "modules.json").read_text())[mid][path])
                later = next((m["files"].get(path, {}) for m in project if m["id"] == mid), {})
                spec["previous"] = spec.get("previous", []) + [later.get("edits", [])] + later.get("previous", [])
                mods.append({"id": mid, "files": {path: spec}})
            current = p.read(path)
            try:
                old = take_out(current, mods, path)
            except build.BuildError:
                print("  left alone (our edits not found):", path)
                continue
            if updater:  # lines a later update added for another installed module
                old = strip_config_edits(old, [m for m in installed if m["id"] not in edits
                                               and m.get("files", {}).get(path, {}).get("base") == "printer"], path)
            owner, group, mode = entry["stat"]
            p.install(old, path, owner, group, mode)
        elif "old_sha256" in entry:
            old = (backup / "files" / path.lstrip("/")).read_bytes()
            owner, group, mode = entry["stat"]
            p.install(old, path, owner, group, mode)
        else:
            p.remove(path)
        print("  restored:", path)
    if updater and (complete or fetched):
        remove_added_by_update(p, installed if complete else fetched, set(files), history)
    check_idle_before_restart(p, "the uninstall")
    for action in all_actions + [a for m in fetched for a in m.get("actions", []) if a not in all_actions]:
        undo = undo_action(action)
        if undo:
            p.action(undo, check=False)
    if updater:
        remove_update_folders(p)
    p.action(["systemctl", "daemon-reload"], check=False)
    for name in RESTART_ORDER:
        p.restart(name)
    print("Uninstalled using %d backup(s): %s" % (len(found), ", ".join(b.name for b in found)))


def do_uninstall_stock(p, selected):
    """Uninstall without a PC backup: put QIDI's originals from the official package back.

    Only files that are a version of ours are touched; anything else is reported and left."""
    check_idle(p)
    check_not_newer(p)
    remove_retired(p, find_retired(p))
    updater = any(m["id"] == "self-update" for m in selected)
    if updater:
        p.action(["systemctl", "stop"] + UPDATE_SERVICES, check=False)
    files, owners = build.build(selected)
    index = firmware.load_index()["files"]
    history = load_history()
    by_id = {m["id"]: m for m in selected}
    ours = {path: {sha(data)} | set(history.get(path, []))
            for path, data in files.items()}
    for m in selected:
        g = m.get("generate")
        if g and g.get("kind") == "dns-fallback":  # QIDI's own file: put its line back, never remove it
            data = p.read(g["path"])
            old = dns_fallback_file(data, reverse=True) if data is not None else None
            if old is not None and old != data:
                p.install(old, g["path"], *(p.stat(g["path"]) or default_owner(g["path"])))
                print("  restored:", g["path"])
        elif g:
            files[g["path"]] = None
            owners[g["path"]] = [m["id"]]
    shas = p.sha_many(sorted(files)) if hasattr(p, "sha_many") else {f: p.sha(f) for f in files}
    left = []
    for path in sorted(files):
        mods = [by_id[mid] for mid in owners[path]]
        current = shas.get(path)
        if current is None:
            continue
        if any(m.get("files", {}).get(path, {}).get("base") == "printer" for m in mods):
            data = p.read(path)
            stripped = strip_config_edits(data, mods, path)
            if stripped != data:
                st = p.stat(path) or default_owner(path)
                p.install(stripped, path, *st)
                print("  restored:", path)
            continue
        if path in index:
            if current == index[path]["sha256"]:
                continue
            if current in ours.get(path, set()):
                st = p.stat(path) or default_owner(path)
                p.install(firmware.extract(path), path, *st)
                print("  original back:", path)
            else:
                left.append(path)
        else:
            if files[path] is None or current in ours.get(path, set()):
                p.remove(path)
                print("  removed:", path)
            else:
                left.append(path)
    check_idle_before_restart(p, "the uninstall")
    for m in reversed(selected):
        for action in reversed(m.get("actions", [])):
            undo = undo_action(action)
            if undo:
                p.action(undo, check=False)
    if updater:
        remove_update_folders(p)
    p.action(["systemctl", "daemon-reload"], check=False)
    for name in RESTART_ORDER:
        p.restart(name)
    for path in left:
        print("  left alone (not ours):", path)
    print("Uninstalled using the official 01.01.02.04 originals.")


# ------------------------------------------------------------------ main
def remove_notify(p):
    try:
        notify_setup.remove(p)
    except Exception as exc:  # report, do not fail the uninstall
        print("Phone notification settings not removed:", exc)


def remove_tailscale(p):
    try:
        tailscale_setup.uninstall(p)
    except Exception as exc:  # the files are already back; report, do not fail the uninstall
        print("Tailscale not removed:", exc)


# ------------------------------------------------------------------ the window
# The window used to list every file path, every command and every module id (203 lines on a first install). It now says
# what changes, by name; the technical lines go to the log file only. Without a log file they are printed as before.
GROUPS = ("Printer screen", "Fluidd", "Camera AI", "QIDI Box and drying", "Printing and movement", "Klipper stability",
          "System and network", "Phone, notices and updates")
LIST_LIMIT = 20  # more changes than this (a first install) are counted by group
RESTART_NAMES = {"klipper": "Klipper", "moonraker": "Moonraker", "algo_app": "AI service",
                 "qidi-client": "printer screen"}


def has_log():
    return isinstance(sys.stdout, _Tee)


def detail(text):
    """A technical line: into the log file; on screen only when there is no log file to hold it."""
    if has_log():
        sys.stdout.log_only(text + "\n")
    else:
        print(text)


def short_path(path):
    try:
        return str(Path(path).relative_to(REPO))
    except ValueError:
        return str(path)


def _lf(data):
    return data.replace(b"\r\n", b"\n")


def _pairs(edits):
    return [(_lf(a.encode("utf-8")), _lf(b.encode("utf-8"))) for a, b in edits]


def _without(text, pairs):
    """`text` with these edits taken out again, or None when they are not all there."""
    for a, b in reversed(pairs):
        there = (b in text and not (b != a and b in a and a in text)) if b else a not in text
        if not there:
            return None
        if b:
            text = text.replace(b, a, 1)
    return text


def _versions_in(data, specs):
    """{module: n} for the modules of a shared file whose edits are in `data`: 0 = this version, 1 and up = an earlier one.

    specs: [(module, spec)] in the order they are applied. A module's lines are often not in one piece once later modules
    have worked inside or next to them, so the modules are taken out again one after the other, the last applied first.
    Of several versions that are all there, the one with the most text is the one installed."""
    text, found = _lf(data), {}
    for mid, spec in reversed(specs):
        best = None
        for n, edits in enumerate([spec.get("edits", [])] + spec.get("previous", [])):
            if not edits or len(edits[0]) != 2:
                continue
            pairs = _pairs(edits)
            rest = _without(text, pairs)
            size = sum(len(b) for _, b in pairs)
            if rest is not None and (best is None or size > best[0]):
                best = (size, n, rest)
        if best is not None:
            found[mid], text = best[1], best[2]
    return found


def _edit_state(current, spec, code, others, version):
    """(this run changes the module's own lines, some version of them is on the printer)

    version: what _versions_in found of the module on the printer. code: the file is a program file of ours in an earlier
    version, which need not be listed in the module - then QIDI's text being gone says that we are there. others: the
    specs of the file's other modules; text that one of them adds is not QIDI's text."""
    current = _lf(current)
    now = _pairs(spec.get("edits", []))
    before = [pair for edits in spec.get("previous", []) for pair in _pairs(edits)]
    added = [_lf(b.encode("utf-8")) for other in others for _, b in other.get("edits", [])]
    present = (version is not None
               or any(b and b not in a and b in current for a, b in now + before)
               or code and any(a and a not in current and not any(a in b for b in added) for a, _ in now))
    return version != 0, present


def _outside_patches(data, specs):
    """A program with every place any module patches blanked: what is left is the program itself."""
    data = bytearray(data)
    for spec in specs:
        for edits in [spec.get("byte_edits", [])] + spec.get("previous", []):
            for e in edits:
                if len(e) == 3 and e[0] + len(e[2]) // 2 <= len(data):
                    data[e[0]:e[0] + len(e[2]) // 2] = bytes(len(e[2]) // 2)
    return bytes(data)


def module_states(p, selected, changes, actions=()):
    """{module: "new" or "changed"} for the modules whose own part this run changes.

    Many modules share one file (a configuration file, the Fluidd page, the screen program), so the owners of a changed
    file are not enough: each module's own lines or patch are looked for in the printer's file and in the new one. A
    change that cannot be assigned names every module of that file rather than none."""
    by_id = {m["id"]: m for m in selected}

    def spec_of(mid, path):
        return by_id[mid].get("files", {}).get(path)

    wanted = [path for path, _, kind, mods in changes if kind not in ("new", "replace")
              and any(spec_of(mid, path) is not None and "source" not in spec_of(mid, path) for mid in mods)]
    reads = p.read_many(wanted) if wanted and hasattr(p, "read_many") else {}
    for path in wanted:
        if path not in reads:
            reads[path] = p.read(path)
    touched, present = set(), set()
    for path, new, kind, mods in changes:
        parts, versions = {}, None
        for mid in mods:
            spec = spec_of(mid, path)
            if kind in ("new", "replace") or spec is None:  # not there yet, QIDI's own file, or a generated one
                parts[mid] = (True, False)
            elif "source" in spec:
                parts[mid] = (True, True)  # an earlier version of the module's own file
            elif reads[path] is None:
                parts[mid] = (True, False)
            elif spec.get("byte_edits"):
                parts[mid] = (not has_byte_edits(reads[path], {"byte_edits": spec["byte_edits"]}),
                              has_byte_edits(reads[path], spec))
            else:
                others = [spec_of(other, path) or {} for other in mods if other != mid]
                if spec.get("edits"):
                    if versions is None:
                        versions = _versions_in(reads[path], [(other, spec_of(other, path)) for other in mods
                                                              if spec_of(other, path) and spec_of(other, path).get("edits")])
                    parts[mid] = _edit_state(reads[path], spec, kind == "upgrade", others, versions.get(mid))
                else:  # the whole program is built (screen-program); the other modules only patch it
                    parts[mid] = (_outside_patches(reads[path], others) != _outside_patches(new, others), True)
        if not any(t for t, _ in parts.values()):
            parts = {mid: (True, True) for mid in parts}
        touched.update(mid for mid, (t, _) in parts.items() if t)
        present.update(mid for mid, (_, here) in parts.items() if here)
    changed_paths = {path for path, _, _, _ in changes}
    present.update(mid for mid, m in by_id.items() if any(path not in changed_paths for path in m.get("files", {})))
    ours_here = bool(present) or bool(getattr(changes, "already_ours", 0))
    touched.update(mid for mid, action in actions if is_state_action(action))
    return {mid: "changed" if mid in present or (ours_here and not by_id[mid].get("files")) else "new"
            for mid in by_id if mid in touched}


def fixes(n, which=""):
    return "%d %s%s" % (n, which, "fix" if n == 1 else "fixes")


def show_window(selected, states, restarts, retired=()):
    print()
    if states or retired:
        print("What will change:\n")
    groups = list(GROUPS) + sorted({m.get("group", "Other") for m in selected} - set(GROUPS))
    for group in groups:
        named = [(m, states[m["id"]]) for m in selected if m.get("group", "Other") == group and m["id"] in states]
        if not named:
            continue
        if len(states) <= LIST_LIMIT:
            print("  " + group)
            for m, state in named:
                print("    %s %-48s %s" % ("+" if state == "new" else "*", m.get("short", m["id"]), state))
        else:
            counts = [(sum(1 for _, s in named if s == state), state) for state in ("new", "changed")]
            print("  %-28s %s" % (group, ", ".join("%d %s" % c for c in counts if c[0])))
    if retired:
        print("  No longer part of the project")
        for m, _ in retired:
            print("    - %-48s removed" % m["id"])
    if states or retired:
        print()
        if len(selected) > len(states):
            print("  %s: already up to date" % fixes(len(selected) - len(states), "other "))
    else:
        print("Everything is up to date: %s." % fixes(len(selected)))
    if restarts:
        print("  Restarts: %s" % ", ".join(RESTART_NAMES.get(r, r) for r in restarts))


def show_plan(p, selected, host, retired=()):
    """Show what would change; returns (changes, resumed, actions)."""
    with warnings.catch_warnings(record=True) as caught:  # QIDI's own code warns while it is checked
        warnings.simplefilter("always")
        changes = plan(p, selected)
    for w in caught:
        detail("Python warning: %s:%s: %s" % (w.filename, w.lineno, w.message))
    resumed = unfinished_modules(host, BACKUPS, p)
    if resumed:
        print("The last install stopped before the end - its restarts are done in this run.")
    actions = pending_actions(p, selected, changes, resumed)
    for path, _, kind, mods in changes:
        detail("  %-9s %s  (%s)" % (kind, path, ", ".join(mods)))
    for mid, action in actions:
        detail("  action    %s  (%s)" % (describe_action(action), mid))
    for m, present in retired:
        for path in present:
            detail("  %-9s %s  (%s, no longer part of the project)" % ("remove", path, m["id"]))
    detail("%d file(s) to change, %d action(s), %d module(s)." % (len(changes), len(actions), len(selected)))
    states = module_states(p, selected, changes, actions)
    for m in selected:
        if m["id"] in states:
            detail("  %-9s %s  (%s)" % (states[m["id"]], m.get("short", m["id"]), m["id"]))
    touched = {mid for _, _, _, mods in changes for mid in mods} | set(resumed)
    wanted = {r for m in selected for r in m.get("restart", []) if m["id"] in touched}
    show_window(selected, states, [name for name in RESTART_ORDER if name in wanted], retired)
    if has_log() and sys.stdout.path:
        print("  Details: %s" % short_path(sys.stdout.path))
    print()
    return changes, resumed, actions


def install_round(p, selected, host):
    """Install what is still missing for this selection (the question was the confirmation). True if anything was done."""
    changes, resumed, actions = show_plan(p, selected, host)
    if not (changes or actions or resumed):
        return False
    close_unfinished_update(p)
    do_install(p, selected, changes, host, actions=actions, resumed=resumed)
    return True


def configure_notify(p, host):
    try:
        check_idle(p)  # it restarts Moonraker
        notify_setup.configure(p, "yes", host=host)
    except Exception as exc:  # optional extra: never fail the install because of it
        print("Phone notifications step skipped:", exc)


def _ask_yes_no(question):
    try:
        return input("%s [y/N] " % question).strip().lower() in ("y", "yes", "t", "tak")
    except EOFError:
        return False


KERNEL_MODULE = "kernel-v6"


def kernel_step(p, mode, image, interactive):
    """The kernel step (tools/kernel.py: recovery partition + start flag), part of every install in a window (mode None;
    --kernel no leaves it out). The memory fixes of the AI service need this kernel. It writes partitions, so it keeps
    its own confirmations before the write. A problem here is a message, never a failed install."""
    if mode is None:
        mode = "yes" if interactive else "no"  # no one to confirm a partition write (scripted run)
    if mode == "ask" and not interactive:
        mode = "no"  # no one to ask (scripted run)
    if mode == "no":
        return
    try:
        kernel.offer(p, mode, image=image)
    except Exception as exc:  # kernel.offer does not raise; this is the second guard
        print("Kernel step skipped:", str(exc).splitlines()[0] if str(exc) else exc)


def optional_modules(selected, args, interactive, ask, round_fn, notify_fn, notify_wanted=None):
    """After the main install: every optional module (marked "default": false) that is not installed yet is offered one by
    one - question, then yes = installed right away, no = next question. Without a window to ask in (a scripted run) none is
    offered. Phone notifications keep their own question text and --notify; they are configured right after their install.
    Returns the selection including what was added."""
    notify_wanted = notify_wanted or notify_setup.wanted
    chosen = {m["id"] for m in selected if not m.get("default", True)}
    for m in build.load_modules():
        mid = m["id"]
        if m.get("default", True) or mid in chosen or mid == KERNEL_MODULE:
            continue  # the kernel has its own step (kernel_step), with its own questions
        if mid == "phone-notifications":
            mode = args.notify if (args.notify != "ask" or interactive) else "no"
            if not notify_wanted(mode):
                continue
        else:
            if not interactive:
                continue
            title = m.get("title", mid)
            if not ask("Install the optional module %s - %s?" % (mid, title)):
                continue
        trial = select(sorted(chosen | {mid}))
        if not round_fn(trial):
            print("  %s: nothing to do (already installed)." % mid)
        chosen.add(mid)
        selected = trial
        if mid == "phone-notifications":
            notify_fn()
    return selected


LOGS = REPO / "logs"


class _Tee(io.TextIOBase):
    """Everything printed also goes to a log file, so a message survives a closed window."""
    def __init__(self, stream, log, path=None):
        self.stream, self.log, self.path = stream, log, path

    def isatty(self):  # progress() counts up only in a window
        return self.stream.isatty()

    def write(self, text):
        self.stream.write(text)
        if text.startswith("\r") and not text.endswith("\n"):
            return len(text)  # a progress line that is still counting: only its last state goes in the log
        self.log_only(text)
        return len(text)

    def log_only(self, text):
        try:
            self.log.write(text)
            self.log.flush()
        except (OSError, ValueError):
            pass

    def flush(self):
        self.stream.flush()


def _start_log(command):
    try:
        LOGS.mkdir(exist_ok=True)
        path = LOGS / ("%s-%s.txt" % (command, time.strftime("%Y%m%d-%H%M%S")))
        log = open(path, "w", encoding="utf-8")
    except OSError:
        return None
    sys.stdout = _Tee(sys.stdout, log, path)
    sys.stderr = _Tee(sys.stderr, log, path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install QIDI Q2 02.04 Tweaked on the printer.")
    ap.add_argument("command", choices=("plan", "install", "uninstall", "backup"),
                    help="backup: only copy the printer's configuration folder to this PC")
    ap.add_argument("--host", required=True, help="printer IP address")
    ap.add_argument("--user", default="mks")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--with", dest="extra", action="append", default=[],
                    help="also install an optional module that is off by default (e.g. phone-notifications)")
    ap.add_argument("--tailscale", choices=("ask", "yes", "no"), default="ask",
                    help="install: optional Tailscale for remote access (ask = ask in the window)")
    ap.add_argument("--toolhead", choices=("ask", "yes", "no"), default="ask",
                    help="install: check the toolhead accelerometer bug, read only (ask = ask in the window)")
    ap.add_argument("--notify", choices=("ask", "yes", "no"), default="ask",
                    help="install: optional phone notifications through ntfy (ask = ask in the window)")
    ap.add_argument("--kernel", choices=("ask", "yes", "no"), default=None,
                    help="install: the tweaked kernel v6 (recovery partition + start flag), part of every install in a "
                         "window; it still confirms before it writes; the image is found next to the installer or "
                         "downloaded; ask = ask first; no = leave it out; a scripted run does nothing unless yes")
    ap.add_argument("--kernel-image", help="the kernel image file for --kernel (boot_v6.img; its SHA-256 is checked)")
    ap.add_argument("--orca", choices=("ask", "yes", "no"), default="ask",
                    help="install: add the project's OrcaSlicer profiles on this computer (ask = ask in the window)")
    ap.add_argument("--rehash", action="store_true",
                    help="hash every file on the printer again this time (normally only files that changed are hashed)")
    ap.add_argument("--backup", help="uninstall: backup folder (default: newest for this printer)")
    ap.add_argument("--from-stock", action="store_true",
                    help="uninstall without a PC backup, using the originals from the official 02.04 package")
    args = ap.parse_args(argv)
    log_path = _start_log(args.command) if argv is None else None
    print("QIDI Q2 02.04 Tweaked", VERSION)
    if log_path:
        detail("Log (no password in it): %s" % log_path)
    p = None
    saved = None
    try:
        p = SSHPrinter.open(args.host, args.user, args.port)
        if isinstance(p, SSHPrinter):
            p.use_hash_cache(HashCache(hash_cache_file(_printer_id(p), args.host)), rehash=args.rehash)
        saved = save_config_copy(p, args.host)  # first of all: whatever follows, the user's settings are on the PC
        if saved:
            print("Your configuration is saved on this PC: %s (private - do not send it to anyone)" % short_path(saved))
        if args.command == "backup":
            if not saved:
                raise InstallError("no configuration folder found on this printer - nothing was copied")
            return 0
        if args.command == "install":
            check_updater_idle(p)  # an uninstall stops the updater itself; plan changes nothing
        check_printer(p, require_idle=args.command != "plan")
        check_not_newer(p)  # before anything: an older copy of the project must not touch a printer updated since
        if args.command == "uninstall":
            if args.from_stock:
                remove_notify(p)
                do_uninstall_stock(p, select([m["id"] for m in build.load_modules()]))
                remove_tailscale(p)
                return 0
            found = [Path(args.backup)] if args.backup else host_backups(args.host, BACKUPS, p)
            if not found:
                raise InstallError("no backup for this printer in %s - try: uninstall --from-stock" % BACKUPS)
            remove_notify(p)
            do_uninstall(p, found)
            remove_tailscale(p)
            return 0
        extra = list(args.extra)
        if args.notify == "yes" and "phone-notifications" not in extra:
            extra.append("phone-notifications")
        selected = keep_installed(p, select(extra))
        retired = find_retired(p)
        changes, resumed, actions = show_plan(p, selected, args.host, retired)
        if args.command == "plan":
            return 0
        if changes or actions or resumed or retired:
            if input("Install now? Type yes: ").strip().lower() != "yes":
                print("Nothing changed.")
                return 0
            check_updater_idle(p)  # it may have started while the question was open
            if changes or actions or resumed:
                close_unfinished_update(p)
            remove_retired(p, retired)
            if changes or actions or resumed:
                do_install(p, selected, changes, args.host, actions=actions, resumed=resumed)
        write_module_list(p, [m["id"] for m in selected])
        if "phone-notifications" in extra:
            # asked for with --with / --notify yes: set it up right away (an update that only keeps it does not)
            configure_notify(p, args.host)
        # The optional extras, one after the other: question -> yes -> done (no -> next question).
        interactive = sys.stdin.isatty()
        selected = optional_modules(
            selected, args, interactive, _ask_yes_no,
            lambda sel: install_round(p, sel, args.host),
            lambda: configure_notify(p, args.host))
        write_module_list(p, [m["id"] for m in selected])  # with the extras answered yes to
        if any(m["id"] == "thr-accel-check" for m in selected):
            mode = args.toolhead
            if mode == "ask" and not sys.stdin.isatty():
                mode = "no"  # no one to ask (scripted run)
            try:
                toolhead_offer(p, mode)
            except Exception as exc:  # a check, never a reason to fail the install
                print("Toolhead check skipped:", str(exc).splitlines()[0] if str(exc) else exc)
        limits_check(p, selected)
        kernel_step(p, args.kernel, args.kernel_image, sys.stdin.isatty())
        mode = args.tailscale
        if mode == "ask" and not sys.stdin.isatty():
            mode = "no"  # no one to ask (scripted run)
        try:
            if mode != "no":
                check_idle(p)  # it restarts Moonraker
            tailscale_setup.offer(p, mode)
        except Exception as exc:  # optional extra: never fail the install because of it
            print("Tailscale step skipped:", exc)
        mode = args.orca
        if mode == "ask" and not sys.stdin.isatty():
            mode = "no"
        try:
            orca_profiles.offer(mode)
        except Exception as exc:  # optional extra on the PC: never fail the install because of it
            print("OrcaSlicer step skipped:", exc)
        return 0
    except (InstallError, build.BuildError) as exc:
        print("STOPPED:", exc)
        if saved and OTHER_MODS_HINT in str(exc):
            print("\nThe USB package replaces your configuration. A copy of it, made just now, is in %s - take your "
                  "calibration values back from there afterwards." % short_path(saved))
        if has_log() and sys.stdout.path:
            print("Full log: %s" % short_path(sys.stdout.path))
        return 1
    except Exception:
        import traceback
        traceback.print_exc()
        print("STOPPED: unexpected error (details above and in the log).")
        if has_log() and sys.stdout.path:
            print("Full log: %s" % short_path(sys.stdout.path))
        return 1
    finally:
        if p is not None:
            p.close()


if __name__ == "__main__":
    sys.exit(main())
