# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked, module fluidd-alarm-window: a window in Fluidd for a print the AI has paused.
#
# QIDI shows its alarm window only on the printer's screen. This object opens the same choice in Fluidd, "Stop Printing" /
# "Continue Printing", when a print is paused shortly after the AI raised an alarm. A click presses that button on the
# printer's screen (q2_alarm_press.sh), so the window there is closed too. Nothing is ever answered without a click. The
# window stays until the print leaves the pause - by this click (a resume heats and purges first) or by an answer
# somewhere else (screen, phone). After the click its text says "... sent" with one button to send it again.
#
# The AI stores "foreign=N status=1" (or noodle=) in qdc_ai_error_code for a moment only and overwrites it with
# "status=0" within seconds (printer, 01.12.2026), so it is looked at 4 times a second.

import os
import subprocess

PERIOD = 0.25   # seconds between two looks
KEEP = 15.0     # seconds after an alarm in which a pause belongs to it (the screen pauses 1-2 s after it)
TITLES = {'foreign': 'foreign object', 'noodle': 'spaghetti'}
WORDS = {'CONTINUE': 'resume', 'STOP': 'cancel'}
PRESS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'q2_alarm_press.sh')


class Q2AlarmWindow:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.gcode = self.printer.lookup_object('gcode')
        self.popen = subprocess.Popen
        self.seen = None        # the stored text at the last look, None until the first one
        self.kind = ''          # the alarm waiting for a pause
        self.until = 0.0
        self.shown = False      # our window is open in Fluidd
        self.child = None
        self.printer.register_event_handler('klippy:ready', self._start)
        self.gcode.register_command('TWEAKED_ALARM_ANSWER', self.cmd_answer,
                                    desc='Answer the AI alarm window of Fluidd (ACTION=CONTINUE or STOP)')

    def _start(self):
        self.reactor.register_timer(self._look, self.reactor.monotonic() + PERIOD)

    def _paused(self, eventtime):
        stats = self.printer.lookup_object('print_stats', None)
        return stats is not None and stats.get_status(eventtime).get('state') == 'paused'

    def _say(self, action):
        self.gcode.respond_raw('// action:' + action)

    def _close(self):
        if self.shown:
            self._say('prompt_end')
        self.shown, self.kind = False, ''

    def _open(self):
        self._say('prompt_begin AI alarm: %s' % TITLES[self.kind])
        self._say('prompt_text The print is paused. Look at the camera, then choose.')
        self._say('prompt_footer_button Stop Printing|TWEAKED_ALARM_ANSWER ACTION=STOP|error')
        self._say('prompt_footer_button Continue Printing|TWEAKED_ALARM_ANSWER ACTION=CONTINUE|primary')
        self._say('prompt_show')
        self.shown = True

    def _sent(self, action):
        # A resume heats and purges before the print leaves the pause: say that the click went through.
        label = 'Continue' if action == 'CONTINUE' else 'Stop'
        self._say('prompt_end')
        self._say('prompt_begin %s sent' % label)
        self._say('prompt_text %s sent. The printer is getting ready - this window closes by itself. '
                  'If nothing happens, answer on the printer\'s screen.' % label)
        self._say('prompt_footer_button Send again|TWEAKED_ALARM_ANSWER ACTION=%s|secondary' % action)
        self._say('prompt_show')

    def _look(self, eventtime):
        saved = self.printer.lookup_object('save_variables', None)
        text = str(getattr(saved, 'qdc_ai_error_code', '') or '')
        if text != self.seen:
            # What is already stored at the start was not raised now.
            words = text.replace("'", ' ').replace('"', ' ').split()
            if self.seen is not None and 'status=1' in words:
                for kind in TITLES:
                    if words[0].startswith(kind + '='):
                        self.kind, self.until = kind, eventtime + KEEP
            self.seen = text
        if self.child is not None and self.child.poll() is not None:
            self.child = None   # the finished script is collected, no zombie stays behind
        paused = self._paused(eventtime)
        if self.shown:
            if not paused:
                self._close()
        elif self.kind:
            if eventtime >= self.until:
                self.kind = ''
            elif paused:
                self._open()
        return eventtime + PERIOD

    def cmd_answer(self, gcmd):
        word = WORDS.get(str(gcmd.get('ACTION', '')).upper())
        if word is None:
            gcmd.respond_info('TWEAKED_ALARM_ANSWER: ACTION must be CONTINUE or STOP. Nothing was done')
            return
        if not self.shown or not self._paused(self.reactor.monotonic()):
            self._close()
            gcmd.respond_info('No AI alarm is waiting for an answer. Nothing was done')
            return
        if self.child is not None and self.child.poll() is None:
            return              # the press of the last click is still on its way
        self._sent(str(gcmd.get('ACTION')).upper())
        # In the background: the script waits for the screen and must not hold up Klipper.
        self.child = self.popen(['sh', PRESS, word], close_fds=True, start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_config(config):
    return Q2AlarmWindow(config)
