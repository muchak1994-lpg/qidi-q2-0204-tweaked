# Toolhead (THR) firmware flashing: design

Status: DRAFT for owner approval (11.12.2026). Nothing is built yet.

## Why
The stock toolhead firmware (THR 02.02.01.08) delivers about 390 accelerometer samples a second instead of 1600.
Today the fix is 13 manual steps (`docs/TOOLHEAD_ACCELEROMETER.md`). Owner's wish: a safe, repeatable command in our
own tooling ("swoj to swoj"), without taking on risk from a tool nobody here controls.

## Goals
- One command from the PC: check, back up, flash the patched firmware, verify, restart the printer services.
- Also the way back: stock firmware again (`revert`).
- A failed or interrupted write must never be silent, and must be survivable where the bootloader allows it.
- Tests that simulate failures, run in CI (stdlib only).

## Non-goals / anti-goals
- Not part of the default install and never automatic. A write happens only after the owner types an explicit yes.
- Not our own bootloader protocol (it would still derive from Valve Oil's reverse engineering, with less testing).
- No flashing of any image or bootloader that is not on the admitted list.
- Nothing is left on the printer afterwards.

## Approaches considered
1. Use Valve Oil's tool as is, by hand. Simple, but SSH drop or Ctrl-C can kill it mid-write; no tests of ours.
2. **Chosen: their write engine unchanged, everything around it ours.** Engine = `flash_thr_firmware.py` +
   `thr_bootloaders.py` + the firmware JSON, pinned at commit `ffb3029`, GPL-3.0, copied byte for byte into
   `tools/vendor/valveoil-thr/` with licence and attribution; a test checks the pinned hashes. We add the safety
   shell and our own failure tests. If the tests expose a flaw in the engine, only then do we replace that part.
3. Our own protocol from scratch. Rejected: same derivation, untested against real hardware, higher risk.

## Design
`tools/thr_flash.py` (PC side, paramiko like the installer), commands `status`, `backup`, `flash`, `revert`.
- Preconditions (all checked, refuse otherwise): printer idle (no print, no drying, no Box activity), bootloader and
  current firmware on the admitted list, backup of the current firmware saved to the PC and its hash re-read.
- Confirmation: prints what will happen, the hashes, the risk; needs the typed word `yes`.
- Run: engine started on the printer **detached from SSH** (`setsid`, output to a log in the home directory, status
  file). The PC polls; a dropped SSH link or Ctrl-C on the PC does not stop the write; `status` re-attaches.
- Klipper and qidi-client are stopped for the write (engine requires it) and always started again at the end,
  also on failure. Engine exit codes (3 unsupported bootloader, 4 fell back to stock, 5 end unconfirmed,
  1 failure) are translated into plain Polish/English messages and a clear "what state is the head in".
- After: read back with the existing `TWEAKED_THR_CHECK` (hashes, 1600 Hz), then remove engine and logs from the
  printer.
- Uploads go to the home directory, not RAM disk (installer rule: do not use printer RAM for temp files).

## Tests (first, they must fail first)
Fake bootloader on the transport level (engine's `serialhdl` replaced by a simulator): normal write; NAK on a
packet; no reply; link lost mid-write; wrong CRC; end not confirmed; unsupported bootloader. Plus: wrapper keeps
running after SIGHUP/closed SSH channel; refuses during print or drying; refuses unknown image; services restarted
after every outcome; nothing left on the printer; vendored files hash-match the pinned commit.

## Known limits (said openly)
- Power cut during the write: not covered by any software; recovery only if the bootloader survives.
- Fallback to stock only for bootloader `31f8344d` (the owner's head); other bootloaders: engine refuses.
- Bootloader timings cannot be verified by reading; the failure/rescue path has never run on real hardware.

## Real hardware gate
Nothing touches the toolhead without the owner's explicit yes in the chat, on an idle printer, someone present.
First real test on the owner's head: `revert` to stock, then `flash` again (this path has never been tested).
Until that is done the module is documented as "tested on one printer, one direction".

## Open decisions for the owner
- The old note says "the installer does not flash the toolhead": it stays true (separate tool, not the installer).
- Where it ends up: a standalone `tools/thr_flash.py` plus doc update, not a printer module.
