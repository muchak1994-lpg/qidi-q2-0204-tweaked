#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""Optional step: run the printer on the tweaked kernel "v6" (swap in compressed RAM, memory cgroup).

The image is NOT part of this repository: you supply the file (boot_v6.img), the tool checks its SHA-256 and only then
writes it. The kernel goes to the printer's 'recovery' partition; the factory 'boot' partition is never touched. A flag in
the 'misc' partition makes the printer's U-Boot start 'recovery' at every start; removing the flag returns to the factory
kernel. Sources of the kernel (GPL): see modules/kernel-v6/module.json and kernel/README.md.

  python tools/kernel.py status      --host IP          read only
  python tools/kernel.py backup      --host IP          copy recovery + misc (on 03.04 also boot) to this PC (read only on the printer)
  python tools/kernel.py flash       --host IP --image boot_v6.img [--yes]   write the image to 'recovery' (flag NOT set)
  python tools/kernel.py set-flag    --host IP [--yes]  the next start uses 'recovery' (= v6)
  python tools/kernel.py clear-flag  --host IP [--yes]  the next start uses the factory kernel (32 zero bytes)
  python tools/kernel.py rollback    --host IP [--yes]  clear-flag, restart, check the factory kernel is back
  python tools/kernel.py restore-recovery --host IP [--from FILE] [--yes]  put an earlier backup of 'recovery' back (flag must be clear)
  python tools/kernel.py rescue-help                    what to do when the printer does not start (no printer needed)

