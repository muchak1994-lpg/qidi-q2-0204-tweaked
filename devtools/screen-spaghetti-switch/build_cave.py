#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Q2 tweaked 02.04 - build the screen part of the module screen-spaghetti-switch and write its module.json.
#
#   python devtools/screen-spaghetti-switch/build_cave.py            (Windows or Linux, from the repository)
#
# Needs aarch64-linux-gnu-gcc (Ubuntu gcc-aarch64-linux-gnu 15.2); on Windows it is called through WSL (distribution
# "Ubuntu"). The byte edits are made against the screen program as all modules BEFORE this one build it.
import hashlib
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build  # noqa: E402

ID = "screen-spaghetti-switch"
ORDER = 160
CLIENT = "/home/qidi/QIDI_Client/bin/qidiclient"
CODE_V, CODE_F = 0x8102000, 0x5642000          # 12 KiB, behind the 8 KiB of the segment screen-program adds at 0x8100000
BSS_V = 0x8111000                              # behind its 4 KiB of zero memory at 0x8110000
PHDR_CODE, PHDR_BSS = 0x567c738, 0x567c770     # their program headers (file offsets)
HOOK_PAGE = (0x4f724c, 0x7011e0, "hook_page")      # Control page: after the "Lighting" switch is made
HOOK_VALUE = (0x6aeb5c, 0x619420, "value_stub")    # status router: every object of a report
HOOK_MUTE = (0x609ed4, 0x68c890, "noodle_muted")   # spaghetti window: "has the user muted it?"
NAME_V, NAME_OLD, NAME_NEW = 0x5862178, b"neopixel RGB", b"q2_spaghetti"   # one name of the subscription list


def tool(args, cwd):
    if os.name != "nt":
        return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout
    def wsl(p):
        return "/mnt/%s%s" % (p.drive[0].lower(), p.as_posix()[2:])
    return subprocess.run(["wsl.exe", "-d", "Ubuntu", "-u", "root", "--cd", wsl(cwd), "--exec"] + args,
                          check=True, capture_output=True, text=True).stdout


# the icon: one tangled thread with open loops lying on the bed (ag1's mock-up "D", drawn in a 19x20 box)
ICON_W = ICON_H = 22                                  # the size of QIDI's bulb, so both words start at the same place
THREAD = [(2, 14.5), (2.5, 7), (7, 2), (11, 5), (8, 10.5), (4.5, 8), (8.5, 4.5), (14.5, 3), (17, 8), (13, 12.5),
          (9.5, 9.5), (12.5, 7), (15.5, 11), (16.5, 14.5)]
BED = [(1.5, 17.8), (17, 17.8)]


def smooth(p):
    """Catmull-Rom through the points."""
    p = [p[0]] + p + [p[-1]]
    res = []
    for i in range(1, len(p) - 2):
        for j in range(16):
            t = j / 16
            res.append(tuple(.5 * (2 * p[i][k] + (p[i+1][k] - p[i-1][k]) * t
                       + (2 * p[i-1][k] - 5 * p[i][k] + 4 * p[i+1][k] - p[i+2][k]) * t * t
                       + (3 * p[i][k] - p[i-1][k] - 3 * p[i+1][k] + p[i+2][k]) * t ** 3) for k in (0, 1)))
    return res + [p[-2]]


