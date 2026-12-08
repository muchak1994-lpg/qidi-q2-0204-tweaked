# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: filament drying in the chamber - started, halfway, finished (or stopped).
#
# QIDI's multi_color_controller says whether a drying runs and when it ends; this object looks at it every few seconds,
# which needs no G-code queue, and starts the sender in the background. Each message but "halfway" (sent quietly) has
# the button "Get a photo".
# Two shapes of that state:
#   01.01.02.04   drying.extra            {dry_state, end_time = clock time in seconds since 1970}
#   03.x          filament_dry_extra      {dry_state, end_time = minutes left, rounded up}
# The drying of a QIDI Box is not announced (only the chamber's, "extra").
# It only reads; it changes nothing on the printer, and no failure here reaches the drying or a print.

import logging
import subprocess
import time

PERIOD = 5.          # seconds between two looks
OFF_LOOKS = 2        # so many looks in a row without a drying end it (one odd reading does not)
TIME_LOOKS = 3       # so many looks are waited for the end time before "started" goes out without it
AT_THE_END = 150.    # no more than this left at the last look = "finished" (03.x counts whole minutes)
CHANGED = 180.       # the planned end moved by more than this: the drying time was changed
SEND = '/home/qidi/q2-notify/q2_notify_send.sh'


def duration(seconds):
    minutes = int(max(0., seconds) + 30) // 60
    return '%dh %02dm' % (minutes // 60, minutes % 60) if minutes >= 60 else '%d min' % minutes


class Q2DryingNotify:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.popen = subprocess.Popen
        self.clock = time.time          # only to read the clock time of 01.01.02.04; spans are counted on the reactor
        self.looked = False             # a first look has been taken
        self.run = None                 # the drying that is followed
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
                logging.exception('q2_drying_notify: the state of the filament drying could not be followed')
            self.failing = True
        return eventtime + PERIOD

    def _read(self, eventtime):
        """(drying runs, seconds left or None); None when QIDI's controller says nothing."""
        controller = self.printer.lookup_object('multi_color_controller', None)
        if controller is None:
            return None
        status = controller.get_status(eventtime)
        if not isinstance(status, dict) or not status:
            return None
        dry = status.get('filament_dry_extra')
        if not isinstance(dry, dict):
            for key in ('extra', 'drying'):
                inner = status.get(key)
                inner = inner if isinstance(inner, dict) else {}
                dry = inner.get('filament_dry_extra' if key == 'extra' else 'extra')
                if isinstance(dry, dict):
                    break
        if not isinstance(dry, dict):
            return (False, None) if isinstance(status.get('drying'), dict) else None
        if int(dry.get('dry_state', 0) or 0) != 1:
            return False, None
        end = float(dry.get('end_time', 0) or 0)
        if end > 1e9:
            left = end - self.clock()
        else:
            left = end * 60.
        return True, left if left > 0 else None

    def _check(self, eventtime):
        self.senders = [s for s in self.senders if s.poll() is None]   # collects the ones that have ended
        state = self._read(eventtime)
        if state is None:
            return
        running, left = state
        first, self.looked = not self.looked, True
        if running:
            if self.run is None:
                # A drying that already runs at the first look began before Klipper started: only its end is announced.
                self.run = {'start': eventtime, 'end': None, 'total': None, 'told': first, 'half': first,
                            'looks': 0, 'off': 0}
            self._follow(self.run, eventtime, left)
        elif self.run is not None:
            self.run['off'] += 1
            if self.run['off'] >= OFF_LOOKS:
                self._finish(self.run, eventtime)
                self.run = None

    def _follow(self, run, eventtime, left):
        run['off'] = 0
        run['looks'] += 1
        elapsed = eventtime - run['start']
        if left is not None:
            end = eventtime + left
            if run['end'] is None or abs(end - run['end']) > CHANGED:
                run['total'] = elapsed + left
            run['end'] = end
        if not run['told'] and (run['total'] is not None or run['looks'] >= TIME_LOOKS):
            run['told'] = True
            text = 'The drying time is not known yet.'
            if run['total'] is not None:
                remaining = run['end'] - eventtime
                text = '%s, done at @@+%d@@' % (duration(run['total']), int(remaining))
            self._send('Filament drying started', text, 3)
        if not run['half'] and run['total'] is not None and elapsed >= run['total'] / 2.:
            run['half'] = True
            remaining = max(0., run['end'] - eventtime)
            # Only for information and often in the night: priority 2 (no sound, no vibration) and no button.
            self._send('Filament drying halfway', '%s left, done at @@+%d@@' % (duration(remaining), int(remaining)), 2,
                       picture=False)

    def _finish(self, run, eventtime):
        gone = eventtime - run['start'] - OFF_LOOKS * PERIOD   # when it was last seen running, about
        if run['end'] is None:
            self._send('Filament drying ended', 'The heaters of the drying are no longer on.', 3)
        elif run['end'] - (run['start'] + gone) <= AT_THE_END and gone >= run['total'] / 2.:
            self._send('Filament drying finished', 'Drying time: %s' % duration(run['total']), 3)
        else:
            self._send('Filament drying stopped', 'Stopped before its time, %s were left.'
                       % duration(run['end'] - (run['start'] + gone)), 3)

    def _send(self, title, text, priority, picture=True):
        # The sender (sh + curl, with time limits) turns @@+SECONDS@@ into a clock time and does nothing when the
        # notifications are off.
        button = ['--action', 'Get a photo=photo drying'] if picture else []
        self.senders.append(self.popen(
            ['sh', SEND, title, text, '--prio', str(priority)] + button,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))


def load_config(config):
    return Q2DryingNotify(config)