Without --yes nothing is written: the command that would run is shown. Partitions are only ever addressed by their label
(/dev/disk/by-partlabel/...), never by number: on the v6 kernel the eMMC is mmcblk1, on the factory kernel mmcblk0.
Nothing is left on the printer: the image goes through the SSH connection straight into the partition.
Proven on a live 02.04 printer by the PC script misc_flag.py (flag, restarts, power cut); the 03.04 U-Boot is NOT confirmed.
"""
import argparse
import hashlib
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------- what is written where (units matter!)
PARTS = "/dev/disk/by-partlabel"
RECOVERY = PARTS + "/recovery"          # the ONLY partition the image is written to
MISC = PARTS + "/misc"                  # the ONLY other partition written to: 32 bytes (the flag)
BOOT = PARTS + "/boot"                  # read only (checked to be the factory image)
WRITABLE = (RECOVERY, MISC)
READABLE = (RECOVERY, MISC, BOOT)

SECTOR = 512
FLAG_OFFSET = 16384                     # BYTES from the start of the misc partition = sector 32 of the partition
FLAG_SECTOR_IN_MISC = FLAG_OFFSET // SECTOR            # 32
MISC_DISK_SECTOR = 0x4000               # where misc starts on the DISK (sectors of 512 B): Maskrom address 0x00004000
FLAG_DISK_SECTOR = MISC_DISK_SECTOR + FLAG_SECTOR_IN_MISC  # 0x4020
FLAG_LENGTH = 32
FLAG = b"boot-recovery".ljust(FLAG_LENGTH, b"\0")
EMPTY = bytes(FLAG_LENGTH)
MISC_SIZE = 1048576                     # 1 MiB = 0x800 sectors

IMAGE_BYTES = 7434240
IMAGE_SHA256 = "3e93730394cf94a2d7abef59a302912ee352d3ec0e9512ae95d6ada53a9df8ae"
# Factory 'boot' partition (read on a 02.04 printer, 01.12.2026). For other firmware the sum is not known: reported, not checked.
BOOT_STOCK = {"02.04": "d1102d3eb5d55501efd153c561c9a9fa872ef5e1566dadd88487ea374410cf4c"}
FIRMWARES = {"01.01.02.04": "02.04", "01.01.03.04": "03.04"}
V6_UNAME_V = "#1 SMP PREEMPT Tue Nov 24 15:31:11 UTC 2026"   # `uname -v` of v6, read on the printer 01.12.2026 (the factory kernel: Feb 27 2025)
UNCONFIRMED_0304 = ("On firmware 03.04 the U-Boot flag reader is NOT confirmed (proven only on 02.04). Maybe the flag is\n"
                    "ignored (the printer simply starts the factory kernel), maybe not. The way back (Maskrom, see\n"
                    "'rescue-help') needs the printer opened and a USB cable. Nothing guarantees it works on 03.04.")
WAY_BACK = ("rollback (removes the flag) | restore-recovery (puts an earlier backup of 'recovery' back) | "
            "rescue-help (printer does not start)")
ACCEPT_PHRASE = "I UNDERSTAND 03.04 IS UNCONFIRMED"
POWER_WARNING = ("WARNING: with the flag set, simply cutting the power does NOT return to the factory kernel: the printer\n"
                 "starts v6 every time. The way back is 'rollback' (over SSH) - or, when the printer does not start,\n"
                 "'rescue-help'.")


class KernelError(Exception):
    pass


def say(*args):
    print(*args, flush=True)


# ---------------------------------------------------------------- the image
def check_image(path):
    """The image bytes, only when the file is exactly the known v6 image."""
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise KernelError("cannot read the image file %s: %s" % (path, exc))
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != IMAGE_BYTES or digest != IMAGE_SHA256:
        raise KernelError("this file is not the known v6 image (%d bytes, sha256 %s; expected %d bytes, sha256 %s) - "
                          "nothing was written" % (len(data), digest, IMAGE_BYTES, IMAGE_SHA256))
    return data


# ---------------------------------------------------------------- talking to the printer (always by partition label)
def _only(device, allowed):
    if device not in allowed:
        raise KernelError("refusing to touch %s (only %s)" % (device, ", ".join(allowed)))
    return device


def read_part(p, device, length=None):
    """Bytes of the partition (all of it, or the first `length`), read from the disk itself (iflag=direct)."""
    _only(device, READABLE)
    size = part_size(p, device)
    want = size if length is None else min(length, size)
    blocks = -(-want // 1048576)
    data = p._run("dd if=%s bs=1M count=%d iflag=direct status=none" % (device, blocks), sudo=True)
    data = bytes(data)[:want]
    if len(data) != want:
        raise KernelError("read %d of %d bytes from %s" % (len(data), want, device))
    return data


def part_size(p, device):
    _only(device, READABLE)
    out = p._run("blockdev --getsize64 %s" % device, sudo=True).decode().strip()
    try:
        return int(out)
    except ValueError:
        raise KernelError("cannot read the size of %s (%r)" % (device, out[:60]))


def image_write_command():
    return "dd of=%s bs=1M iflag=fullblock conv=fsync status=none" % _only(RECOVERY, WRITABLE)


def flag_write_command(data, device=MISC):
    """Shell command (run as root) that writes exactly the 32 flag bytes at byte 16384 of misc and nothing else."""
    if data not in (FLAG, EMPTY):
        raise ValueError("only the flag or zeros may be written")
    _only(device, WRITABLE)
    octal = "".join("\\%03o" % b for b in data)
    return ("printf '%s' | dd of=%s bs=%d seek=%d count=1 iflag=fullblock conv=notrunc,fsync status=none"
            % (octal, device, FLAG_LENGTH, FLAG_OFFSET // FLAG_LENGTH))


def stream_to_printer(p, command, data):
    """Run `command` as root with `data` on its standard input: the image goes through the SSH connection into dd,
    no file is created on the printer."""
    stdin, out, err = p._sudo_start(command)
    for i in range(0, len(data), 1 << 20):
        stdin.write(data[i:i + (1 << 20)])
    stdin.flush()
    stdin.channel.shutdown_write()
    out.read()
    message = err.read().decode("utf-8", "replace").strip()
    code = out.channel.recv_exit_status()
    if code != 0:
        raise KernelError("writing failed (%d): %s" % (code, message[:300]))


def check_idle(p):
    """Printing, paused, heating (incl. drying): refuse. The same check the installer uses everywhere."""
    import install
    install.check_idle(p)


def firmware_family(p):
    """'02.04' or '03.04'; anything else (or unknown) is refused: the kernel was only built and tried for these two."""
    import install
    version = install.printer_firmware(p)
    family = FIRMWARES.get(version)
    if family is None:
        raise KernelError("the printer's firmware is %s - this step is only for 02.04 and 03.04" % (version or "unknown"))
    return family


def read_state(p, backup_dir=None):
    misc = read_part(p, MISC)
    boot = read_part(p, BOOT)
    head = read_part(p, RECOVERY, IMAGE_BYTES)
    field = misc[FLAG_OFFSET:FLAG_OFFSET + FLAG_LENGTH]
    firmware = firmware_family(p)
    baseline = boot_baseline(backup_dir) if firmware == "03.04" else None
    return {
        "kernel": p._run("uname -v").decode().strip(),
        "firmware": firmware,
        "baseline": baseline[0] if baseline else None,
        "baseline_file": baseline[1].name if baseline else None,
        "misc": misc,
        "size": len(misc),
        "field": field,
        "rest": misc[:FLAG_OFFSET] + misc[FLAG_OFFSET + FLAG_LENGTH:],
        "boot": hashlib.sha256(boot).hexdigest(),
        "recovery_size": part_size(p, RECOVERY),
        "recovery": hashlib.sha256(head).hexdigest() if len(head) == IMAGE_BYTES else None,
    }


def is_v6(uname_v):
    return (uname_v or "").strip() == V6_UNAME_V


def show(state):
    stock = BOOT_STOCK.get(state["firmware"])
    say("firmware:       ", state["firmware"])
    say("kernel running: ", state["kernel"], "(v6)" if is_v6(state["kernel"]) else "(factory)")
    say("flag in misc:   ", "SET" if state["field"] == FLAG else "not set" if state["field"] == EMPTY else "OTHER BYTES")
    say("misc elsewhere: ", len(state["rest"].replace(b"\0", b"")), "non-zero bytes")
    say("boot:           ", ("factory" if state["boot"] == stock else "NOT factory") if stock
        else "sum %s (factory sum for %s not known)" % (state["boot"], state["firmware"]))
    if not stock and state["firmware"] == "03.04":
        base = state.get("baseline")
        say("boot baseline:  ", "none yet (the first backup/flash records it)" if not base
            else "same as in %s" % state["baseline_file"] if base == state["boot"]
            else "CHANGED since %s (baseline sum %s)" % (state["baseline_file"], base))
    say("recovery:       ", "holds the v6 image" if state["recovery"] == IMAGE_SHA256 else "does NOT hold the v6 image",
        "(%d bytes)" % state["recovery_size"])
    say("way back:       ", WAY_BACK)


def flash_refusals(state):
    why = []
    if state["size"] != MISC_SIZE:
        why.append("misc has an unexpected size: %d" % state["size"])
    if state["field"] not in (FLAG, EMPTY):
        why.append("the flag place in misc holds something else than the flag or zeros")
    if state["field"] == FLAG:
        why.append("the flag is already set: remove it first (clear-flag). Writing 'recovery' while the printer starts from it "
                   "could leave a half-written kernel to start from")
    if state["recovery_size"] < IMAGE_BYTES:
        why.append("the recovery partition is smaller than the image")
    return why


def flag_refusals(state):
    why = []
    if state["size"] != MISC_SIZE:
        why.append("misc has an unexpected size: %d" % state["size"])
    if state["field"] not in (FLAG, EMPTY):
        why.append("the flag place in misc holds something else than the flag or zeros")
    if state["recovery"] != IMAGE_SHA256:
        why.append("'recovery' does not hold the known v6 image%s" % (
            " (and the flag is already set - for another image: clear-flag first)" if state["field"] == FLAG else ""))
    if state["rest"].replace(b"\0", b""):
        why.append("misc is not empty outside the flag")
    stock = BOOT_STOCK.get(state["firmware"])
    if stock and state["boot"] != stock:
        why.append("'boot' is not the factory image: clearing the flag would not lead back to it")
    base = state.get("baseline")
    if not stock and state["firmware"] == "03.04" and base and state["boot"] != base:
        why.append("'boot' changed since the baseline backup (%s: sum %s, now %s): clearing the flag might not lead back to "
                   "the same factory kernel. Find out why (firmware update?); to accept the new 'boot' as the baseline, "
                   "move the old SHA256SUMS-*.txt / boot-backup-*.img files out of the backup folder"
                   % (state.get("baseline_file"), base, state["boot"]))
    return why


# ---------------------------------------------------------------- backup on the PC
def backup_folder(backup_dir=None):
    return Path(backup_dir) if backup_dir else REPO / "work" / "kernel-backup"


def default_parts(firmware):
    """recovery + misc; on 03.04 also 'boot' (read only): its factory sum is not known, so the first backup is the baseline."""
    return (RECOVERY, MISC) + ((BOOT,) if firmware == "03.04" else ())


def read_sums(path):
    """{file name: (sha256, byte count or None)} from a SHA256SUMS-<stamp>.txt written by backup()."""
    found = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return found
    for line in text.splitlines():
        m = re.match(r"^([0-9a-f]{64})\s+(\S+)(?:\s+\((\d+) bytes\))?\s*$", line)
        if m:
            found[m.group(2)] = (m.group(1), int(m.group(3)) if m.group(3) else None)
    return found


def boot_baseline(backup_dir=None):
    """(sha256, SHA256SUMS path) of 'boot' from the OLDEST backup that holds a boot copy, or None (no baseline yet)."""
    folder = backup_folder(backup_dir)
    try:
        sums = sorted(folder.glob("SHA256SUMS-*.txt"))
    except OSError:
        return None
    for path in sums:
        for name, (digest, _size) in read_sums(path).items():
            if name.startswith("boot-backup-"):
                return digest, path
    return None


def backup(p, backup_dir=None, parts=None, stamp=None, firmware=None):
    """Copy the partitions to the PC with SHA-256 sums (read only on the printer). Returns {label: (path, sha256)}.
    parts=None: recovery + misc, and on firmware 03.04 also boot (the 03.04 baseline for set-flag)."""
    if parts is None:
        if firmware is None:
            try:
                firmware = firmware_family(p)
            except KernelError:
                firmware = None
        parts = default_parts(firmware)
    folder = backup_folder(backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    found, lines = {}, {}
    for device in parts:
        label = device.rsplit("/", 1)[1]
        data = read_part(p, device)
        digest = hashlib.sha256(data).hexdigest()
        path = folder / ("%s-backup-%s.img" % (label, stamp))
        path.write_bytes(data)
        if path.stat().st_size != len(data):
            raise KernelError("the backup file %s was not written completely" % path)
        found[label] = (path, digest)
        lines[path.name] = "%s  %s  (%d bytes)" % (digest, path.name, len(data))
        say("saved %s, %d bytes, sha256 %s" % (path, len(data), digest))
    sums = folder / ("SHA256SUMS-%s.txt" % stamp)
    keep = []   # a second backup in the same second adds to the sums file instead of replacing it
    if sums.exists():
        for line in sums.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^[0-9a-f]{64}\s+(\S+)", line)
            if m and m.group(1) not in lines:
                keep.append(line)
    sums.write_text("\n".join(keep + list(lines.values())) + "\n", encoding="utf-8")
    return found


# ---------------------------------------------------------------- the writes
def confirm_0304(state, read=input, acked=False):
    """03.04: the flag reader is not confirmed, so an extra explicit confirmation is needed (typed phrase or --accept-0304)."""
    if state["firmware"] != "03.04":
        return
    say(UNCONFIRMED_0304)
    if acked:
        say("(accepted with --accept-0304)")
        return
    try:
        answer = read("To go on type exactly  %s  : " % ACCEPT_PHRASE).strip()
    except EOFError:
        answer = ""
    if answer != ACCEPT_PHRASE:
        raise KernelError("firmware 03.04: not confirmed - nothing was written")


def flash(p, image, read=input, acked_0304=False, backup_dir=None, yes=True):
    """Write the (already checked) image to 'recovery', read it back and compare it all. The flag is NOT set here."""
    if len(image) != IMAGE_BYTES or hashlib.sha256(image).hexdigest() != IMAGE_SHA256:
        raise KernelError("not the known v6 image - nothing was written")
    check_idle(p)
    state = read_state(p, backup_dir)
    show(state)
    if state["recovery"] == IMAGE_SHA256:
        say("'recovery' already holds this image - not written again.")
        return state
    why = flash_refusals(state)
    if why:
        raise KernelError("NOT written:\n  - " + "\n  - ".join(why))
    confirm_0304(state, read, acked_0304)
    if not yes:
        say("Nothing written (add --yes). The image would go through SSH into:\n  " + image_write_command())
        return state
    saved = backup(p, backup_dir, firmware=state["firmware"])   # on 03.04 with 'boot': creates the baseline if there is none
    check_idle(p)  # the backup took a while
    say("writing %d bytes to %s ..." % (len(image), RECOVERY))
    try:
        stream_to_printer(p, image_write_command(), image)
    except Exception as exc:
        raise KernelError("the write did not finish (%s). The flag is not set, so the printer still starts the factory "
                          "kernel. The old recovery is in %s" % (exc, saved["recovery"][0]))
    after = read_part(p, RECOVERY, IMAGE_BYTES)
    if after != image:
        raise KernelError("READ BACK DOES NOT MATCH the image - do NOT set the flag. The flag is not set, so the printer "
                          "still starts the factory kernel. Run flash again; the old recovery is in %s" % saved["recovery"][0])
    say("written and read back (%d bytes, whole image compared): OK" % len(image))
    return read_state(p, backup_dir)


def set_flag(p, read=input, acked_0304=False, backup_dir=None, yes=True):
    check_idle(p)
    state = read_state(p, backup_dir)
    show(state)
    if state["field"] == FLAG and state["recovery"] == IMAGE_SHA256:
        say("The flag is already set and 'recovery' holds the v6 image: nothing to do.")
        return state
    why = flag_refusals(state)
    if why:
        raise KernelError("NOT written:\n  - " + "\n  - ".join(why))
    confirm_0304(state, read, acked_0304)
    if not yes:
        say("Nothing written (add --yes). Command that would run (byte %d of misc = sector %d of the partition = disk "
            "sector 0x%X):\n  %s" % (FLAG_OFFSET, FLAG_SECTOR_IN_MISC, FLAG_DISK_SECTOR, flag_write_command(FLAG)))
        return state
    try:
        backup(p, backup_dir, parts=(MISC,) + ((BOOT,) if state["firmware"] == "03.04" else ()))
    except Exception as exc:
        raise KernelError("the backup of misc failed (%s) - nothing was written" % exc)
    check_idle(p)
    return _write_flag(p, FLAG, state["misc"])


def find_recovery_backup(backup_file=None, backup_dir=None):
    """The backup file to restore: the given one, or the newest recovery-backup-<stamp>.img of the backup folder.
    It is checked against SHA256SUMS-<stamp>.txt next to it; returns (path, bytes)."""
    if backup_file:
        path = Path(backup_file)
    else:
        folder = backup_folder(backup_dir)
        found = sorted(folder.glob("recovery-backup-*.img")) if folder.is_dir() else []
        if not found:
            raise KernelError("no recovery-backup-*.img in %s (use --from FILE) - nothing was written" % folder)
        path = found[-1]
    m = re.fullmatch(r"recovery-backup-(.+)\.img", path.name)
    if not m:
        raise KernelError("%s is not a recovery-backup-<stamp>.img file made by 'backup' - nothing was written" % path)
    sums_file = path.parent / ("SHA256SUMS-%s.txt" % m.group(1))
    known = read_sums(sums_file).get(path.name)
    if known is None:
        raise KernelError("no sum for %s in %s - it cannot be verified, nothing was written" % (path.name, sums_file))
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KernelError("cannot read the backup file %s: %s" % (path, exc))
    digest = hashlib.sha256(data).hexdigest()
    if digest != known[0] or (known[1] is not None and known[1] != len(data)):
        raise KernelError("%s does not match %s (sha256 %s, %d bytes; listed %s, %s) - nothing was written"
                          % (path.name, sums_file.name, digest, len(data), known[0], known[1]))
    say("backup file %s verified against %s (%d bytes, sha256 %s)" % (path, sums_file.name, len(data), digest))
    return path, data


def restore_recovery(p, backup_file=None, read=input, acked_0304=False, backup_dir=None, yes=True):
    """Write an earlier backup of 'recovery' (from backup()) back, read the whole partition back and compare it.
    Refused while the flag is set (clear-flag first) and while the printer is busy. The flag is NOT touched here."""
    path, data = find_recovery_backup(backup_file, backup_dir)
    check_idle(p)
    state = read_state(p, backup_dir)
    show(state)
    why = []
    if state["size"] != MISC_SIZE:
        why.append("misc has an unexpected size: %d" % state["size"])
    if state["field"] not in (FLAG, EMPTY):
        why.append("the flag place in misc holds something else than the flag or zeros")
    if state["field"] == FLAG:
        why.append("the flag is set: remove it first (clear-flag). Writing 'recovery' while the printer starts from it "
                   "could leave a half-written kernel to start from")
    if state["recovery_size"] != len(data):
        why.append("the backup is %d bytes, the 'recovery' partition is %d: it is not a copy of this partition, not written"
                   % (len(data), state["recovery_size"]))
    if why:
        raise KernelError("NOT written:\n  - " + "\n  - ".join(why))
    confirm_0304(state, read, acked_0304)
    if not yes:
        say("Nothing written (add --yes). The whole backup (%d bytes) would go through SSH into:\n  %s"
            % (len(data), image_write_command()))
        return state
    check_idle(p)
    say("writing %d bytes from %s to %s ..." % (len(data), path.name, RECOVERY))
    try:
        stream_to_printer(p, image_write_command(), data)
    except Exception as exc:
        raise KernelError("the write did not finish (%s). The flag is not set, so the printer still starts the factory "
                          "kernel. Run restore-recovery again" % exc)
    if read_part(p, RECOVERY) != data:
        raise KernelError("READ BACK DOES NOT MATCH the backup - do NOT set the flag. The flag is not set, so the printer "
                          "still starts the factory kernel. Run restore-recovery again")
    say("restored and read back (%d bytes, whole partition compared): OK" % len(data))
    return read_state(p, backup_dir)


def _write_flag(p, data, before):
    p._run(flag_write_command(data), sudo=True)
    after = read_part(p, MISC)
    expect = before[:FLAG_OFFSET] + data + before[FLAG_OFFSET + FLAG_LENGTH:]
    if after[FLAG_OFFSET:FLAG_OFFSET + FLAG_LENGTH] != data or after != expect:
        raise KernelError("READ BACK DOES NOT MATCH - do not restart the printer; check with 'status'")
    say("flag %s: written and read back OK" % ("SET" if data == FLAG else "removed"))
    if data == FLAG:
        say(POWER_WARNING)
    return after


def clear_flag(p, backup_dir=None, yes=True):
    """32 zeros over the flag. Needs only SSH and sudo: Klipper/Moonraker may be dead, so no idle check (nothing restarts)."""
    state = read_state_for_clear(p)
    if state["field"] == EMPTY:
        say("The flag is not set: nothing to remove.")
        return state
    if not yes:
        say("Nothing written (add --yes). Command that would run:\n  " + flag_write_command(EMPTY))
        return state
    try:
        backup(p, backup_dir, parts=(MISC,))
    except Exception as exc:  # the way back must not depend on a backup
        say("warning: the backup of misc failed (%s) - going on, the way back matters more" % exc)
    _write_flag(p, EMPTY, state["misc"])
    say("The next start uses the factory kernel (restart the printer; 'rollback' does that too).")
    return state


def read_state_for_clear(p):
    misc = read_part(p, MISC)
    if len(misc) != MISC_SIZE:
        raise KernelError("misc has an unexpected size: %d - nothing was written" % len(misc))
    field = misc[FLAG_OFFSET:FLAG_OFFSET + FLAG_LENGTH]
    if field not in (FLAG, EMPTY):
        raise KernelError("the flag place in misc holds something else than the flag or zeros - nothing was written")
    say("flag in misc: ", "SET" if field == FLAG else "not set")
    return {"misc": misc, "field": field}


# ---------------------------------------------------------------- restart and check
RESCUE = """\
The printer does not start (or not on the expected kernel). Nothing here was tried on a real printer; read it all first.

