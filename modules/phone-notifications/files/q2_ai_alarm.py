# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: does a pause belong to an alarm of the AI?
#
# QIDI's AI program stores "foreign=N status=1" (or noodle=) in qdc_ai_error_code and overwrites it with "status=0" when
# it ends its check, 1-2 s later (printer, 01.12.2026). The window on the screen stays, but the notification macro looks
# only every 15 s. This object looks 4 times a second and decides, at the moment the print pauses, whether that pause is
# the alarm's: printer.q2_ai_alarm.recent = "foreign", "noodle" or "". The answer holds for the whole pause, however late
# the macro reads it, and is forgotten when the print leaves the pause: a manual pause after "Continue" is no alarm.
# It only reads; it changes nothing on the printer.

import logging

PERIOD = 0.25   # seconds between two looks
KEEP = 15.0     # seconds from the last record of an alarm to a pause that is still its own (seen: 1-2 s)


class Q2AiAlarm:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.seen = None        # the stored text at the last look; None until the first one
        self.kind = ''          # an alarm that no pause has taken
        self.until = 0.0
        self.paused = False
        self.of_pause = ''      # the alarm of the pause the print is in
        self.printer.register_event_handler('klippy:ready', self._start)
        self.printer.register_event_handler('print_stats:printer_stats_changed', self._stats_changed)

    def _start(self):
        self.reactor.register_timer(self._look, self.reactor.monotonic() + PERIOD)

    def _read(self, eventtime):
        saved = self.printer.lookup_object('save_variables', None)
        text = str(getattr(saved, 'qdc_ai_error_code', '') or '')
        if text == self.seen:
            return
        # What is already stored at the start was not raised now.
        words = text.replace("'", ' ').replace('"', ' ').split()
        if self.seen is not None and 'status=1' in words:
            for kind in ('foreign', 'noodle'):
                if words[0].startswith(kind + '='):
                    if self.paused:
                        self.of_pause = kind    # the window comes up over a pause that is already there
                    else:
                        self.kind, self.until = kind, eventtime + KEEP
        self.seen = text

    def _look(self, eventtime):
        self._read(eventtime)
        return eventtime + PERIOD

    def _stats_changed(self, old_status, new_status):
        # An exception here would reach QIDI's print_stats: nothing may leave this function.
        try:
            if new_status != 'paused':
                self.paused, self.of_pause = False, ''
            elif not self.paused:       # QIDI's note_pause also reports paused -> paused
                now = self.reactor.monotonic()
                self._read(now)         # the timer may be a quarter of a second behind
                self.of_pause = self.kind if now < self.until else ''
                self.paused, self.kind = True, ''
        except Exception:
            logging.exception('q2_ai_alarm: the pause could not be looked at')

    def get_status(self, eventtime):
        if self.paused:
            return {'recent': self.of_pause}
        return {'recent': self.kind if eventtime < self.until else ''}


def load_config(config):
    return Q2AiAlarm(config)
