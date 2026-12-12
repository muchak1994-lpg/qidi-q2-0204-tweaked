# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""Q2 tweaked - the chamber light and the spaghetti detection of one print.

Mixed into QIDI's caselight class (klippy/extras/smart_output_pin.py), which only calls the q2_* methods.

What is switched during a print (screen, Fluidd, the print file) holds until that print is over; no saved setting changes.

- Light off: the spaghetti detection is off for this print too, and it stays dark. Light on: the detection comes back,
  unless it was switched off by itself. A light switched on in a print stays lit with a sleeping screen.
- The detection switch (printer.q2_spaghetti, TWEAKED_SPAGHETTI VALUE=0|1) off leaves the light alone; on lights it.
- A sleeping screen in a print: lit while the detection (as saved) or the timelapse needs it, or the light was switched on.
  The plate check keeps it lit only while it runs.
- The plate check looks with the chamber lit, also a switched-off one: it borrows the light and gives it back.
- A touch of the sleeping screen looks into a switched-off chamber until the screen sleeps again.
- A resume leaves a switched-off light alone. Otherwise it lights, but not for nobody: screen asleep and nothing that
  would keep the light.
- Every end of a print shows the chamber. A screen that never sleeps does not keep a switched-off light on for more
  than LIMIT seconds, after a pause or after the end.
- Light mode "Manual": the screen has no say, the button rules. A print with the detection on is lit (the models need the
  light), otherwise it leaves the lamp alone; a resume lights only with the detection on; what is switched during a print
  holds for that print, and afterwards the lamp is as it was before it.
- The detection saved on or off (settings page) counts at once, also during a print; in "Manual" switching it on during a
  print lights the chamber, switching it off hands the lamp back as before the print (not after a click on the light).
- The phone's tap on an AI alarm window wakes the screen: after TWEAKED_PHONE_TAP that waking lights nothing that was
  switched off.