1. Wait 5 minutes, switch the power off and on once. With the flag set, power-cycling alone does NOT bring back the
   factory kernel.
2. If SSH works at all (even without Klipper): python tools/kernel.py rollback --host IP --yes
   If the printer starts but 'recovery' itself is damaged or unwanted (flag removed first): put an earlier backup back with
   python tools/kernel.py restore-recovery --host IP [--from recovery-backup-<stamp>.img] --yes
   (the file is checked against its SHA256SUMS-<stamp>.txt first; the printer must be idle).
3. Maskrom (printer opened, USB-C cable PC <-> the SOC port, RKDevTool v3.19 + MiniLoaderAll.bin):
   Zero the whole 'misc' partition with one row in RKDevTool's write tab:
       address 0x%(misc)08X   (sector %(misc_dec)d of the DISK, 512-byte sectors = byte offset %(misc_bytes)d)
       file    misc-zera.img  (1 MiB = %(misc_size)d bytes of zeros = 0x800 sectors, so it covers 0x%(misc)X .. 0x%(misc_end)X)
   Units, so they are not mixed up: the flag itself is 32 bytes at byte %(flag_off)d INSIDE misc = sector %(flag_sector)d inside the
   partition = disk sector 0x%(flag_disk)X. Zeroing from disk sector 0x%(misc)X therefore removes it. An address 512x too
   small or too large would zero something else.
   misc-zera.img is not shipped: create it on the PC with  python tools/kernel.py rescue-help --make-file misc-zera.img
   (or: fsutil file createnew misc-zera.img 1048576  on Windows,  head -c 1048576 /dev/zero > misc-zera.img  on Linux).
