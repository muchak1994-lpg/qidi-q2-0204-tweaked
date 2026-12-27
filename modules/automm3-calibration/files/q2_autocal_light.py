# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
"""The case light after an Automm3 calibration.

The test takes about 12 minutes, usually with the screen asleep, so nothing would put a lit lamp out. When
QIDI_AUTO_CALIBRATE_BED is over - finished or stopped by an error - _TWEAKED_AUTOCAL_LAMP marks the screen awake without
backlight, it sleeps again after its sleep time and QIDI's own rule puts the lamp out.

A Klipper add-on and not a gcode_macro wrapper: a macro of that name would become a button in Fluidd, and one tap would
start the test with its default temperature. The author's code is not changed; its command handler is only called.
"""
import logging

COMMAND = "QIDI_AUTO_CALIBRATE_BED"


class AutocalLight:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.run_test = None
        self.printer.register_event_handler("klippy:connect", self._wrap)

    def _wrap(self):
        desc = self.gcode.gcode_help.get(COMMAND)
        self.run_test = self.gcode.register_command(COMMAND, None)
        if self.run_test is not None:
            self.gcode.register_command(COMMAND, self.cmd, desc=desc)

    def cmd(self, gcmd):
        try:
            return self.run_test(gcmd)
        finally:
            if gcmd.get("DRY", "0").strip() == "0" and not self.printer.is_shutdown():
                try:
                    self.gcode.run_script_from_command("_TWEAKED_AUTOCAL_LAMP")
                except Exception:
                    logging.exception("q2_autocal_light: the lamp was left as it is")


def load_config(config):
    return AutocalLight(config)
