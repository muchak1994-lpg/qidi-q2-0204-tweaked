#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked, module fluidd-alarm-window: answers the AI alarm window on the printer's screen for a click in Fluidd.
#   q2_alarm_press.sh resume|cancel
# One press and nothing after it, the same as the phone buttons (q2_notify_listen.sh): the screen program presses its own
# "Continue Printing" / "Stop Printing" (TWEAKED_ALARM_TAP of the module dark-mode-light), a dark screen stays dark.
# No waiting and no second way: a resume that heats and purges leaves the print "paused" for long, and a second step
# woke the screen and pressed again (14.12.2026). If nothing happens, the click can be repeated.

CURL="${Q2_ALARM_CURL:-curl}"
MOONRAKER="http://127.0.0.1:7125"

case "$1" in
    resume|cancel) word=$1 ;;
    *) exit 0 ;;
esac

state=$($CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=state" 2>/dev/null \
    | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' | head -n 1)
[ "$state" = "paused" ] || exit 0
$CURL -s --max-time 5 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_ALARM_TAP%20ACTION%3D$word" >/dev/null 2>&1
exit 0