4. Last resort: the full factory image KLP_IMG_QD_Q2_*_Release.img (erases everything, our modules must be installed again).
"""


def rescue_text():
    return RESCUE % {"misc": MISC_DISK_SECTOR, "misc_dec": MISC_DISK_SECTOR, "misc_bytes": MISC_DISK_SECTOR * SECTOR,
                     "misc_size": MISC_SIZE, "misc_end": MISC_DISK_SECTOR + MISC_SIZE // SECTOR - 1,
                     "flag_off": FLAG_OFFSET, "flag_sector": FLAG_SECTOR_IN_MISC, "flag_disk": FLAG_DISK_SECTOR}


def make_zero_file(path):
    Path(path).write_bytes(bytes(MISC_SIZE))
    say("created %s (%d zero bytes) on this PC" % (path, MISC_SIZE))


def default_connect(p):
    """A function that opens a new connection to the same printer (the old one dies with the restart)."""
    transport = p.client.get_transport()
    host, port = transport.getpeername()[:2]
    user = transport.get_username()

    def connect():
        return type(p).open(host, user, port)
    return connect


def reboot_and_check(p, expect_v6, connect=None, timeout=180, sleep=time.sleep, clock=time.monotonic):
    """Restart, wait for SSH and look at `uname -v`. Returns the new connection or None (the Maskrom text is printed)."""
    connect = connect or default_connect(p)
    before = p._run("uname -v").decode().strip()
    t0 = clock()
    say("restarting the printer ...")
    try:
        p._run("reboot", sudo=True, check=False)
    except Exception:
        pass  # the connection may die before the answer
    sleep(20)
    q = None
    while clock() - t0 < timeout:
        try:
            q = connect()
            up = float(q._run("cat /proc/uptime").decode().split()[0])
            if up <= (clock() - t0) + 5:  # it really restarted (not the old system still shutting down)
                break
            q.close()
        except Exception:
            q = None
        sleep(5)
    else:
        q = None
    if q is None:
        say("THE PRINTER DID NOT COME BACK within %d s.\n%s" % (timeout, rescue_text()))
        return None
    after = q._run("uname -v").decode().strip()
    say("kernel now:", after)
    if expect_v6 and is_v6(after):
        say("OK: the printer runs the v6 kernel.")
    elif expect_v6:
        say("The printer is up, but on the FACTORY kernel (before: %s). The flag was not honoured (see the 03.04 note); "
            "remove it with clear-flag." % before)
    elif is_v6(after):
        say("The printer is up but STILL on v6 - run 'status'. If the flag is removed, restart once more.")
    else:
        say("OK: the printer is back on the factory kernel.")
    return q


def rollback(p, yes=True, backup_dir=None, read=input, connect=None, **wait):
    clear_flag(p, backup_dir, yes)
    if not yes:
        return None
    try:
        check_idle(p)
    except Exception as exc:
        if exc.__class__.__name__ == "PrinterBusy":
            say("The flag is removed, but the printer is busy (%s): restart it yourself when it is idle." % exc)
            return None
        say("warning: could not check what the printer is doing (%s)." % str(exc).splitlines()[0])
        try:
            if read("Klipper does not answer. Restart the printer now anyway? [y/N] ").strip().lower() not in ("y", "yes", "t", "tak"):
                return None
        except EOFError:
            return None
    return reboot_and_check(p, expect_v6=False, connect=connect, **wait)


# ---------------------------------------------------------------- the installer's step
def _ask(read, question):
    try:
        return read("%s [y/N] " % question).strip().lower() in ("y", "yes", "t", "tak")
    except EOFError:
        return False


INTRO = ("\nRun the printer on the tweaked kernel v6 (swap in compressed RAM, working memory limits). The memory fixes of the\n"
         "AI service need it.\n"
         "The image file boot_v6.img (next to the installer, or downloaded from this project's kernel release, or you give its path;\n"
         "its size and SHA-256 are checked) is written to\n"
         "the 'recovery' partition, the factory 'boot' stays untouched, a flag in 'misc' makes the printer start it.\n"
         "Copies of recovery and misc (on 03.04 also boot) are saved on this PC first; the old recovery can be put back\n"
         "with 'restore-recovery'. " + POWER_WARNING + "\n")


# A release of its own (a pre-release, so it is never the "latest" the printers' updater asks for), not tied to any version:
IMAGE_URL = "https://github.com/muchak1994-lpg/qidi-q2-0204-tweaked/releases/download/kernel-v6-image/boot_v6.img"
DOWNLOADED = REPO / "backups" / "kernel-image" / "boot_v6.img"     # where a download is kept (backups/ is not in git)


def default_image(root=None, extra=()):
    """boot_v6.img lying next to the installer or kept from an earlier download, or None. Its SHA-256 is checked all the same."""
    root = Path(root) if root else REPO
    places = [root / "boot_v6.img", root / "kernel" / "boot_v6.img", DOWNLOADED] if not extra else \
        [root / "boot_v6.img", root / "kernel" / "boot_v6.img", *map(Path, extra)]
    return next((str(f) for f in places if f.is_file()), None)


def download_image(dest=None, url=IMAGE_URL, size=IMAGE_BYTES, sha=IMAGE_SHA256, timeout=30):
    """Fetch the image from the project's release. Kept only when size and SHA-256 are exactly the known ones; any
    problem is a message and None (the caller then asks for a file), never an error."""
    import urllib.request
    dest = Path(dest) if dest else DOWNLOADED
    part = dest.with_name(dest.name + ".part")
    say("Downloading the kernel image (about %.1f MB) from this project's kernel release ..." % (size / 1e6))
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        digest, got = hashlib.sha256(), 0
        with urllib.request.urlopen(url, timeout=timeout) as response, open(part, "wb") as out:
            while True:
                chunk = response.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > size:
                    raise KernelError("it is larger than the known image")
                digest.update(chunk)
                out.write(chunk)
        if got != size or digest.hexdigest() != sha:
            raise KernelError("it is not the known image (%d bytes, sha256 %s)" % (got, digest.hexdigest()))
        os.replace(part, dest)
        say("Downloaded and checked: %s" % dest)
        return str(dest)
    except Exception as exc:
        try:
            part.unlink()
        except OSError:
            pass
        say("The kernel image was not downloaded (%s)." % (str(exc) or exc.__class__.__name__))
        return None


def find_image(image=None):
    """The image to use: the given one, the Q2_KERNEL_IMAGE variable, a file next to the installer or kept from before, a download."""
    return image or os.environ.get("Q2_KERNEL_IMAGE") or default_image() or download_image()


def offer(p, mode="ask", image=None, read=input, connect=None, backup_dir=None, acked_0304=False, **wait):
    """The installer's kernel step. mode: ask / yes / no. Never raises: every problem is a message."""
    if mode == "no":
        return
    try:
        _offer(p, mode, image, read, connect, backup_dir, acked_0304, wait)
    except (KeyboardInterrupt, EOFError):
        say("\nKernel step left out. Run it any time: python tools/kernel.py status --host IP")
    except Exception as exc:
        text = str(exc)
        say("Kernel step skipped:", text if text else exc.__class__.__name__)


