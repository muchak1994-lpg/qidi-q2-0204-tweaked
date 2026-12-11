# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic) and Codex "Stefan" (OpenAI)
"""A pretend toolhead bootloader for the tests of the flashing engine (helper, not a test).

It speaks the packet protocol the vendored engine (tools/vendor/valveoil-thr) uses on the serial line and has a fake
clock, so a 120 s "no answer" takes no real time. IMPORTANT: this is OUR MODEL of the bootloader, built from the
engine's own code. It tests that the engine reacts sensibly to failures; it does not prove how the real bootloader
behaves.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
VENDOR = REPO / "tools" / "vendor" / "valveoil-thr"
sys.path.insert(0, str(VENDOR / "scripts"))
import flash_thr_firmware as engine  # noqa: E402
import thr_bootloaders as boots  # noqa: E402

PROFILE = boots.SECOND  # bootloader 31f8344d: the owner's head, the only one with a recovery path


class Clock:
    """Time that only moves when somebody sleeps or waits for the line."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeBootloader:
    """Port-shaped object (read, write, flush) with a bootloader behind it.

    faults (all optional):
      nack          {packet index: how many times to answer "CRC error" before accepting}
      lose_reply    {packet index: how many times the packet is stored but its answer is lost}
      dead_at       packet index from which the device never answers again
      reset_at      packet index at which the device resets: it forgets the session and is a fresh bootloader
      no_start_ack  the start command is executed (flash erased) but its answer is lost
      no_end_ack    the end command is never answered
      wrong_identity answer the identity request with something else
    """

    def __init__(self, clock, profile=PROFILE, **faults):
        self.clock, self.profile, self.faults = clock, profile, dict(faults)
        self.out = bytearray()
        self.incoming = bytearray()
        self.session = False
        self.flash = {}          # packet index -> bytes (what is in the application area)
        self.erased = 0          # how many times the application was erased
        self.starts = 0
        self.packets = []        # every data packet index received, in order
        self.ends = 0
        self.nacked = {}
        self.lost = {}
        self.dead = False

    # --- the port the engine sees -------------------------------------------------------------------------------
    def write(self, raw):
        self.incoming.extend(raw)
        self._parse()
        return len(raw)

    def flush(self):
        pass

    def read(self, size):
        self.clock.sleep(0.05)  # waiting for the line costs time
        data, self.out = bytes(self.out[:size]), self.out[size:]
        return data

    # --- the device ---------------------------------------------------------------------------------------------
    def _parse(self):
        while self.incoming:
            if self.incoming[0] != 0xa5:
                del self.incoming[0]
                continue
            if len(self.incoming) < 4:
                return
            size = int.from_bytes(self.incoming[2:4], "big")
            end = size + 6
            if len(self.incoming) < end:
                return
            raw = bytes(self.incoming[:end])
            del self.incoming[:end]
            if int.from_bytes(raw[-2:], "big") != engine.crc16(raw[1:-2]):
                continue
            self._handle(raw[1], raw[4:-2])

    def _reply(self, kind, payload):
        self.out.extend(engine.encode(kind, payload))

    def _handle(self, kind, payload):
        if self.dead:
            return
        dead_at = self.faults.get("dead_at")
        if kind == 0:
            if self.session and self.faults.get("session_answers_identity") is not True:
                return  # a running session does not answer identity (the engine relies on that)
            ident = b"\xde\xad" if self.faults.get("wrong_identity") else self.profile.identity_reply
            self._reply(0, ident)
        elif kind == 1 and payload[:2] == b"\x01\x00":
            self.starts += 1
            self.erased += 1
            self.flash = {}
            self.session = True
            if not self.faults.get("no_start_ack"):
                self._reply(1, self.profile.start_reply)
        elif kind == 1 and payload == b"\x02\x01":
            self.ends += 1
            if self.session and not self.faults.get("no_end_ack"):
                self._reply(1, self.profile.end_reply)
            self.session = False
            self.dead = True  # the bootloader jumped to the application: the line is silent for it from now on
        elif kind == 2:
            if not self.session:
                return  # a fresh bootloader ignores data it was not asked to expect
            index = int.from_bytes(payload[:4], "big")
            self.packets.append(index)
            if dead_at is not None and index >= dead_at:
                self.dead = True
                return
            reset_at = self.faults.get("reset_at")
            if reset_at is not None and index == reset_at:
                self.faults.pop("reset_at")
                self.session = False  # the board rebooted: a fresh bootloader that has forgotten the session
                return
            header = payload[:6]
            if self.nacked.get(index, 0) < self.faults.get("nack", {}).get(index, 0):
                self.nacked[index] = self.nacked.get(index, 0) + 1
                self._reply(2, header + b"\x02")
                return
            self.flash[index] = payload[6:]
            if self.lost.get(index, 0) < self.faults.get("lose_reply", {}).get(index, 0):
                self.lost[index] = self.lost.get(index, 0) + 1
                return
            self._reply(2, header + b"\x01")

    def image(self):
        return b"".join(self.flash[i] for i in sorted(self.flash))
