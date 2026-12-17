# SPDX-License-Identifier: GPL-3.0-or-later
# q2-tweaked (klipper-ram-lock): keep Klipper's memory in RAM.
#
# The idea and the numbers come from Valve Oil (thelegendtubaguy/Valve-Oil, klipper_health.py, GPL-3.0):
# when another program takes most of the host's memory, the kernel swaps out the parts of Klipper it is not
# touching at that moment and drops its code pages; Klipper then waits for them from the flash when it next
# needs them. On a Max 4 (Valve Oil #594) every Klipper thread froze for about 3.4 s and X and Y slipped; on a
# Plus 5 a program that filled memory swapped 30 MB of unlocked Klipper out (258 to 715 major page faults,
# timers up to 143 to 363 ms late), while a locked Klipper took none (timers at most 77 to 116 ms late).
# The Q2 has 512 MB, and with the AI service running Klipper already has part of its memory in swap.
#
# This module only calls mlockall(MCL_CURRENT | MCL_FUTURE | MCL_ONFAULT) once, when Klipper loads it:
# every page that is in memory now, and every page Klipper touches later, stays in RAM. MCL_ONFAULT means
# untouched reserved memory (thread stacks, malloc arenas) costs nothing. It needs the service's
# LimitMEMLOCK to be raised (the module's systemd drop-in does that); without it, or on a kernel without
# MCL_ONFAULT, nothing is locked and the reason goes to klippy.log. Nothing else is changed.
#
# Config section (added by the module): [q2_klipper_mlock]
# Status (printer.q2_klipper_mlock): locked (bool), error (text), vm_lck_kb (locked memory in kB)
import ctypes
import logging
import os

MCL_CURRENT = 1
MCL_FUTURE = 2
MCL_ONFAULT = 4

# Module-level: Klipper's RESTART keeps imported modules, and one lock is enough for the process.
_STATE = {"locked": False, "error": "not tried", "tried": False}


def _vm_lck_kb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmLck:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def lock_memory(libc=None):
    """Lock Klipper's memory once. Returns the state dict; never raises."""
    if _STATE["tried"]:
        return _STATE
    _STATE["tried"] = True
    try:
        if libc is None:
            libc = ctypes.CDLL(None, use_errno=True)
        if libc.mlockall(MCL_CURRENT | MCL_FUTURE | MCL_ONFAULT) != 0:
            err = ctypes.get_errno()
            _STATE["error"] = "mlockall failed: %s (errno %d)%s" % (
                os.strerror(err), err,
                "; LimitMEMLOCK of the service is too low" if err == 12 or err == 1 else "")
            logging.warning("q2_klipper_mlock: %s - Klipper keeps running unlocked", _STATE["error"])
        else:
            _STATE["locked"] = True
            _STATE["error"] = ""
            logging.info("q2_klipper_mlock: Klipper's memory is locked in RAM (VmLck %s kB)", _vm_lck_kb())
    except Exception as exc:  # a missing libc symbol must never stop Klipper
        _STATE["error"] = "mlockall not available: %s" % (exc,)
        logging.warning("q2_klipper_mlock: %s - Klipper keeps running unlocked", _STATE["error"])
    return _STATE


class Q2KlipperMlock:
    def __init__(self, config):
        lock_memory()

    def get_status(self, eventtime=None):
        return {"locked": _STATE["locked"], "error": _STATE["error"], "vm_lck_kb": _vm_lck_kb()}


def load_config(config):
    return Q2KlipperMlock(config)
