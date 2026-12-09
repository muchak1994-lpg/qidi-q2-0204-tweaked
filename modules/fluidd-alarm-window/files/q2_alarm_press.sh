#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Q2 tweaked, module fluidd-alarm-window: answers the AI alarm window on the printer's screen for a click in Fluidd.
#   q2_alarm_press.sh resume|cancel
# The same three steps as the phone buttons (q2_notify_listen.sh):
#   1. TWEAKED_ALARM_TAP: the screen program presses "Continue Printing" / "Stop Printing" itself; a dark screen stays dark.
#   2. No answer within a few seconds: a touch through the module printer-screen-touch (127.0.0.1:8082, the same places);
#      a dark screen wakes for it.
#   3. No touch service, or the screen does not react: the print is resumed / cancelled through Moonraker; the window on
#      the screen then stays until it is tapped.

CURL="${Q2_ALARM_CURL:-curl}"
MOONRAKER="http://127.0.0.1:7125"
TOUCH="http://127.0.0.1:8082"
STEP="${Q2_ALARM_STEP:-1}"
WAIT_TRIES="${Q2_ALARM_WAIT_TRIES:-10}"
TAP_TRIES="${Q2_ALARM_TAP_TRIES:-6}"   # seconds the screen program gets to press its own button (0: do not ask it)

case "$1" in
    resume|cancel) word=$1 ;;
    *) exit 0 ;;
esac

print_state() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=state" 2>/dev/null \
        | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' | head -n 1
}

# Whether the backlight is on.
screen_active() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?gcode_macro%20SMART_STATUS=ui_screen_active" 2>/dev/null \
        | sed -n 's/.*"ui_screen_active": *\([0-9]\).*/\1/p' | head -n 1
}

touch_post() {      # action, JSON body
    $CURL -sf --max-time 5 -X POST -H "X-Q2-Touch: 1" -H "Content-Type: application/json" -d "$2" "$TOUCH/?action=$1" >/dev/null 2>&1
}

# A known state other than paused, no answer from Moonraker proves nothing.
gone() {
    case "$(print_state)" in
        printing|cancelled|standby|complete) return 0 ;;
    esac
    return 1
}

# Waits until the print is no longer paused (the screen sent its own command).
left_pause() {
    limit="${1:-$WAIT_TRIES}"
    n=0
    while [ "$n" -lt "$limit" ]; do
        gone && return 0
        sleep "$STEP"
        n=$((n + 1))
    done
    gone
}

# Asks the screen program (module screen-spaghetti-switch) to press the button of its alarm window itself, without touch
# and without waking the screen; true when the print is no longer paused a few seconds later.
alarm_tap() {
    [ "$TAP_TRIES" -gt 0 ] || return 1
    $CURL -s --max-time 5 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_ALARM_TAP%20ACTION%3D$1" >/dev/null 2>&1 || return 1
    left_pause "$TAP_TRIES"
}

# The next waking of the screen is not a finger at the printer (1) or will not come (0): a chamber light that was switched
# off for this print then stays off. Without that module the command is unknown, no harm.
remote_tap() {
    $CURL -s --max-time 5 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_PHONE_TAP%20ON%3D$1" >/dev/null 2>&1
}

# "Continue Printing" is at 320,200 and "Stop Printing" at 160,200 of the 480x272 screen. A dark screen only wakes at the
# first touch: the screen is then waited for and the button is pressed again if needed.
press_alarm_button() {
    case "$1" in
        resume) fx=0.6667 ;;
        *) fx=0.3333 ;;
    esac
    body="{\"x\": $fx, \"y\": 0.7353}"
    was=$(screen_active)       # asleep or awake BEFORE the first touch
    [ "$was" = "0" ] && remote_tap 1
    touch_post arm '{}' || { [ "$was" = "0" ] && remote_tap 0; return 1; }
    touch_post tap "$body" || { touch_post disarm '{}'; [ "$was" = "0" ] && remote_tap 0; return 1; }
    ok=1
    if left_pause 3; then
        :
    elif [ "$was" != "0" ]; then
        # the screen was awake and the print is still paused: wait a little more, do not press twice
        left_pause || ok=0
    else
        n=0
        while [ "$n" -lt "$WAIT_TRIES" ] && [ "$(screen_active)" != "1" ]; do sleep "$STEP"; n=$((n + 1)); done
        if [ "$(screen_active)" = "1" ] && [ "$(print_state)" = "paused" ]; then
            sleep "$STEP"
            touch_post tap "$body" && left_pause || ok=0
        else
            [ "$(print_state)" = "paused" ] && ok=0
        fi
    fi
    touch_post disarm '{}'
    [ "$ok" = "1" ] && return 0
    [ "$was" = "0" ] && remote_tap 0
    return 1
}

[ "$(print_state)" = "paused" ] || exit 0
alarm_tap "$word" && exit 0
[ "$(print_state)" = "paused" ] || exit 0
press_alarm_button "$word" && exit 0
[ "$(print_state)" = "paused" ] && $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/print/$word" >/dev/null 2>&1
exit 0
