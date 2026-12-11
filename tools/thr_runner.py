#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Runs ON THE PRINTER (as root), started detached by tools/thr_flash.py: a dropped SSH link must not stop a write.

It stops Klipper and the screen program, runs the vendored flashing engine (tools/vendor/valveoil-thr) step by step,
writes its progress to <workdir>/status.json and starts the services again - except when the toolhead is in a state
nobody can tell (then they stay stopped on purpose; the PC tool says so).

    thr_runner.py snapshot --workdir DIR --out NAME
    thr_runner.py write    --workdir DIR --image FILE --image-sha256 SHA [--stock-sha256 SHA]

DIR holds scripts/, firmware/ (the engine) and dist/thr-before (the backup snapshot, bootloader.bin + application.bin).
Python 3.9, standard library only.
"""
import argparse
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time

KLIPPER_PYTHON = "/home/qidi/klippy-env/bin/python"
STOP_ORDER = ("qidi-client.service", "klipper.service")
START_ORDER = ("klipper.service", "qidi-client.service")


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class Runner:
    def __init__(self, args):
        self.args = args
        self.work = args.workdir
        self.engine = json.loads(args.engine_cmd) if args.engine_cmd else [
            KLIPPER_PYTHON, os.path.join(self.work, "scripts", "flash_thr_firmware.py")]
        self.systemctl = json.loads(args.systemctl_cmd) if args.systemctl_cmd else ["systemctl"]
        self.status = {"state": "running", "mode": args.mode, "phase": "starting", "result": None,
                       "code": None, "message": "", "services_stopped": False, "services_restarted": False,
                       "started": time.time()}
        self.stopped = False

    # --- reporting ----------------------------------------------------------------------------------------------
    def save(self, **change):
        self.status.update(change)
        self.status["updated"] = time.time()
        path = os.path.join(self.work, "status.json")
        tmp = path + ".tmp"
        with open(tmp, "w") as handle:
            json.dump(self.status, handle, indent=1)
        os.replace(tmp, path)
        os.chmod(path, 0o644)

    def finish(self, result, message, code=None):
        self.save(state="done", phase="finished", result=result, message=message, code=code)

    # --- the pieces ---------------------------------------------------------------------------------------------
    def engine_run(self, *words):
        """The engine with its output kept in engine.log; returns its exit code."""
        with open(os.path.join(self.work, "engine.log"), "ab") as log:
            log.write(("\n$ engine " + " ".join(words) + "\n").encode())
            log.flush()
            return subprocess.call(self.engine + list(words), cwd=self.work, stdout=log, stderr=log,
                                   stdin=subprocess.DEVNULL)

    def services(self, action, names):
        for index, name in enumerate(names):
            subprocess.call(self.systemctl + [action, name], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if action == "start" and index == 0:
                time.sleep(min(5.0, self.args.settle))

    def stop_services(self):
        self.save(phase="stopping Klipper and the screen program")
        self.stopped = True
        self.services("stop", STOP_ORDER)
        self.save(services_stopped=True)

    def start_services(self):
        self.save(phase="starting Klipper and the screen program")
        self.services("start", START_ORDER)
        self.stopped = False
        self.save(services_stopped=False, services_restarted=True)

    def snapshot(self, name):
        return self.engine_run("snapshot", "--output-dir", os.path.join("dist", name), "--printer-idle-confirmed")

    # --- modes --------------------------------------------------------------------------------------------------
    def do_snapshot(self):
        self.stop_services()
        self.save(phase="reading the toolhead (read only)")
        code = self.snapshot(self.args.out)
        self.start_services()
        if code == 0:
            self.finish("ok", "Toolhead read.", 0)
        elif code == 3:
            self.finish("failed", "This toolhead has a bootloader the tool does not know. Nothing was changed.", 3)
        else:
            self.finish("failed", "Could not read the toolhead (engine exit code %d). Nothing was changed." % code, code)

    def refuse(self, why):
        self.finish("refused", why)

    def preflight_write(self):
        image = os.path.join(self.work, self.args.image)
        if not os.path.isfile(image) or sha256_file(image) != self.args.image_sha256:
            return "The image does not match its checksum. Nothing was touched."
        backup = os.path.join(self.work, "dist", "thr-before")
        for name in ("bootloader.bin", "application.bin"):
            if not os.path.isfile(os.path.join(backup, name)):
                return "The backup of the toolhead is incomplete (%s). Nothing was touched." % name
        if self.args.stock_sha256 and sha256_file(os.path.join(backup, "application.bin")) != self.args.stock_sha256:
            return "The backup is not the original firmware, so there is nothing safe to fall back to. Nothing was touched."
        return None

    def do_write(self):
        problem = self.preflight_write()
        if problem:
            return self.refuse(problem)
        self.stop_services()
        self.save(phase="writing the toolhead - do not switch the printer off")
        code = self.engine_run("transfer", "--image", self.args.image, "--backup-dir", "dist/thr-before",
                               "--reset", "--recover-to-stock", "--printer-idle-confirmed", "--confirm-write")
        self.after_write(code)

    def after_write(self, code):
        time.sleep(self.args.settle)  # the application starts again
        self.save(phase="reading the toolhead back")
        snap = self.snapshot("thr-after")
        if snap != 0:
            if code in (0, 4):
                text = "The write was reported (exit code %d), but the toolhead cannot be read back."
            else:
                text = "The write failed (exit code %d) and the toolhead cannot be read."
            return self.finish("unknown_state", (text % code) + " Klipper stays stopped on purpose.", code)
        if code not in (0, 4):
            self.start_services()
            return self.finish("failed_but_readable", "The write failed (exit code %d), but the toolhead answers with "
                               "a known firmware." % code, code)
        self.save(phase="comparing with the firmware that was meant to be written")
        image = self.args.image if code == 0 else os.path.join("dist", "thr-before", "application.bin")
        verify = self.engine_run("verify", "--image", image, "--backup-dir", "dist/thr-after",
                                 "--original-backup-dir", "dist/thr-before")
        self.start_services()
        if verify != 0:
            return self.finish("verify_failed", "The toolhead was read back, but it is not what was meant to be "
                               "written (verify exit code %d)." % verify, code)
        if code == 4:
            return self.finish("fell_back", "The write failed and the ORIGINAL firmware was put back (verified).", 4)
        self.finish("ok", "The new firmware was written and verified.", 0)

    def run(self):
        wrote = False
        try:
            self.save(phase="starting")
            if self.args.mode == "snapshot":
                self.do_snapshot()
            else:
                wrote = True
                self.do_write()
        except BaseException as exc:  # last resort: never leave the services stopped after a harmless failure
            if self.status["state"] != "done":
                if self.stopped and not (wrote and self.status["phase"].startswith(("writing", "reading", "comparing"))):
                    self.start_services()
                    self.finish("failed", "Unexpected error before anything was written: %s" % exc)
                else:
                    self.finish("unknown_state", "Unexpected error during or after the write: %s. Services were not "
                                "started." % exc)
        finally:
            self.give_to_owner()

    def give_to_owner(self):
        """The engine writes its files as root with mode 600; the PC reads them as the login user."""
        if not self.args.owner:
            return
        for root, dirs, files in os.walk(self.work):
            for name in dirs + files + ["."]:
                path = os.path.join(root, name)
                try:
                    shutil.chown(path, user=self.args.owner)
                    if os.path.isfile(path):
                        os.chmod(path, 0o644)
                except (OSError, LookupError, AttributeError):
                    pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("snapshot", "write"))
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--out", default="thr-now")
    parser.add_argument("--image")
    parser.add_argument("--image-sha256")
    parser.add_argument("--stock-sha256")
    parser.add_argument("--settle", type=float, default=15.0, help="seconds to wait for the toolhead to start again")
    parser.add_argument("--owner", help="give the files to this user at the end")
    parser.add_argument("--engine-cmd", help="JSON list (tests)")
    parser.add_argument("--systemctl-cmd", help="JSON list (tests)")
    args = parser.parse_args(argv)
    if args.mode == "write" and not (args.image and args.image_sha256):
        parser.error("write needs --image and --image-sha256")
    for name in ("SIGHUP", "SIGPIPE"):  # a dropped SSH link must not end a write
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    Runner(args).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
