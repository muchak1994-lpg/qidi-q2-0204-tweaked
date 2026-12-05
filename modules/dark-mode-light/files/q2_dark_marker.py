# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - dark mode: tell the AI camera service that it must not look.
#
# Asked for by the caselight object (q2_ai_off, q2_print_light.py): light switched off during a print, or the
# spaghetti detection switched off for this print.
#
# Why: such a switch reaches only Klipper's record of the AI settings. The AI service
# and the screen program never ask it: with the chamber lit (a tap on the screen, a phone picture, a bright room) a
# spaghetti report still paused the print. The brightness gate inside the AI service (algo-app-gate) shows its models a
# grey picture as long as the file PATH is fresh.
#
# While the detection is to be off (q2_ai_off) the file is
# touched every BEAT seconds; otherwise it is removed. If Klipper dies, the file grows old and the gate ignores it, so
# the service never stays blind. Not while the plate check before a print runs: a grey picture would always pass it.
# No saved setting is changed. Nothing here may raise: an exception in a timer would shut Klipper down.

import logging
import os

PATH = '/tmp/q2_dark_mode'
BEAT = 2.


class Q2DarkMarker:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.failed = False
        self.timer = self.reactor.register_timer(self._beat, self.reactor.NEVER)
        self.printer.register_event_handler('klippy:ready', self._ready)

    def _ready(self):
        self._write(False)
        self.reactor.update_timer(self.timer, self.reactor.monotonic() + BEAT)

    def _wanted(self):
        smart = self.printer.lookup_object('smart_output_pin caselight', None)
        if not getattr(smart, 'q2_ai_off', False):
            return False
        ai = self.printer.lookup_object('ai_func_manager', None)
        return getattr(ai, '_foreign_check_sd', None) is None

    def _write(self, wanted):
        try:
            if wanted:
                with open(PATH, 'a'):
                    os.utime(PATH, None)
            elif os.path.lexists(PATH):
                os.remove(PATH)
            self.failed = False
        except Exception:
            if not self.failed:      # once, not at every beat
                self.failed = True
                logging.exception('q2_dark_marker: the mark for the AI service could not be written or removed')

    def _beat(self, eventtime):
        try:
            self._write(self._wanted())
        except Exception:
            logging.exception('q2_dark_marker')
        return eventtime + BEAT


def load_config(config):
    return Q2DarkMarker(config)
