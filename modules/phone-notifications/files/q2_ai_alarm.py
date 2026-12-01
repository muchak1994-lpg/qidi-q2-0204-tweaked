# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: remember for a short time that the AI has just raised an alarm.
#
# QIDI's AI program stores "foreign=N status=1" (or noodle=) in qdc_ai_error_code and overwrites it with "status=0" when
# it ends its check, 1-2 s later (printer, 01.12.2026). The window on the screen stays, but the notification macro looks
# only every 15 s. This object looks 4 times a second and tells the macro: printer.q2_ai_alarm.recent = "foreign",
# "noodle" or "". It only reads; it changes nothing on the printer.

PERIOD = 0.25   # seconds between two looks
KEEP = 30.0     # seconds an alarm counts as recent: longer than the 15 s tick of the notifications plus the pause


class Q2AiAlarm:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.seen = None        # the stored text at the last look; None until the first one
        self.kind = ''
        self.until = 0.0
        self.printer.register_event_handler('klippy:ready', self._start)

    def _start(self):
        self.reactor.register_timer(self._look, self.reactor.monotonic() + PERIOD)

    def _look(self, eventtime):
        saved = self.printer.lookup_object('save_variables', None)
        text = str(getattr(saved, 'qdc_ai_error_code', '') or '')
        if text != self.seen:
            # What is already stored at the start was not raised now.
            words = text.replace("'", ' ').replace('"', ' ').split()
            if self.seen is not None and 'status=1' in words:
                for kind in ('foreign', 'noodle'):
                    if words[0].startswith(kind + '='):
                        self.kind, self.until = kind, eventtime + KEEP
            self.seen = text
        return eventtime + PERIOD

    def get_status(self, eventtime):
        return {'recent': self.kind if eventtime < self.until else ''}


def load_config(config):
    return Q2AiAlarm(config)
