# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: a print that ends by an error. One message: "Print error", the file's name, what
# happened, and a picture of the chamber. A dark chamber is lit and the camera gets 5 s first.
#
# It runs on reactor timers, not in the G-code queue, so it also goes out when that queue is stuck. It only reads; no
# failure here reaches the printer.

import logging
import subprocess

READ = .2        # s: QIDI sets the error's text just after it has told everybody about the new state
SETTLE = 5.      # s the camera gets after the light
SEND = '/home/qidi/q2-notify/q2_notify_send.sh'
SNAPSHOT = 'http://127.0.0.1/webcam/?action=snapshot'


class Q2ErrorNotify:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.popen = subprocess.Popen
        self.senders = []
        self.name = self.reason = ''
        self.printer.register_event_handler('print_stats:printer_stats_changed', self._changed)

    def _changed(self, old_status, new_status):
        try:
            if new_status != 'error' or old_status not in ('printing', 'paused'):
                return
            self.name = str(self._stats().get('filename') or 'print').split('/')[-1]
            self.reason = ''
            self.reactor.register_timer(self._look, self.reactor.monotonic() + READ)
        except Exception:
            logging.exception('q2_error_notify: the end by an error could not be followed')

    def _stats(self):
        return self.printer.lookup_object('print_stats').get_status(self.reactor.monotonic())

    def _look(self, eventtime):
        # An exception in a timer would shut Klipper down: nothing may leave this function.
        try:
            lines = str(self._stats().get('message') or '').strip().splitlines()
            self.reason = (lines[0] if lines else 'The printer gave no reason.')[:300]
            photo = self.printer.lookup_object('q2_photo_light', None)
            if photo is not None:
                photo.light()
        except Exception:
            logging.exception('q2_error_notify: reason or light')
        try:
            self.reactor.register_timer(self._send, self.reactor.monotonic() + SETTLE)
        except Exception:
            logging.exception('q2_error_notify: the message could not be prepared')
        return self.reactor.NEVER

    def _send(self, eventtime):
        try:
            self.senders = [s for s in self.senders if s.poll() is None]
            self.senders.append(self.popen(
                ['sh', SEND, 'Print error', '%s\n%s' % (self.name, self.reason or 'The printer gave no reason.'),
                 '--prio', '4', '--attach', SNAPSHOT],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except Exception:
            logging.exception('q2_error_notify: the message could not be sent')
        return self.reactor.NEVER


def load_config(config):
    return Q2ErrorNotify(config)
