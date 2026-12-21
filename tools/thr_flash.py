#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Toolhead (THR) firmware: back it up, write the accelerometer fix, or put the original back. Run on the PC.

    python tools/thr_flash.py backup --host PRINTER     read only: saves the toolhead's firmware on the PC
    python tools/thr_flash.py flash  --host PRINTER     write the fixed firmware (asks for a typed "yes")
    python tools/thr_flash.py revert --host PRINTER     write the original firmware back (asks for a typed "yes")
    python tools/thr_flash.py status --host PRINTER     what a running or finished write on the printer says

The write itself is done by Valve Oil's flashing engine (tools/vendor/valveoil-thr, unmodified, GPL-3.0). This file
and tools/thr_runner.py are ours: checks before, a copy of the toolhead on the PC, the write running on the printer
detached from the SSH link, the read-back after, and what to do when something is not as expected.
Read docs/TOOLHEAD_ACCELEROMETER.md first. Nothing here is automatic and the installer never calls it.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
VENDOR = HERE / "vendor" / "valveoil-thr"
REPO = HERE.parent
ROOT = "/tmp/q2_thr_tools"          # on the printer's disk (not RAM); removed again at the end
ENGINE_FILES = ("scripts/flash_thr_firmware.py", "scripts/thr_bootloaders.py", "firmware/max4-thr-lis2dw-fifo-v1.json")
THR_FILES = ("bootloader.bin", "application.bin", "report.json")
START_KLIPPER = "sudo systemctl start klipper.service; sleep 5; sudo systemctl start qidi-client.service"
MAX_WAIT = 45 * 60                  # seconds a write may take at most before we stop waiting (it goes on anyway)
MAX_LOST = 10 * 60                  # seconds without an answer from the printer before we stop waiting


