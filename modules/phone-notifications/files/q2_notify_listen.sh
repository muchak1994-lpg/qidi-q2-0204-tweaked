#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# Q2 tweaked - phone notifications: listen on the command channel and act on the buttons of the messages.
#
# Reads the ntfy command channel ($NTFY_SERVER/$CMD_TOPIC/raw, one message body per line) and understands exactly these
# commands; everything else is ignored:
#   resume N          resume the print   (only while the print is paused, and is print number N)
#   cancel N          cancel the print   (only while the print is paused, and is print number N)
#   video <name>      send the timelapse of that print (q2_notify_video.sh runs in the background)
#   photo             send the camera picture now, in any state: a dark chamber is lit for it
#   photo drying      the same, asked for from a drying message
#   stop N            the "Stop print" button of the messages of print number N: only ASKS "Stop the print?" (no picture, so it
#                     comes at once; with a "Yes, stop" button), nothing is stopped
#   stop yes N        that "Yes, stop" button: cancels the print, while it runs (printing or paused) and is print number N
#   update install    the "Install" button of the new-version message: TWEAKED_UPDATE CONFIRM=YES, only when idle
#   update later      its "Not now" button: closes the update window in Fluidd, nothing else
# N is the number q2_print_start.py gives every print (printer.q2_print_start.job = the second the print started, 10 digits);
# a button of an older print says "Not stopped" / "Not done" and does nothing (the owner, 14.12.2026: the button counts only
# for the print it was sent for; 18.12.2026: the same for Resume / Cancel / Continue / Stop of a pause message). A plain
# "resume" / "cancel" (the button of a message from before this) does nothing either and says so.
# resume/cancel go to Moonraker on this printer (127.0.0.1); the state is read first, so a command delivered twice (the
# listener reconnects) does nothing the second time.
# While the window of an AI alarm (foreign object, spaghetti) is on the printer's screen, Resume/Cancel press ITS button
# once: TWEAKED_ALARM_TAP (module dark-mode-light), and the screen program presses "Continue Printing" / "Stop
# Printing" itself, so the window closes and a dark screen stays dark. Nothing after it: no touch, no second command -
# a resume that heats and purges leaves the print "paused" for long (14.12.2026). Without an answer, tap again.
# Any other pause gets the plain Moonraker call. A video name may not contain / \ ; | & $ ` ' " < > * ? ~ ! # and
# may not start with - or . : it is passed to q2_notify_video.sh as ONE argument and never reaches a shell.
# If the connection drops the listener connects again after 10 s. Does nothing when the notifications are off.

CONF="${Q2_NOTIFY_CONF:-/home/qidi/printer_data/config/q2_notify.conf}"
CURL="${Q2_NOTIFY_CURL:-curl}"
VIDEO="${Q2_NOTIFY_VIDEO:-sh /home/qidi/q2-notify/q2_notify_video.sh}"
SEND="${Q2_NOTIFY_SEND:-sh /home/qidi/q2-notify/q2_notify_send.sh}"
SNAPSHOT="${Q2_NOTIFY_SNAPSHOT:-http://127.0.0.1/webcam/?action=snapshot}"
MOONRAKER="${Q2_NOTIFY_MOONRAKER:-http://127.0.0.1:7125}"
STEP="${Q2_NOTIFY_STEP:-1}"            # seconds between the looks for the light (the tests use 0)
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