- TWEAKED_ALARM_TAP ACTION=resume|cancel (the phone's Continue / Stop of an AI alarm): while the print is paused, the field
  printer.q2_spaghetti.tap gets a new number. The screen program (module screen-spaghetti-switch) presses the button of its
  alarm window when it sees a new number, without waking the screen. Nothing else reads the field.

The detection is off for the AI service because it sees grey frames only (q2_ai_off, read by q2_dark_marker).
"""
import logging
import time

LIMIT = 480.             # s: what the screen stays lit after a touch (measured: about 8 minutes)
PRINT = ('printing', 'paused')


class Q2Spaghetti:
    """printer.q2_spaghetti - the detection switch of the running print, for the screen and Fluidd. Outside a print it
    cannot be used and shows the saved setting."""

    def __init__(self, caselight):
        self.caselight = caselight

    def get_status(self, eventtime):
        try:
            saved = bool(self.caselight._q2_saved('enable_noodle_detection'))
            return {'available': int(saved and self.caselight._q2_in_print()),
                    'on': int(saved and not self.caselight.q2_ai_off),
                    'n': self.caselight.q2_uses,
                    'tap': self.caselight.q2_tap}
        except Exception:
            return {'available': 0, 'on': 0, 'n': 0}        # no 'tap': the screen must not see a number that is not there


class Q2PrintLight:
    def q2_init(self):
        self.q2_screen = None           # the last report of the screen: awake or not
        self.q2_manual = False          # light mode "Manual"
        self.q2_timelapse = 1           # as the screen said last; unknown counts as on
        self.q2_timer = None
        self.q2_uses = 0                # uses of the detection switch, also refused ones: the switches draw anew
        self.q2_tap = 0                 # the phone's answer to an alarm window: seq * 4 + 1 (Continue) or + 2 (Stop)
        self._q2_forget()
        self.printer.add_object('q2_spaghetti', Q2Spaghetti(self))
        self.gcode.register_command('TWEAKED_SPAGHETTI', self._q2_cmd_spaghetti,
                                    desc="Spaghetti detection of the running print: VALUE=0 or 1")
        self.gcode.register_command('TWEAKED_ALARM_TAP', self._q2_cmd_alarm_tap,
                                    desc="The phone presses Continue or Stop of the AI alarm window: ACTION=resume or cancel")
        self.gcode.register_command('TWEAKED_PHONE_TAP', self._q2_cmd_phone_tap,
                                    desc="The next waking of the screen is the phone's tap, not a look inside: ON=0 or 1")

    def _q2_forget(self):
        self.q2_lamp_off = False        # switched off during this print
        self.q2_lamp_on = False         # switched on during this print
        self.q2_by_button = False       # the light button was the last to choose the lamp in this print
        self.q2_user_ai_off = False     # the detection switched off by itself during this print
        self.q2_said = set()
        self.q2_before = None           # "Manual": the lamp before this print (0./1.), to give back at its end
        self.q2_check_lamp = None       # "Manual": the lamp before the plate check, not yet given back
        self.q2_borrowed = False        # the plate check looks into a switched-off chamber
        self.q2_looking = False         # woken by a touch: a look into a switched-off chamber
        self.q2_phone_tap = False       # the next waking of the screen comes from the phone

    @property
    def q2_ai_off(self):
        try:
            return bool(self.q2_lamp_off or self.q2_user_ai_off) and self._q2_in_print()
        except Exception:
            return False

    def q2_hook_set_pin(self):
        key, values = self.gcode.mux_commands['SET_PIN']
        self.q2_orig_set_pin = values[self.short_name]
        values[self.short_name] = self._q2_cmd_set_pin
        self.q2_orig_save = self.gcode.register_command('SAVE_VARIABLE', None)
        if self.q2_orig_save is not None:
            self.gcode.register_command('SAVE_VARIABLE', self._q2_cmd_save, desc="Save arbitrary variables to disk")

    # -- the saved detection setting ------------------------------------------
    def _q2_cmd_save(self, gcmd):
        self.q2_orig_save(gcmd)
        try:
            if gcmd.get('VARIABLE') == 'enable_noodle_detection':
                self._q2_detection_saved()
        except Exception:
            logging.exception("q2_print_light: SAVE_VARIABLE hook")

    def _q2_detection_saved(self):
        # QIDI's AI service follows the saved setting at once, Klipper's record of it was read only at its start: a report
        # of a detection switched on since then was dropped.
        saved = self._q2_saved('enable_noodle_detection')
        ai = self.printer.lookup_object('ai_func_manager', None)
        if ai is not None:
            for cfg in ai.ai_configs.values():
                if cfg.get('save_key') == 'enable_noodle_detection':
                    cfg['enabled'] = saved
        if not (self.q2_manual and self._q2_in_print()):
            return
        if saved:
            self._q2_light_for_detection()
        else:
            self._q2_lamp_back()

    def _q2_lamp_back(self):
        # "Manual", the detection switched off in the settings: the lamp it needed goes back to what it was.
        if self.q2_by_button or self.q2_before is None:
            return
        if self.q2_check_lamp is not None:
            self.q2_check_lamp = self.q2_before             # the plate check still looks: its end gives this back
            return
        self.is_active = bool(self.q2_before)
        photo = self.printer.lookup_object('q2_photo_light', None)
        if self.q2_before or getattr(photo, 'held', None) is None:     # a picture that holds the lamp gives it back
            self._q2_take_from_picture()
            self._q2_lamp(self.q2_before)

    # -- the light button -----------------------------------------------------
    def _q2_cmd_set_pin(self, gcmd):
        self.q2_orig_set_pin(gcmd)
        try:
            self._q2_switched(gcmd.get_float('VALUE', 0.) > 0.)
        except Exception:
            logging.exception("q2_print_light: SET_PIN hook")

    def _q2_switched(self, on):
        self._q2_drop_timer()
        self._q2_take_from_picture()
        self.q2_phone_tap = self.q2_borrowed = False        # the button has the last word, also over the plate check
        self.q2_check_lamp = None
        if not self._q2_in_print():
            self.q2_lamp_off = False
            return
        self.q2_by_button = True
        if on:
            if self.q2_lamp_off and self.q2_user_ai_off:
                self._q2_say('stays', "Light on. Spaghetti detection stays off for this print.")
            self.q2_lamp_off, self.q2_lamp_on = False, True
            return
        self.q2_lamp_on = False
        if self.q2_lamp_off:
            return
        self.q2_lamp_off = True
        self.is_active = False
        if self._q2_saved('enable_noodle_detection'):
            self._q2_say('off', "Light off for this print: spaghetti detection is off too.")
        else:
            self._q2_say('off', "Light off for this print.")
        if self._q2_checking():
            self._q2_say('check', "The plate check cannot see in the dark.")

    # -- the detection switch -------------------------------------------------
    def _q2_cmd_spaghetti(self, gcmd):
        value = gcmd.get_int('VALUE', minval=0, maxval=1)
        self.q2_uses += 1
        try:
            if not self._q2_in_print():
                self.gcode.respond_info("Spaghetti detection can only be switched during a print.")
            elif not self._q2_saved('enable_noodle_detection'):
                self.gcode.respond_info("Spaghetti detection is switched off in the printer settings.")
            elif value:
                self._q2_take_from_picture()
                self.q2_user_ai_off = False
                if self.q2_lamp_off:
                    self.q2_by_button = False       # a dark chamber lit for the detection, not by the light button
                self.q2_lamp_off, self.q2_lamp_on = False, True
                self._q2_drop_timer()
                self.is_active = True
                self._q2_lamp(1)
                self.gcode.respond_info("Spaghetti detection on, chamber light on.")
            else:
                self.q2_user_ai_off = True
                if self.q2_lamp_off:
                    self.gcode.respond_info("Spaghetti detection off for this print.")
                else:
                    self.gcode.respond_info("Spaghetti detection off for this print. The chamber light stays on - "
                                            "switch it off separately.")
        except Exception:
            logging.exception("q2_print_light: TWEAKED_SPAGHETTI")

    def _q2_cmd_alarm_tap(self, gcmd):
        # One new number in printer.q2_spaghetti.tap per request; the screen presses its button once when it sees a number it
        # has not seen (the first one it sees after its own start is only remembered). Time makes the number grow also over
        # a restart of Klipper. A request without a pause means nothing and is dropped here.
        action = gcmd.get('ACTION').lower()
        if action not in ('resume', 'cancel'):
            raise gcmd.error("ACTION must be resume or cancel")
        if self._q2_state() != 'paused':
            self.gcode.respond_info("The print is not paused: nothing sent to the screen.")
            return
        self.q2_tap = max(self.q2_tap // 4 + 1, int(time.time())) * 4 + (1 if action == 'resume' else 2)

    def _q2_cmd_phone_tap(self, gcmd):
        # The phone answers an AI alarm by touching the alarm window (q2_notify_listen.sh). One mark, no time window: the
        # screen's report waits in the G-code queue. At an awake screen no report follows, so nothing is marked.
        value = gcmd.get_int('ON', 1, minval=0, maxval=1)
        self.q2_phone_tap = bool(value) and self.q2_screen is not True

    # -- called from QIDI's caselight class -----------------------------------
    def q2_ui(self, event_data):
        """The screen said whether it is awake. True: handled here, QIDI's own light rules must not run."""
        awake = event_data.get('screen', 1) == 1
        was, self.q2_screen = self.q2_screen, awake
        self.q2_manual = event_data.get('mode', 1) == 0
        self.q2_timelapse = event_data.get('timelapse', 1)
        by_phone, self.q2_phone_tap = self.q2_phone_tap, False      # this report uses the mark up
        if not awake:
            self._q2_drop_timer()
        if self.q2_manual:
            return False
        if self.q2_lamp_off:
            self.is_active = False
            if not awake:
                self.q2_looking = False
                if not self.q2_borrowed:
                    self._q2_lamp(0)
            elif was is False and not by_phone and self._q2_in_print():
                self.q2_looking = True
                self._q2_lamp(1)                    # the sleeping screen was touched (or woken): a look inside
            return True
        if awake or not self.is_enabled or self._q2_state() != 'printing':
            return False
        self.is_active = self._q2_stays_lit()
        self._q2_lamp(1 if self.is_active else 0)
        return True

    def q2_stats(self, old_status, new_status):
        """The print changed state. True: QIDI's own light rules must not run."""
        if new_status == 'printing' and old_status not in PRINT:
            self._q2_drop_timer()
            self._q2_forget()
            self.q2_before = self._q2_lamp_now()
            if not self.q2_manual:
                return False
            self._q2_light_for_detection()
            return True
        if old_status in PRINT and new_status not in PRINT:
            self._q2_end(new_status)
            return False
        if self.q2_manual:
            if new_status == 'printing':
                self._q2_check_over()               # a check that waited for the user is answered
                self._q2_light_for_detection()
            return True                             # "Manual": a pause touches nothing, QIDI's rules neither
        if new_status == 'paused' and self.q2_lamp_off:
            self._q2_drop_timer()
            self._q2_start_timer(self._q2_pause_over)
            return True
        if new_status == 'printing' and self.q2_resume_dark():
            if self.q2_screen is False:
                self._q2_lamp(0)
            return True                             # a look inside of an awake screen goes out with that screen
        return False

    def q2_resume_dark(self):
        """True: a resume must not light the chamber (q2_pause_light asks too)."""
        if self.q2_lamp_off:
            return True
        return self.q2_screen is False and not self.q2_manual and not self._q2_stays_lit()

    def q2_auto_light(self, dark=True):
        """The plate check starts: no switching of the user. True: the chamber was switched off, the light is only borrowed."""
        self.q2_borrowed = self.q2_lamp_off
        self.q2_check_lamp = self._q2_lamp_now() if self.q2_manual else None
        if dark:
            self._q2_lamp(1)
        return self.q2_borrowed

    def q2_after_check(self, held=False):
        """The plate check is over. held: the print waits for the user - the plate stays lit. Otherwise a borrowed light
        goes back, and with a sleeping screen the usual rule decides again."""
        borrowed, self.q2_borrowed = self.q2_borrowed, False
        if held or self._q2_state() != 'printing':
            return
        if self.q2_manual:
            self._q2_check_over()
            self._q2_light_for_detection()      # whatever was read before: the start's light may still wait behind moves
        elif self.q2_lamp_off:
            if borrowed and not self.q2_looking:
                self._q2_lamp(0)
        elif self.q2_screen is False and self.is_enabled:
            self.is_active = self._q2_stays_lit()
            self._q2_lamp(1 if self.is_active else 0)

    # -- helpers --------------------------------------------------------------
    def _q2_end(self, new_status):
        was_off, before = self.q2_lamp_off, self.q2_before
        self._q2_drop_timer()
        self._q2_forget()
        if self.q2_manual and before is not None:
            self._q2_take_from_picture()                    # its "off" must not come after this
            self._q2_lamp(before)
        if new_status == 'error':
            self.gcode.respond_info('q2_wake_screen')       # QIDI's screen wakes by itself only at the other ends
        if was_off and self.is_enabled and not self.q2_manual and self.q2_screen is not False:
            self._q2_lamp(1)                                # a sleeping screen lights it when it wakes
            self._q2_start_timer(self._q2_end_over)

    def _q2_lamp_now(self):
        """The lamp as it stands for the user: what only a picture holds is dark."""
        photo = self.printer.lookup_object('q2_photo_light', None)
        if getattr(photo, 'held', None) is not None:
            return 0.
        return 1. if self.outputpin.get_status(0.).get('value', 0.) > 0 else 0.

    def _q2_take_from_picture(self):
        photo = self.printer.lookup_object('q2_photo_light', None)
        if photo is not None:
            photo.keep()

    def _q2_check_over(self):
        lamp, self.q2_check_lamp = self.q2_check_lamp, None
        if lamp is not None:
            self._q2_lamp(lamp)

    def _q2_light_for_detection(self):
        wanted = not (self.q2_lamp_off or self.q2_user_ai_off) and self._q2_saved('enable_noodle_detection')
        if self.is_enabled and wanted:
            self._q2_take_from_picture()
            self.is_active = True
            self._q2_lamp(1)

    def _q2_state(self):
        ps = self.printer.lookup_object('print_stats', None)
        return None if ps is None else ps.state

    def _q2_in_print(self):
        return self._q2_state() in PRINT

    def _q2_saved(self, name):
        return int(self.save_variables.allVariables.get(name, 0))

    def _q2_checking(self):
        ai = self.printer.lookup_object('ai_func_manager', None)
        return getattr(ai, '_foreign_check_sd', None) is not None

    def _q2_stays_lit(self):
        return bool(self.q2_lamp_on or self.q2_timelapse == 1 or self._q2_saved('enable_noodle_detection')
                    or self._q2_checking())

    def _q2_say(self, key, text):
        if key not in self.q2_said:                         # a print file may switch at every layer
            self.q2_said.add(key)
            self.gcode.respond_info(text)

    def _q2_lamp(self, value):
        self.toolhead.register_lookahead_callback(lambda print_time: self.outputpin._set_pin(print_time, value))

    def _q2_start_timer(self, callback):
        reactor = self.printer.get_reactor()
        self.q2_timer = reactor.register_timer(callback, reactor.monotonic() + LIMIT)

    def _q2_drop_timer(self):
        if self.q2_timer is not None:
            self.printer.get_reactor().unregister_timer(self.q2_timer)
            self.q2_timer = None

    # An exception in a timer would shut Klipper down: nothing may leave these two.
    def _q2_pause_over(self, eventtime):
        try:
            if self.q2_lamp_off and self._q2_in_print():
                self._q2_lamp(0)
        except Exception:
            logging.exception("q2_print_light: the light of a pause could not be switched off")
        return self.printer.get_reactor().NEVER

    def _q2_end_over(self, eventtime):
        try:
            if not self._q2_in_print():
                self._q2_lamp(0)
        except Exception:
            logging.exception("q2_print_light: the light after a print could not be switched off")
        return self.printer.get_reactor().NEVER