class ThrError(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


ENGINE_MANIFEST = "firmware/max4-thr-lis2dw-fifo-v1.json"   # the one name the unmodified engine reads on the printer
FIRMWARES = {                                                 # --firmware NAME: which firmware flash writes
    "fifo": VENDOR / ENGINE_MANIFEST,                         # the accelerometer fix (the default, used so far)
    "q2t": HERE / "thr_firmware" / "q2-thr-0204-v1.json",     # EXPERIMENTAL, written to one toolhead so far
}


def load_manifest(name="fifo"):
    if name not in FIRMWARES:
        raise ThrError("unknown firmware %r (known: %s)" % (name, ", ".join(sorted(FIRMWARES))))
    return json.loads(FIRMWARES[name].read_text(encoding="utf-8"))


# ------------------------------------------------------------------ the images
def _apply(image, manifest, forward):
    thr = manifest["thr"]
    old, new = ("before", "after") if forward else ("after", "before")
    data = bytearray(image)
    for patch in thr["patches"]:
        offset, want, put = int(patch["offset"], 16), bytes.fromhex(patch[old]), bytes.fromhex(patch[new])
        if bytes(data[offset:offset + len(want)]) != want:
            raise ThrError("the firmware does not look as expected at offset 0x%x - not touching it" % offset)
        data[offset:offset + len(put)] = put
    return bytes(data)


def make_patched(stock, manifest):
    """The fixed firmware from the original one (the two byte changes in the manifest); must be exactly the known result."""
    thr = manifest["thr"]
    if len(stock) != thr["size"] or sha(stock) != thr["stock_sha256"]:
        raise ThrError("this is not the original toolhead firmware this tool knows")
    out = _apply(stock, manifest, True)
    if sha(out) != thr["patched_sha256"]:
        raise ThrError("the patched firmware does not match the known checksum")
    return out


def make_original(patched, manifest):
    thr = manifest["thr"]
    if len(patched) != thr["size"] or sha(patched) != thr["patched_sha256"]:
        raise ThrError("this is not the fixed toolhead firmware this tool knows")
    out = _apply(patched, manifest, False)
    if sha(out) != thr["stock_sha256"]:
        raise ThrError("the original firmware does not match the known checksum")
    return out


def decide(action, current, manifest):
    """(image to write, original firmware to keep as the way back) for the firmware the head holds now."""
    thr = manifest["thr"]
    now = sha(current) if len(current) == thr["size"] else None

    def unknown():
        hint = thr.get("known_other", {}).get(now)      # a firmware of the other manifest: say what to do about it
        return ThrError("the toolhead holds a firmware this tool does not know (%s) - not touching it%s"
                        % (sha(current)[:8], (". It is " + hint) if hint else ""))
    if action == "flash":
        if now == thr["patched_sha256"]:
            raise ThrError("the toolhead already has the fixed firmware - nothing to do")
        if now != thr["stock_sha256"]:
            raise unknown()
        return make_patched(current, manifest), current
    if action == "revert":
        if now == thr["stock_sha256"]:
            raise ThrError("the toolhead already has the original firmware - nothing to do")
        if now != thr["patched_sha256"]:
            raise unknown()
        original = make_original(current, manifest)
        return original, original
    raise ThrError("unknown action " + action)


def said_yes(answer):
    return answer.strip().lower() == "yes"


def bootloader_has_recovery(boot):
    """True only for a bootloader the engine can fall back with (it will not write without that)."""
    sys.path.insert(0, str(VENDOR / "scripts"))
    import thr_bootloaders
    try:
        return thr_bootloaders.identify_bootloader(boot).recoverable
    except ValueError:
        return False


# ------------------------------------------------------------------ the printer side
def wait_for(remote, say, poll, sleep, what):
    """Poll status.json until the runner is done; a lost link is waited out (the runner does not need it)."""
    started = lost_since = None
    last_phase = None
    started = time.monotonic()
    while True:
        try:
            raw = remote.get("status.json")
            status = json.loads(raw) if raw else {}
            lost_since = None
        except Exception:  # SSH hiccup: the write goes on without us
            status = {}
            lost_since = lost_since or time.monotonic()
            if time.monotonic() - lost_since > MAX_LOST:
                raise ThrError("lost the connection to the printer. The %s goes on without it. When the printer is "
                               "reachable again run: python tools/thr_flash.py status --host PRINTER" % what)
        if status.get("state") == "done":
            return status
        phase = status.get("phase")
        if phase and phase != last_phase:
            say("  ... " + phase)
            last_phase = phase
        if time.monotonic() - started > MAX_WAIT:
            raise ThrError("still no end after %d minutes. The %s may still be running: python tools/thr_flash.py "
                           "status --host PRINTER" % (MAX_WAIT // 60, what))
        sleep(poll)


def stage(remote, firmware="fifo"):
    """Send the engine (unmodified) and the manifest of the chosen firmware under the name the engine reads."""
    files = {name: (VENDOR / name).read_bytes() for name in ENGINE_FILES}
    files[ENGINE_MANIFEST] = FIRMWARES[firmware].read_bytes()
    for name, data in files.items():
        remote.put(name, data)
    remote.put("thr_runner.py", (HERE / "thr_runner.py").read_bytes())
    for name, data in files.items():  # what the printer holds must be what we sent
        if remote.get(name) != data:
            raise ThrError("the engine file %s arrived damaged on the printer - nothing was run" % name)


def start(remote, mode, *args):
    remote.put("status.json", b'{"state": "launching", "phase": "starting"}')  # so an old result is never read as new
    remote.launch(mode, *args)


def save_logs(remote, backups):
    folder = Path(backups) / "thr-logs" / time.strftime("%Y%m%d-%H%M%S")
    for name in ("status.json", "engine.log"):
        data = remote.get(name)
        if data is not None:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)
    return folder


def read_snapshot(remote, name):
    out = {}
    for file in THR_FILES:
        out[file] = remote.get("dist/%s/%s" % (name, file))
    if out["bootloader.bin"] is None or out["application.bin"] is None:
        raise ThrError("the toolhead copy is incomplete on the printer")
    return out


def save_backup(snapshot, backups):
    """Keep the toolhead copy on the PC the same way the installer's check does; never overwrite a different one."""
    report = json.loads(snapshot["report.json"]) if snapshot.get("report.json") else {}
    boot, app = snapshot["bootloader.bin"], snapshot["application.bin"]
    for key, data in (("bootloader_sha256", boot), ("application_sha256", app)):
        if report.get(key) and report[key] != sha(data):
            raise ThrError("the toolhead copy changed on its way to the PC (checksum differs) - nothing was written")
    target = Path(backups) / ("toolhead-%s-%s" % (sha(boot)[:8], sha(app)[:8]))
    target.mkdir(parents=True, exist_ok=True)
    for name in THR_FILES:
        if snapshot.get(name) is None:
            continue
        path = target / name
        if path.is_file() and path.read_bytes() != snapshot[name] and name != "report.json":
            raise ThrError("%s already holds a different copy - not overwriting" % path)
        path.write_bytes(snapshot[name])
    return target


def explain(action, boot, current, target, backup_dir, manifest=None):
    experimental = bool((manifest or {}).get("experimental"))
    what = ("WRITE the fixed (accelerometer) firmware" if action == "flash" else "put the ORIGINAL firmware back")
    if experimental and action == "flash":
        what = "WRITE the EXPERIMENTAL firmware"
    return "\n".join([
        "",
        "About to %s on the toolhead:" % what,
        *(["  This firmware has been written to one toolhead so far (homing and the weight sensor with it are untried).",
           "  Do it only if you were told to, with the printer in front of you."] if experimental else []),
        "  now in the toolhead : %s (bootloader %s)" % (sha(current)[:8], sha(boot)[:8]),
        "  will be written     : %s" % sha(target)[:8],
        "  copy of the toolhead is on the PC: %s" % backup_dir,
        "",
        "What happens: Klipper and the screen go dark for a few minutes, the toolhead is rewritten, read back and",
        "compared, then Klipper starts again. Someone must be at the printer. Do NOT switch it off.",
        "If the write fails the engine puts the original firmware back. A power cut during the write can leave the",
        "toolhead without working firmware; recovery is then not guaranteed.",
        "",
    ])


def check_left_over(remote):
    """What an earlier run left on the printer. A working one, or one whose toolhead could not be read back, is not
    touched; the folder of one that ended otherwise is cleared, so it does not trip the new run."""
    raw = remote.get("status.json")
    if not raw:
        return
    try:
        status = json.loads(raw)
    except ValueError:
        status = {"state": "running"}
    how_to = ("Look with: python tools/thr_flash.py status --host PRINTER. Only when it is sorted out (for a running "
              "one: the printer has been off and on since): sudo rm -rf %s on the printer, then try again" % ROOT)
    if status.get("state") == "running":
        raise ThrError("a read or write is still running on the printer, or was cut off. " + how_to)
    if status.get("result") == "unknown_state":
        raise ThrError("the last write on this printer could not be read back from the toolhead. " + how_to)
    remote.remove()


def run_action(remote, action, *, manifest=None, backups, ask=input, say=print, idle_check=None, poll=3.0,
               sleep=time.sleep, owner="mks", bootloader_ok=bootloader_has_recovery, firmware="fifo"):
    """backup | flash | revert. Returns "ok", "cancelled", "fell_back", "verify_failed", "failed_but_readable",
    "unknown_state", "refused" or "failed". Raises ThrError for refusals before anything was touched."""
    manifest = manifest or load_manifest(firmware)
    if idle_check:
        idle_check()
    busy = None  # "read" or "write" from its start until its end was seen: the folder is that running job's
    check_left_over(remote)
    try:
        say("Copying the engine to the printer ...")
        # The engine reads only a head whose firmware is in the manifest it was given. A backup must work whichever known
        # firmware the head holds, so it tries the other manifests when the first one does not know the head.
        for name in ([firmware] + [n for n in sorted(FIRMWARES) if n != firmware]) if action == "backup" else [firmware]:
            stage(remote, name)
            say("Reading the toolhead (read only; Klipper and the screen stop for a minute) ...")
            busy = "read"
            out = "thr-now" if name == firmware else "thr-now-" + name  # the engine refuses a folder that exists
            start(remote, "snapshot", "--out", out, "--owner", owner)
            status = wait_for(remote, say, poll, sleep, "reading")
            busy = None
            if status.get("result") == "ok":
                break
        if status.get("result") != "ok":
            raise ThrError(status.get("message") or "could not read the toolhead")
        snapshot = read_snapshot(remote, out)
        backup_dir = save_backup(snapshot, backups)
        say("Toolhead copy saved on the PC: %s" % backup_dir)
        if action == "backup":
            return "ok"
        boot, current = snapshot["bootloader.bin"], snapshot["application.bin"]
        target, original = decide(action, current, manifest)
        if not bootloader_ok(boot):
            raise ThrError("this toolhead's bootloader has no tested way back if the write fails - this tool will not write")
        if not said_yes(ask(explain(action, boot, current, target, backup_dir, manifest) + "Type yes to go on: ")):
            say("Cancelled. Nothing was written.")
            return "cancelled"
        if idle_check:
            idle_check()  # the printer could have started something while the question was open
        remote.put("target.bin", target)
        remote.put("dist/thr-before/bootloader.bin", boot)
        remote.put("dist/thr-before/application.bin", original)
        say("Writing. Do not switch the printer off ...")
        busy = "write"
        start(remote, "write", "--image", "target.bin", "--image-sha256", sha(target),
              "--stock-sha256", manifest["thr"]["stock_sha256"], "--owner", owner)
        status = wait_for(remote, say, poll, sleep, "write")
        busy = None
        result = status.get("result")
        say(status.get("message") or "")
        if result in ("ok", "fell_back"):
            after = read_snapshot(remote, "thr-after")
            expect = target if result == "ok" else original
            if sha(after["application.bin"]) != sha(expect) or after["bootloader.bin"] != boot:
                say("But the toolhead read back on the PC does NOT match what it should hold. Do not trust it; see "
                    "the logs and ask for help.")
                return "verify_failed"
        if result == "unknown_state":
            say("")
            say("The toolhead could not be read after the write. Klipper and the screen were NOT started on purpose.")
            say("Leave the printer on. Look at the log on the PC (%s). Do not repeat the write." % save_logs(remote, backups))
            say("If you want Klipper back anyway, on the printer: ssh mks@PRINTER '%s'" % START_KLIPPER)
            return "unknown_state"
        if result == "ok":
            say("Done. Next: TWEAKED_THR_CHECK in the Fluidd console (should say about 1600 samples a second for the "
                "fixed firmware), then SHAPER_CALIBRATE and SAVE_CONFIG." if action == "flash" else
                "Done. The original firmware is back. Run TWEAKED_THR_CHECK to see it.")
        return result or "failed"
    finally:
        folder = None
        try:
            folder = save_logs(remote, backups)
        except Exception:
            pass
        last = None
        try:
            raw = remote.get("status.json")
            last = json.loads(raw).get("result") if raw else None
        except Exception:
            pass
        if busy:
            say("The %s has not been seen to end. Leave the printer on and do not start it again. Its files stay "
                "on the printer; see how it goes with: python tools/thr_flash.py status --host PRINTER" % busy)
        elif last != "unknown_state":
            try:
                remote.remove()
            except Exception:
                say("Could not remove %s on the printer: sudo rm -rf %s" % (ROOT, ROOT))
        if folder is not None:
            say("Log saved: %s" % folder)


# ------------------------------------------------------------------ SSH
class SSHRemote:
    """The printer's ROOT folder over the installer's SSH connection."""

    def __init__(self, p, owner="mks"):
        self.p, self.owner = p, owner

    def put(self, name, data):
        import posixpath
        path = posixpath.join(ROOT, name)
        parent = posixpath.dirname(path)
        self.p._run("mkdir -p %s" % parent)
        with self.p.sftp.open(path, "wb") as handle:
            handle.write(data)

    def get(self, name):
        import posixpath
        out = self.p._run("test -f %s && base64 -w0 %s || echo -n MISSING" % ((posixpath.join(ROOT, name),) * 2), sudo=True)
        if out == b"MISSING":
            return None
        import base64
        return base64.b64decode(out)

    def launch(self, mode, *args):
        import shlex
        parts = ["python3", "%s/thr_runner.py" % ROOT, mode, "--workdir", ROOT] + list(args)
        cmd = "setsid -f nohup %s >/dev/null 2>&1 </dev/null" % " ".join(shlex.quote(a) for a in parts)
        self.p._run(cmd, sudo=True)

    def remove(self):
        self.p._run("rm -rf %s" % ROOT, sudo=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("backup", "flash", "revert", "status"))
    parser.add_argument("--host", required=True, help="the printer's address")
    parser.add_argument("--user", default="mks")
    parser.add_argument("--firmware", choices=sorted(FIRMWARES), default="fifo",
                        help="which firmware flash/revert work with: fifo = the accelerometer fix (default); "
                             "q2t = EXPERIMENTAL, written to one toolhead so far (see docs/TOOLHEAD_ACCELEROMETER.md)")
    args = parser.parse_args(argv)
    import install
    p = install.SSHPrinter.open(args.host, args.user)
    try:
        remote = SSHRemote(p, args.user)
        if args.action == "status":
            raw = remote.get("status.json")
            print(raw.decode() if raw else "No write or read is running or waiting on this printer.")
            return 0
        try:
            result = run_action(remote, args.action, backups=install.BACKUPS, idle_check=lambda: install.check_idle(p),
                                owner=args.user, firmware=args.firmware)
        except (ThrError, install.InstallError) as exc:
            print("\nNOT DONE: %s" % exc)
            return 2
        return 0 if result in ("ok", "cancelled") else 1
    finally:
        p.close()


if __name__ == "__main__":
    sys.exit(main())