def _offer(p, mode, image, read, connect, backup_dir, acked_0304, wait):
    state = read_state(p, backup_dir)  # also refuses a firmware other than 02.04 / 03.04
    show(state)
    if state["field"] == FLAG and state["recovery"] == IMAGE_SHA256 and is_v6(state["kernel"]):
        say("The printer already runs the v6 kernel. (Back to factory: python tools/kernel.py rollback --host IP; "
            "old recovery back: python tools/kernel.py restore-recovery --host IP --yes)")
        return
    say(INTRO)
    if mode == "ask":
        if not _ask(read, "Put the tweaked kernel v6 on the printer?"):
            say("Kernel not changed. You can run the installer again any time to add it.")
            return
    check_idle(p)
    if state["recovery"] != IMAGE_SHA256:
        path = find_image(image)
        if not path:
            path = read("Path of the v6 image file (boot_v6.img, 7 434 240 bytes; empty = skip): ").strip().strip('"')
        if not path:
            say("No image file given - kernel not changed.")
            return
        data = check_image(path)
        say("The image matches the known SHA-256 (%s)." % IMAGE_SHA256)
    else:
        data = None
    confirm_0304(state, read, acked_0304)
    say(POWER_WARNING)
    if not _ask(read, "Write the kernel to 'recovery' and set the start flag in 'misc' now?"):
        say("Kernel not changed.")
        return
    if data is not None:
        flash(p, data, read, True, backup_dir)
    set_flag(p, read, True, backup_dir)
    if _ask(read, "Restart the printer now to start the new kernel?"):
        reboot_and_check(p, expect_v6=True, connect=connect, **wait)
    else:
        say("Done. The flag is set: the next restart starts v6.")


