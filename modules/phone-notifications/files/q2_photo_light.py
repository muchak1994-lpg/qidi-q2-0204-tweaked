# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked - phone notifications: the chamber light of a picture. TWEAKED_PHOTO_LIGHT ON=1 lights a dark chamber,
# ON=0 puts it out again.
#
# Why not SET_PIN: that is the user's own light switch. During a print or a pause "off" counts as the user's wish for the
# rest of the print. This drives the lamp itself and changes no setting.
# A lamp that was already on is left alone. It also stays on if, meanwhile, the printer's own light logic wants it: the
# screen woke, or a print started or went on (not with the light switched off by
# hand during a print, only with the light switch on, and never in light mode "Manual").
# If ON=0 never comes, the lamp goes out after HOLD seconds. No failure here reaches a print.

import logging

HOLD = 60.
PIN = 'output_pin caselight'


class Q2PhotoLight:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.held = None        # (screen awake, printing) when the lamp was switched on here; None: not ours
        self.timer = self.reactor.register_timer(self._expired, self.reactor.NEVER)
        self.printer.lookup_object('gcode').register_command(
            'TWEAKED_PHOTO_LIGHT', self.cmd_TWEAKED_PHOTO_LIGHT,
            desc="The chamber light of a picture: ON=1 lights a dark chamber, ON=0 puts it out again")

    def cmd_TWEAKED_PHOTO_LIGHT(self, gcmd):
        if gcmd.get_int('ON', 1, minval=0, maxval=1):
            self._on()
        else:
            self._off()

    def _status(self, name, key, default):
        found = self.printer.lookup_object(name, None)
        if found is None:
            return default
        return found.get_status(self.reactor.monotonic()).get(key, default)

    def _now(self):
        return (int(self._status('gcode_macro SMART_STATUS', 'ui_screen_active', 0) or 0) == 1,
                self._status('print_stats', 'state', '') == 'printing')

    def _set(self, value):
        pin = self.printer.lookup_object(PIN, None)
        if pin is not None:
            toolhead = self.printer.lookup_object('toolhead')
            toolhead.register_lookahead_callback(lambda print_time: pin._set_pin(print_time, value))

    def _on(self):
        if self.held is None:
            if self.printer.lookup_object(PIN, None) is None or self._status(PIN, 'value', 0.) > 0:
                return
            self.held = self._now()
            self._set(1)
        self.reactor.update_timer(self.timer, self.reactor.monotonic() + HOLD)

    def _off(self):
        held, self.held = self.held, None
        self.reactor.update_timer(self.timer, self.reactor.NEVER)
        if held is not None and not self._wanted(*held):
            self._set(0)

    def light(self):
        """The same as TWEAKED_PHOTO_LIGHT ON=1, for a caller outside the G-code queue (q2_error_notify). The lamp goes out
        after HOLD seconds unless the printer wants it lit by then."""
        self._on()

    def keep(self):
        """Somebody else now wants the lamp lit (a pause or a resume, q2_pause_light): it is no longer ours to put out."""
        self.held = None
        self.reactor.update_timer(self.timer, self.reactor.NEVER)

    def _wanted(self, screen_was, printing_was):
        """Whether the printer's own light logic wants the lamp on now, because of something that happened meanwhile."""
        smart = self.printer.lookup_object('smart_output_pin caselight', None)
        if smart is None or not getattr(smart, 'is_enabled', 0) or getattr(smart, 'q2_lamp_off', False):
            return False
        if getattr(smart, 'q2_manual', False):
            return False        # light mode "Manual": nothing would put the lamp out later
        screen, printing = self._now()
        if screen and not screen_was:
            return True
        return printing and not printing_was

    def _expired(self, eventtime):
        # An exception in a timer would shut Klipper down: nothing may leave this function.
        try:
            self._off()
        except Exception:
            logging.exception('q2_photo_light: the lamp of a picture could not be switched off')
        return self.reactor.NEVER


def load_config(config):
    return Q2PhotoLight(config)
