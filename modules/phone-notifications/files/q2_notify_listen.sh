#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# Q2 tweaked - phone notifications: listen on the command channel and act on the buttons of the messages.
#
# Reads the ntfy command channel ($NTFY_SERVER/$CMD_TOPIC/raw, one message body per line) and understands exactly four
# commands; everything else is ignored:
#   resume            resume the print   (only while the print is paused)
#   cancel            cancel the print   (only while the print is paused)
#   video <name>      send the timelapse of that print (q2_notify_video.sh runs in the background)
#   photo             send the camera picture now (any state; only reads the camera and the name of the print file)
# resume/cancel go to Moonraker on this printer (127.0.0.1); the state is read first, so a command delivered twice (the
# listener reconnects) does nothing the second time.
# While the window of an AI alarm (foreign object, spaghetti) is on the printer's screen, Resume/Cancel press ITS button
# ("Continue Printing" / "Stop Printing") through the optional module printer-screen (touch service on 127.0.0.1:8082), so the
# screen does exactly what a finger would do and the window closes by itself. The service is armed for those few seconds only.
# If the touch service is missing, the screen stays dark, or the print is still paused a few seconds later, the plain
# Moonraker call is made as before. A video name may not contain / \ ; | & $ ` ' " < > * ? ~ ! # and
# may not start with - or . : it is passed to q2_notify_video.sh as ONE argument and never reaches a shell.
# If the connection drops the listener connects again after 10 s. Does nothing when the notifications are off.

CONF="${Q2_NOTIFY_CONF:-/home/qidi/printer_data/config/q2_notify.conf}"
CURL="${Q2_NOTIFY_CURL:-curl}"
VIDEO="${Q2_NOTIFY_VIDEO:-sh /home/qidi/q2-notify/q2_notify_video.sh}"
SEND="${Q2_NOTIFY_SEND:-sh /home/qidi/q2-notify/q2_notify_send.sh}"
SNAPSHOT="${Q2_NOTIFY_SNAPSHOT:-http://127.0.0.1/webcam/?action=snapshot}"
MOONRAKER="${Q2_NOTIFY_MOONRAKER:-http://127.0.0.1:7125}"
TOUCH="${Q2_NOTIFY_TOUCH:-http://127.0.0.1:8082}"
STEP="${Q2_NOTIFY_STEP:-1}"            # seconds between the checks after a tap (the tests use 0)
WAIT_TRIES="${Q2_NOTIFY_WAIT_TRIES:-6}"
RETRY="${Q2_NOTIFY_RETRY:-10}"
LOOPS="${Q2_NOTIFY_LOOPS:-0}"          # 0 = for ever (a number is for the tests)

ENABLED=0
NTFY_SERVER=""
CMD_TOPIC=""
[ -r "$CONF" ] || exit 0
while IFS='=' read -r key value; do
    value=$(printf '%s' "$value" | tr -d '\r')
    case "$key" in
        ENABLED) ENABLED=$value ;;
        NTFY_SERVER) NTFY_SERVER=${value%/} ;;
        CMD_TOPIC) CMD_TOPIC=$value ;;
    esac
done < "$CONF"
[ "$ENABLED" = "1" ] && [ -n "$NTFY_SERVER" ] && [ -n "$CMD_TOPIC" ] || exit 0

print_state() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=state" 2>/dev/null \
        | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' | head -n 1
}

# True only when THIS pause was announced as an AI alarm (the notification macro knows why) AND the stored alarm is still
# active (status=1). An old alarm stays in the variables with status=0; the screen then shows something else and must not
# be touched.
alarm_window() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?gcode_macro%20_TWEAKED_NOTIFY=ai_pause" 2>/dev/null \
        | grep -qE '"ai_pause": *1([^0-9]|$)' || return 1
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?save_variables=variables" 2>/dev/null \
        | grep -qE '"qdc_ai_error_code": *"(foreign|noodle)=[0-9]+ status=1[ "]'
}

# Whether the backlight is on.
screen_active() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?gcode_macro%20SMART_STATUS=ui_screen_active" 2>/dev/null \
        | sed -n 's/.*"ui_screen_active": *\([0-9]\).*/\1/p' | head -n 1
}

touch_post() {      # action, JSON body
    $CURL -sf --max-time 5 -X POST -H "X-Q2-Touch: 1" -H "Content-Type: application/json" -d "$2" "$TOUCH/?action=$1" >/dev/null 2>&1
}

# A known state other than paused; no answer from Moonraker proves nothing.
gone() {
    case "$(print_state)" in
        printing|cancelled|standby|complete) return 0 ;;
    esac
    return 1
}

# Waits until the print is no longer paused (the screen sent its own command); true when it is no longer paused.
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

# Presses the button of the alarm window: $1 resume|cancel. "Continue Printing" is at 320,200 and "Stop Printing" at 160,200 of
# the 480x272 screen (the picture of the screen program, 30.11.2026). A dark screen only wakes at the first touch: that touch is
# made at the button too (an awake screen acts on it), then the screen is waited for and the button is pressed again if needed.
press_alarm_button() {
    case "$1" in
        resume) fx=0.6667 ;;
        *) fx=0.3333 ;;
    esac
    body="{\"x\": $fx, \"y\": 0.7353}"
    was=$(screen_active)       # asleep or awake BEFORE the first touch
    touch_post arm '{}' || return 1
    touch_post tap "$body" || { touch_post disarm '{}'; return 1; }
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
    [ "$ok" = "1" ]
}

print_file() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=filename" 2>/dev/null \
        | sed -n 's/.*"filename": *"\([^"]*\)".*/\1/p' | head -n 1
}

handle() {
    line=$(printf '%s' "$1" | tr -d '\r')
    case "$line" in
        resume|cancel)
            [ "$(print_state)" = "paused" ] || return 0
            alarm_window && press_alarm_button "$line" && return 0
            [ "$(print_state)" = "paused" ] && $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/print/$line" >/dev/null 2>&1
            ;;
        photo)
            name=$(print_file)
            [ -n "$name" ] || name="No print file loaded"
            $SEND "Camera" "$name" --prio 3 --attach "$SNAPSHOT" --action "Get another photo=photo" >/dev/null 2>&1 &
            ;;
        "video "*)
            name=${line#video }
            case "$name" in
                ""|-*|.*|*/*|*\\*|*\;*|*\|*|*\&*|*\$*|*\`*|*\'*|*\"*|*\<*|*\>*|*\**|*\?*|*\~*|*\!*|*\#*) return 0 ;;
            esac
            $VIDEO "$name" >/dev/null 2>&1 &
            ;;
    esac
    return 0
}

n=0
while :; do
    $CURL -sN "$NTFY_SERVER/$CMD_TOPIC/raw" 2>/dev/null | while IFS= read -r line; do
        handle "$line"
    done
    n=$((n + 1))
    [ "$LOOPS" -gt 0 ] && [ "$n" -ge "$LOOPS" ] && break
    sleep "$RETRY"
done
exit 0
