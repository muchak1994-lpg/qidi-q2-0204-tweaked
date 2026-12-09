#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# Q2 tweaked - phone notifications: listen on the command channel and act on the buttons of the messages.
#
# Reads the ntfy command channel ($NTFY_SERVER/$CMD_TOPIC/raw, one message body per line) and understands exactly these
# commands; everything else is ignored:
#   resume            resume the print   (only while the print is paused)
#   cancel            cancel the print   (only while the print is paused)
#   video <name>      send the timelapse of that print (q2_notify_video.sh runs in the background)
#   photo             send the camera picture now, in any state: a dark chamber is lit for it
#   photo drying      the same, asked for from a drying message
#   update install    the "Install" button of the new-version message: TWEAKED_UPDATE CONFIRM=YES, not during a print
#   update later      its "Not now" button: closes the update window in Fluidd, nothing else
# resume/cancel go to Moonraker on this printer (127.0.0.1); the state is read first, so a command delivered twice (the
# listener reconnects) does nothing the second time.
# While the window of an AI alarm (foreign object, spaghetti) is on the printer's screen, Resume/Cancel press ITS button
# ("Continue Printing" / "Stop Printing"), so the screen does exactly what a finger would do and the window closes by itself:
#   1. TWEAKED_ALARM_TAP: the screen program (module screen-spaghetti-switch) presses the button itself when Klipper's
#      printer.q2_spaghetti.tap gets a new number. Nothing touches the screen, so a dark one stays dark.
#   2. If the print is still paused after TAP_TRIES seconds (an older screen program, no window): a touch through the optional
#      module printer-screen (touch service on 127.0.0.1:8082); a dark screen wakes for it. The service is armed for those few
#      seconds only.
#   3. If the touch service is missing, the screen stays dark, or the print is still paused a few seconds later, the plain
#      Moonraker call is made as before. A video name may not contain / \ ; | & $ ` ' " < > * ? ~ ! # and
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
TAP_TRIES="${Q2_NOTIFY_TAP_TRIES:-6}"     # seconds the screen program gets to press its own button (0: do not ask it)
LIGHT_WAIT="${Q2_NOTIFY_LIGHT_WAIT:-5}"   # seconds the camera gets after the light came on (as for the AI's plate check)
LIGHT_TRIES="${Q2_NOTIFY_LIGHT_TRIES:-20}" # looks, STEP apart, for the light to come on (its command may wait its turn)
TMP="${Q2_NOTIFY_TMP:-/tmp}"
LOCK="$TMP/q2_notify_photo.lock"           # one picture at a time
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
rmdir "$LOCK" 2>/dev/null    # left by a listener that was stopped in the middle of a picture

print_state() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=state" 2>/dev/null \
        | sed -n 's/.*"state": *"\([a-z]*\)".*/\1/p' | head -n 1
}

# True only when THIS pause was announced as an AI alarm (the notification macro knows why). The stored alarm text is no
# help: the AI overwrites it with "status=0" 1-2 s after the pause while its window stays on the screen (01.12.2026).
alarm_window() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?gcode_macro%20_TWEAKED_NOTIFY=ai_pause" 2>/dev/null \
        | grep -qE '"ai_pause": *1([^0-9]|$)'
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

# Asks the screen program to press the button of the alarm window itself ($1 resume|cancel); true when the print is no longer
# paused a few seconds later. A screen program without the answer, or without that window, does nothing: the caller goes on.
alarm_tap() {
    [ "$TAP_TRIES" -gt 0 ] || return 1
    $CURL -s --max-time 5 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_ALARM_TAP%20ACTION%3D$1" >/dev/null 2>&1 || return 1
    left_pause "$TAP_TRIES"
}

# Tells the printer that the next waking of its screen is the phone's tap (1) or that it will not come (0): a chamber light
# switched off for this print then stays off (q2_print_light.py). Without that module the command is unknown, no harm.
phone_tap() {
    $CURL -s --max-time 5 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_PHONE_TAP%20ON%3D$1" >/dev/null 2>&1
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
    [ "$was" = "0" ] && phone_tap 1
    touch_post arm '{}' || { [ "$was" = "0" ] && phone_tap 0; return 1; }
    touch_post tap "$body" || { touch_post disarm '{}'; [ "$was" = "0" ] && phone_tap 0; return 1; }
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
    [ "$was" = "0" ] && phone_tap 0
    return 1
}

