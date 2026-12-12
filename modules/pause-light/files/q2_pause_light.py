# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - the light of a pause: every pause of a print wakes the printer screen and lights the chamber, also with the
# light switched off during this print; both go dark again when the screen goes to sleep. A resume lights the chamber
# before its preparation, except with the light switched off, or with the screen asleep and nothing that would keep it.
#
# Why: QIDI changes the lamp only when the screen wakes or sleeps and when a print starts or goes on. A pause did nothing:
# with the screen already asleep the lamp stayed as it was, lit all night during a print with the AI on, or dark until
# somebody touched the screen.
#
# The lamp is driven directly, never with SET_PIN: that is the user's own switch. With the light switched off for good (ENABLE_SMART_PIN) the chamber stays dark.
# Normally the screen answers the wake-up and QIDI's own logic puts the lamp out when the screen sleeps. If no report
# comes, the lamp goes out after HOLD seconds once the screen is asleep. In light mode "Manual" the screen wakes and the
# lamp is left alone. No failure here reaches a print.

import logging

HOLD = 660.       # a little longer than the screen stays awake after a touch (5-10 min)
SETTLE = 5.       # how long the camera needs after the lamp came on; the pause picture asks 'fresh'
PIN = 'output_pin caselight'
SMART = 'smart_output_pin caselight'


class Q2PauseLight:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.lit_at = None      # when the lamp was last brought from dark to lit here
        self.timer = self.reactor.register_timer(self._expired, self.reactor.NEVER)
        self.printer.register_event_handler('print_stats:printer_stats_changed', self._stats_changed)
        self.printer.register_event_handler('ui:sleep', self._screen_report)
        self.printer.lookup_object('gcode').register_command(
            'TWEAKED_PAUSE_LIGHT', self.cmd_TWEAKED_PAUSE_LIGHT,
            desc="The chamber light of a resume: RESUME=1 lights the chamber while a paused print gets ready")

    def get_status(self, eventtime):
        return {'fresh': self.lit_at is not None and self.reactor.monotonic() - self.lit_at < SETTLE}

    def _status(self, name, key, default):
        found = self.printer.lookup_object(name, None)
        if found is None:
            return default
        return found.get_status(self.reactor.monotonic()).get(key, default)

    def _light(self):
        smart = self.printer.lookup_object(SMART, None)
        pin = self.printer.lookup_object(PIN, None)
        if pin is None or smart is None or not getattr(smart, 'is_enabled', 0):
            return
        if getattr(smart, 'q2_manual', False):
            return                  # light mode "Manual": the button is the user's (and no timer of ours later)
        # A picture that lit the lamp a moment ago must not put it out again.
        photo = self.printer.lookup_object('q2_photo_light', None)
        if photo is not None:
            photo.keep()
        if not self._status(PIN, 'value', 0.) > 0:
            self.lit_at = self.reactor.monotonic()
        toolhead = self.printer.lookup_object('toolhead')
        toolhead.register_lookahead_callback(lambda print_time: pin._set_pin(print_time, 1))
        self.reactor.update_timer(self.timer, self.reactor.monotonic() + HOLD)

    def _forget(self):
        self.reactor.update_timer(self.timer, self.reactor.NEVER)

    def _stats_changed(self, old_status, new_status):
        try:
            if old_status == 'printing' and new_status == 'paused':
                self.printer.lookup_object('gcode').respond_info('q2_wake_screen')
                self._light()
            elif new_status == 'printing':
                self._forget()
        except Exception:
            logging.exception('q2_pause_light: the pause could not light the printer')

    def _screen_report(self, event_data):
        # The screen has said whether it is awake: from here on QIDI's own logic has the lamp - and in light mode "Manual"
        # (also one chosen during this pause) nobody but the user.
        try:
            self._forget()
        except Exception:
            logging.exception('q2_pause_light: screen report')

    def cmd_TWEAKED_PAUSE_LIGHT(self, gcmd):
        try:
            if not gcmd.get_int('RESUME', 0, minval=0, maxval=1):
                return
            if self._status('print_stats', 'state', '') != 'paused':
                return
            smart = self.printer.lookup_object(SMART, None)
            dark = getattr(smart, 'q2_resume_dark', None)
            if dark is not None and dark():       # switched off in this print, or nobody there who would need it
                return
            self._light()
        except Exception:
            logging.exception('q2_pause_light: the resume could not light the chamber')

    def _expired(self, eventtime):
        # An exception in a timer would shut Klipper down: nothing may leave this function.
        try:
            if self._status('print_stats', 'state', '') == 'printing':
                return self.reactor.NEVER
            if int(self._status('gcode_macro SMART_STATUS', 'ui_screen_active', 0) or 0) == 1:
                return self.reactor.monotonic() + HOLD
            pin = self.printer.lookup_object(PIN, None)
            toolhead = self.printer.lookup_object('toolhead')
            toolhead.register_lookahead_callback(lambda print_time: pin._set_pin(print_time, 0))
        except Exception:
            logging.exception('q2_pause_light: the lamp of a pause could not be switched off')
        return self.reactor.NEVER


def load_config(config):
    return Q2PauseLight(config)