def coverage(strokes, x, y, n=5):
    hit = 0
    for sy in range(n):
        for sx in range(n):
            px, py = x + (sx + .5) / n, y + (sy + .5) / n
            for pts, half in strokes:
                for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                    dx, dy = bx - ax, by - ay
                    t = max(0., min(1., ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1.)))
                    if (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2 <= half * half:
                        break
                else:
                    continue
                hit += 1
                break
    return hit / (n * n)


def icon_header():
    strokes = [([(x + 1.5, y + 1) for x, y in smooth(THREAD)], 1.25 / 2), ([(x + 1.5, y + 1) for x, y in BED], 1.6 / 2)]
    alpha = [int(round(coverage(strokes, x, y) * 255)) for y in range(ICON_H) for x in range(ICON_W)]
    out = ["#define ICON_W %d" % ICON_W, "#define ICON_H %d" % ICON_H]
    # pixels: blue, green, red, alpha. Off = the grey of QIDI's unlit bulb; unusable = as faint as the greyed word
    for name, bgr, scale in (("icon_blue_px", (245, 130, 36), 255), ("icon_off_px", (166, 166, 166), 255),
                             ("icon_grey_px", (229, 229, 229), 130), ("icon_faint_px", (245, 130, 36), 130)):
        px = [v for a in alpha for v in (bgr + (a * scale // 255,))]
        out.append("static const u8 %s[%d] = {%s};" % (name, len(px), ",".join(map(str, px))))
    return "\n".join(out) + "\n"


def compile_cave(tmp):
    tmp.mkdir(parents=True, exist_ok=True)
    for name in ("cave.c", "stub.S"):
        (tmp / name).write_bytes((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
    (tmp / "icon.h").write_bytes(icon_header().encode())
    (tmp / "cave.ld").write_bytes((
        "SECTIONS {\n  . = %#x; .text : { *(.text*) *(.rodata*) }\n  . = %#x; .bss (NOLOAD) : { *(.bss*) *(COMMON) }\n"
        "  .data : { *(.data*) }\n  /DISCARD/ : { *(.eh_frame*) *(.note*) *(.comment) }\n}\n" % (CODE_V, BSS_V)).encode())
    tool(["aarch64-linux-gnu-gcc", "-Os", "-Wall", "-Werror", "-fno-pic", "-fno-plt", "-fno-stack-protector",
          "-ffreestanding", "-fno-asynchronous-unwind-tables", "-mno-outline-atomics", "-mcpu=cortex-a53",
          "-c", "cave.c", "-o", "cave.o"], tmp)
    tool(["aarch64-linux-gnu-gcc", "-c", "stub.S", "-o", "stub.o"], tmp)
    tool(["aarch64-linux-gnu-ld", "-static", "--orphan-handling=warn", "--no-warn-rwx-segments", "-e", "hook_page", "-T", "cave.ld",
          "cave.o", "stub.o", "-o", "cave.elf"], tmp)
    tool(["aarch64-linux-gnu-objcopy", "-O", "binary", "-j", ".text", "cave.elf", "cave.bin"], tmp)
    syms, sizes = {}, {}
    for line in tool(["aarch64-linux-gnu-nm", "cave.elf"], tmp).splitlines():
        bits = line.split()
        if len(bits) == 3:
            syms[bits[2]] = int(bits[0], 16)
    for line in tool(["aarch64-linux-gnu-size", "-A", "cave.elf"], tmp).splitlines():
        bits = line.split()
        if len(bits) == 3 and bits[0].startswith("."):
            sizes[bits[0]] = int(bits[1])
    assert not sizes.get(".data"), "initialised data is not possible here"
    assert sizes.get(".bss", 0) <= 0x1000
    return (tmp / "cave.bin").read_bytes(), syms


def branch(src, dst):
    off = (dst - src) // 4
    assert -(1 << 25) <= off < (1 << 25)
    return struct.pack("<I", 0x94000000 | (off & 0x3ffffff))


def main():
    mods = [m for m in build.load_modules() if m["id"] != ID and m["order"] < ORDER and CLIENT in m.get("files", {})]
    base = build.build(mods, with_sources=False)[0][CLIENT]
    code, syms = compile_cave(ROOT / "work" / ID)
    room = 0x3000
    assert len(code) <= room, len(code)
    edits = []

    def edit(offset, new, old=None):
        cur = base[offset:offset + len(new)]
        if old is not None:
            assert cur == old, (hex(offset), cur.hex(), old.hex())
        edits.append([offset, cur.hex(), new.hex()])

    for src, callee, target in (HOOK_PAGE, HOOK_VALUE, HOOK_MUTE):
        edit(src - 0x400000, branch(src, syms[target]), branch(src, callee))
    assert base.count(NAME_OLD + b"\0") == 1
    edit(NAME_V - 0x400000, NAME_NEW, NAME_OLD)
    assert not any(base[CODE_F:CODE_F + room]), "the place for the code is not free"
    edit(CODE_F, code)
    for at, new_size, load_v, fields in ((PHDR_CODE, 0x5000, 0x8100000, (32, 40)), (PHDR_BSS, 0x2000, 0x8110000, (40,))):
        assert struct.unpack_from("<IIQQ", base, at)[0::3] == (1, load_v), "program header is not where it was"
        for field in fields:
            edit(at + field, struct.pack("<Q", new_size))
    out = bytearray(base)
    for offset, old, new in edits:
        out[offset:offset + len(new) // 2] = bytes.fromhex(new)
    mod = {
        "id": ID, "group": "Printer screen", "short": "Spaghetti switch above Lighting", "order": ORDER,
        "title": "Printer screen, Control page: a second switch \"Spaghetti\" with its own icon above \"Lighting\", both pills the same width (shows Klipper's "
                 "q2_spaghetti, sends TWEAKED_SPAGHETTI); while it is off in a print, no spaghetti window and no pause; the phone's "
                 "Continue / Stop of an AI alarm window is pressed on the screen without waking it",
        "files": {CLIENT: {"byte_edits": edits}},
        "restart": ["qidi-client"],
        "note": "Our code (%d bytes) in the segment of screen-program, source and builder in devtools/%s/. Three calls "
                "are redirected (the third: while q2_spaghetti is available and off, a spaghetti report is ignored), one unused name of the screen's subscription list (neopixel RGB) becomes q2_spaghetti, "
                "two program headers grow. The field q2_spaghetti.tap (a new number = the phone's answer) presses the button of QIDI's "
                "alarm window with the event a finger makes, on the screen thread, only while that window is shown. "
                "Needs screen-program and the Klipper object q2_spaghetti." % (len(code), ID),
    }
    target = ROOT / "modules" / ID / "module.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((json.dumps(mod, indent=1) + "\n").encode("utf-8"))
    print("code %d B, %d byte edits" % (len(code), len(edits)))
    print("screen program %s -> %s" % (hashlib.sha256(base).hexdigest()[:16], hashlib.sha256(bytes(out)).hexdigest()[:16]))


if __name__ == "__main__":
    main()