print_file() {
    $CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?print_stats=filename" 2>/dev/null \
        | sed -n 's/.*"filename": *"\([^"]*\)".*/\1/p' | head -n 1
}

print_job() {       # the number of the print that runs (or ran last): the second it started (q2_print_start.py); 0 = not known
    n=$($CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?q2_print_start=job" 2>/dev/null \
        | sed -n 's/.*"job": *\([0-9][0-9]*\).*/\1/p' | head -n 1)
    printf '%s' "${n:-0}"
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
    title=${3:-Camera}                       # the question "Stop the print?" is a message like this one, with its own button
    action=${4:-"Get another photo=$2"}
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
    $SEND "$title" "$text" --prio 3 --attach "$pic" --action "$action" >/dev/null 2>&1
    [ -n "$pic" ] && rm -f "$pic"
}

gcode() {           # one command, its spaces and = already escaped
    $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/gcode/script?script=$1" >/dev/null 2>&1
}

working() {         # true while the printer heats (also a Box heater; Moonraker leaves out a Box that is not there), moves, runs a file or dries filament, or Moonraker does not say
    out=$($CURL -s --max-time 5 "$MOONRAKER/printer/objects/query?extruder=target&heater_bed=target&heater_generic%20chamber=target&heater_generic%20heater_box1=target&heater_generic%20heater_box2=target&heater_generic%20heater_box3=target&heater_generic%20heater_box4=target&idle_timeout=state&virtual_sdcard=is_active&multi_color_controller=drying&manual_probe=is_active&bed_screws=is_active" 2>/dev/null)
    [ -n "$out" ] || return 0
    printf '%s' "$out" | grep -qE '"target": *[1-9]|"state": *"Printing"|"is_active": *true|"dry_state": *1'
}

shoot() {           # in the background; a second tap while a picture is being taken is not needed
    mkdir "$LOCK" 2>/dev/null || return 0
    take_photo "$1" "$2" "$3" "$4" >/dev/null 2>&1 &
}

# $1 ask or yes, $2 the number of the print the button was sent for. Nothing is stopped for another print or for none.
stop_print() {
    state=$(print_state)
    case "$state" in
        printing|paused) ;;
        *) $SEND "Not stopped" "The print is not running." --prio 3 >/dev/null 2>&1; return 0 ;;
    esac
    if [ "$(print_job)" != "$2" ]; then
        $SEND "Not stopped" "That button belongs to another print." --prio 3 >/dev/null 2>&1
        return 0
    fi
    if [ "$1" = "ask" ]; then
        name=$(print_file)
        [ -n "$name" ] || name="the print"
        # No picture on purpose (owner 18.12): the question must come at once, never wait for a picture that is being taken.
        $SEND "Stop the print?" "$name
Stop it for good?" --prio 3 --action "Yes, stop=stop yes $2" >/dev/null 2>&1
    elif [ "$state" = "paused" ] && alarm_window; then
        gcode "TWEAKED_ALARM_TAP%20ACTION%3Dcancel"          # the window of an AI alarm: its own button, as above
    else
        $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/print/cancel" >/dev/null 2>&1
    fi
}

handle() {
    line=$(printf '%s' "$1" | tr -d '\r')
    case "$line" in
        resume|cancel|"resume "*|"cancel "*)
            word=${line%% *}
            num=""
            case "$line" in *" "*) num=${line#* } ;; esac
            case "$num" in 0*|*[!0-9]*) return 0 ;; esac       # empty = the button of an older message, handled below
            [ "${#num}" -le 12 ] || return 0
            [ "$(print_state)" = "paused" ] || return 0
            if [ -z "$num" ]; then
                $SEND "Not done" "That button belongs to an older message. Use the buttons of the newest one." --prio 3 >/dev/null 2>&1
                return 0
            fi
            if [ "$(print_job)" != "$num" ]; then
                $SEND "Not done" "That button belongs to another print." --prio 3 >/dev/null 2>&1
                return 0
            fi
            if alarm_window; then
                gcode "TWEAKED_ALARM_TAP%20ACTION%3D$word"
                return 0
            fi
            [ "$(print_state)" = "paused" ] && $CURL -s --max-time 10 -X POST "$MOONRAKER/printer/print/$word" >/dev/null 2>&1
            ;;
        photo)
            name=$(print_file)
            [ -n "$name" ] || name="No print file loaded"
            shoot "$name" photo
            ;;
        "photo drying")
            shoot "Filament drying" "photo drying"
            ;;
        "stop "*)
            rest=${line#stop }
            case "$rest" in
                "yes "*) word=yes; num=${rest#yes } ;;
                *) word=ask; num=$rest ;;
            esac
            case "$num" in ""|0*|*[!0-9]*) return 0 ;; esac
            [ "${#num}" -le 12 ] || return 0
            stop_print "$word" "$num"
            ;;
        "update install")    # the updater itself sends how it ended
            case "$(print_state)" in
                standby|complete|cancelled) busy=0; working && busy=1 ;;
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
