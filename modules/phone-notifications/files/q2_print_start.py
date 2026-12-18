# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: "Print started" as soon as the printer takes a print file.
#
# The macros cannot do that reliably: the start of a print (PRINT_START: heating, bed levelling) holds the G-code queue for
# minutes and the 15 s tick of the notifications waits behind it (printer, 01.12.2026: file started 16:45:33, message
# 16:52:40). Only during the plate check before it is the queue free, and that check does not run on every printer.
# This object looks at print_stats 4 times a second, which needs no G-code queue. For a new print it starts the sender in
# the background (never waiting for it) and tells the macros: printer.q2_print_start.job (the number of the print: the second
# it started, seconds since 1970; no counter, so a restart of Klipper cannot bring an old number back) and .name (the macros need both when a print is cancelled before their tick has seen it).
# Both messages carry the buttons "Get a photo" and "Stop print" (= "stop <job>": the listener asks "Stop the print?" and only
# a "Yes" cancels, and only while this print is the one that runs).
# It also says "Print resumed" when a paused print goes on: the same watch, so that a short pause is not missed.
# It only reads; it changes nothing on the printer, and no failure here reaches the print.

import logging
import subprocess
import time

PERIOD = 0.25   # seconds between two looks
SEND = '/home/qidi/q2-notify/q2_notify_send.sh'
DROP = '\'"#;*\\'   # what the macros drop from a file name too: the name goes into a G-code line


class Q2PrintStart:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.popen = subprocess.Popen
        self.clock = time.time
        self.running = False    # a print was running or paused at the last look
        self.paused = False     # it was paused at the last look
        self.job = 0
        self.name = ''
        self.senders = []
        self.failing = False
        self.printer.register_event_handler('klippy:ready', self._start)

    def _start(self):
        self.reactor.register_timer(self._look, self.reactor.monotonic() + PERIOD)

    def _look(self, eventtime):
        # An exception in a timer would shut Klipper down: nothing may leave this function.
        try:
            self._check(eventtime)
            self.failing = False
        except Exception:
            if not self.failing:
                logging.exception('q2_print_start: the start of a print could not be announced')
            self.failing = True
        return eventtime + PERIOD

    def _check(self, eventtime):
        self.senders = [s for s in self.senders if s.poll() is None]   # collects the ones that have ended
        stats = self.printer.lookup_object('print_stats').get_status(eventtime)
        was, self.running = self.running, stats['state'] in ('printing', 'paused')
        was_paused, self.paused = self.paused, stats['state'] == 'paused'
        if was_paused and stats['state'] == 'printing':
            self._send('Print resumed', self.name)      # the print really goes on: after the resume's preparation
            return
        if was or not self.running:
            return              # nothing new: a pause and its end are the same print
        name = str(stats['filename'] or '').split('/')[-1]   # as the macros do
        self.name = ''.join(c for c in name if c not in DROP and c >= ' ') or 'print'
        self.job = max(int(self.clock()), self.job + 1)   # the second it started; never the same twice, even if the clock is set back
        sdcard = self.printer.lookup_object('virtual_sdcard', None)
        if getattr(sdcard, '_printer_off_power_resume', None) is not None:
            return              # going on after a power cut: this print was announced before
        # The sender (sh + curl, with time limits) replaces the two tokens with the layer count and the slicer's estimate.
        self._send('Print started', self.name + '\n@@LAYERS@@\n@@EST:0@@')

    def _send(self, title, text):
        self.senders.append(self.popen(
            ['sh', SEND, title, text, '--prio', '3', '--action', 'Get a photo=photo',
             '--action', 'Stop print=stop %d' % self.job],       # the button counts only for this print (it asks first)
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    def get_status(self, eventtime):
        return {'job': self.job, 'name': self.name}


def load_config(config):
    return Q2PrintStart(config)