# ---------------------------------------------------------------- command line
def main(argv=None):
    ap = argparse.ArgumentParser(description="Tweaked kernel v6: flash / flag / rollback (see the top of tools/kernel.py).")
    ap.add_argument("command", choices=("status", "backup", "flash", "set-flag", "clear-flag", "rollback", "restore-recovery",
                                           "rescue-help"))
    ap.add_argument("--host")
    ap.add_argument("--user", default="mks")
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--image", help="flash: the v6 image file (boot_v6.img)")
    ap.add_argument("--from", dest="from_file", help="restore-recovery: the recovery-backup-<stamp>.img to write back "
                                                     "(default: the newest one in the backup folder)")
    ap.add_argument("--yes", action="store_true", help="really write (without it: only show)")
    ap.add_argument("--accept-0304", action="store_true", help="firmware 03.04: accept that the flag reader is unconfirmed")
    ap.add_argument("--backup-dir", help="where the copies of the partitions go (default: work/kernel-backup)")
    ap.add_argument("--make-file", help="rescue-help: create a 1 MiB file of zeros (misc-zera.img) here")
    args = ap.parse_args(argv)
    if args.command == "rescue-help":
        say(rescue_text())
        if args.make_file:
            make_zero_file(args.make_file)
        return 0
    if not args.host:
        ap.error("--host is required")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import install
        p = install.SSHPrinter.open(args.host, args.user, args.port)
    except Exception as exc:
        say("STOPPED: cannot open the printer:", exc)
        return 1
    try:
        if args.command == "status":
            show(read_state(p, args.backup_dir))
        elif args.command == "backup":
            backup(p, args.backup_dir)
        elif args.command == "flash":
            if not args.image:
                ap.error("flash needs --image")
            flash(p, check_image(args.image), input, args.accept_0304, args.backup_dir, args.yes)
        elif args.command == "set-flag":
            set_flag(p, input, args.accept_0304, args.backup_dir, args.yes)
        elif args.command == "clear-flag":
            clear_flag(p, args.backup_dir, args.yes)
        elif args.command == "rollback":
            rollback(p, args.yes, args.backup_dir)
        elif args.command == "restore-recovery":
            restore_recovery(p, args.from_file, input, args.accept_0304, args.backup_dir, args.yes)
        return 0
    except (KeyboardInterrupt, EOFError):
        say("\nstopped")
        return 1
    except Exception as exc:
        say("STOPPED:", exc)
        return 1
    finally:
        p.close()


if __name__ == "__main__":
    sys.exit(main())