print_file() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=filename" 2>/dev/null \
        | sed -n 's/.*"filename": *"\([^"]*\)".*/\1/p' | head -n 1
}

lamp_dark() {       # true when the chamber light is known to be off
    case "$($CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?output_pin%20caselight=value" 2>/dev/null \
        | sed -n 's/.*"value": *\([0-9.]*\).*/\1/p' | head -n 1)" in
        0|0.0) return 0 ;;
    esac
    return 1
}

# 0 or 1. Not SET_PIN: that is the user's light switch, and "off" during a print would keep the light off until its end.
photo_light() {
    $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/gcode/script?script=TWEAKED_PHOTO_LIGHT%20ON%3D$1" >/dev/null 2>&1
}

# The picture asked for from the phone, the same whenever it is asked for: a dark chamber is lit, the camera gets its time,
# the picture is taken, the light goes out again (before the upload). $1 the text under it, $2 the command of "another".
take_photo() {
    text=$1
    dark=0
    if lamp_dark; then
        dark=1
        photo_light 1
        n=0
        while [ "$n" -lt "$LIGHT_TRIES" ] && lamp_dark; do
            sleep "$STEP"
            n=$((n + 1))
        done
        if lamp_dark; then text="$text (the light did not come on)"; else sleep "$LIGHT_WAIT"; fi
    fi
    pic=$(mktemp "$TMP/q2_notify_photo.XXXXXX.jpg")
    $CURL -sS --max-time 8 -o "$pic" "$SNAPSHOT" >/dev/null 2>&1
    [ "$dark" = "1" ] && photo_light 0
    rmdir "$LOCK" 2>/dev/null
    if [ ! -s "$pic" ]; then
        rm -f "$pic"
        pic=""
        text="$text (no picture from the camera)"
    fi
    $SEND "Camera" "$text" --prio 3 --attach "$pic" --action "Get another photo=$2" >/dev/null 2>&1
    [ -n "$pic" ] && rm -f "$pic"
}

gcode() {           # one command, its spaces and = already escaped
    $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/gcode/script?script=$1" >/dev/null 2>&1
}

heating() {         # true when a heater has a target, or Moonraker does not say
    out=$($CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?extruder=target&heater_bed=target" 2>/dev/null)
    [ -n "$out" ] || return 0
    printf '%s' "$out" | grep -qE '"target": *[1-9]'
}

shoot() {           # in the background; a second tap while a picture is being taken is not needed
    mkdir "$LOCK" 2>/dev/null || return 0
    take_photo "$1" "$2" >/dev/null 2>&1 &
}

handle() {
    line=$(printf '%s' "$1" | tr -d '\r')
    case "$line" in
        resume|cancel)
            [ "$(print_state)" = "paused" ] || return 0
            if alarm_window; then
                alarm_tap "$line" && return 0
                [ "$(print_state)" = "paused" ] || return 0
                press_alarm_button "$line" && return 0
            fi
            [ "$(print_state)" = "paused" ] && $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/print/$line" >/dev/null 2>&1
            ;;
        photo)
            name=$(print_file)
            [ -n "$name" ] || name="No print file loaded"
            shoot "$name" photo
            ;;
        "photo drying")
            shoot "Filament drying" "photo drying"
            ;;
        "update install")    # the updater itself sends how it ended
            case "$(print_state)" in
                standby|complete|cancelled) busy=0; heating && busy=1 ;;
                *) busy=1 ;;
            esac
            if [ "$busy" = "1" ]; then
                $SEND "Tweaked update" "Not installed: the printer is busy. Try again when it is idle." --prio 3 >/dev/null 2>&1
            else
                gcode "TWEAKED_UPDATE%20CONFIRM%3DYES" \
                    || $SEND "Tweaked update" "Not installed: the printer did not answer." --prio 3 >/dev/null 2>&1
            fi
            ;;
        "update later")
            gcode "TWEAKED_UPDATE_LATER"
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
