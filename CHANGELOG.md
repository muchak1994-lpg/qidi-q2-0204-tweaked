# Changelog

## Unreleased
- Recovery guide corrected (`docs/RECOVERY.md`, `RECOVERY.pl.md`): **re-installing QIDI's package from USB replaces your configuration** (`printer.cfg` with its calibration, `moonraker.conf`, `crowsnest.conf`, `box.cfg`, your own files). The guide used to say nothing of QIDI's is lost. Read from the 01.01.02.04 package scripts, not tried on a printer.
- `cut-away-from-front` (new, part of every install): **after the filament cutter the head drives 35 mm away from the front wall.** It used to stand a millimetre from it, and the next homing hit that wall after a few millimetres (a loud bang); now it starts from a distance. The cutting moves are not touched. Tested on a PC (the macro lines as QIDI has them) and on the owner's printer (cut, then homing).
- `ai-fixes`, `thr-accel-check`: **two console messages no longer contain "toolhead".** The AI service of QIDI reads every console line of Klipper as text but looks in it with `key in text` (print_stats, virtual_sdcard, gcode_move, display_status, motion_report, toolhead, save_variables) and then uses the text like a dictionary: "string indices must be integers", the connection to Moonraker drops and comes back after about 5 s. Our foreign-object check wrote "the toolhead is at ..." at every start of a print, QIDI's own "[virtual_sdcard] extraction_progress" does the same. A new test (`tests/test_console_words.py`) stops any new message of ours with one of the seven words. Tested on a PC only.
- `self-update`: **the update from Fluidd is all or nothing.** When a part of a release cannot be installed from Fluidd (a module in an unknown state, a module new to every install, a change of the screen program, or a release that can only be installed with the computer), nothing is changed and it says to use the installer on the PC and what is in the way. Before, it installed the rest. A release for the computer is listed in `modules/NEEDS-PC.json` and every later release carries the list, so a printer that skipped it is still sent to the PC; `release.py make` compares the modules with the release before and stops when something no printer can do or notice by itself is not listed (a removed module or file, changed actions, changed bytes of a program, a new or changed generated file, the first own file of a module), and when the tag of the earlier release is missing. A module that is not on the printer does not stop an update, even when the configuration lines it would edit were changed by hand (a module without files of its own cannot be told apart from a damaged one and still stops it). Tested on a PC only.
- `self-update`, `update-notice`: **from 1.4.6 or older, the next release (1.5.0) is installed once with the computer.** The update from Fluidd up to 1.4.6 would have installed it only in part (68 modules, 5 left as they were; tried on a PC). The release files carry new names from 1.5.0 on: an older printer finds no update it can install, changes nothing, and its notice asks for the computer, for this and every later release. Installed from the computer once, the update from Fluidd works again. Tested on a PC only.
- `fluidd-console-filters`: **an AI code is hidden only when it says nothing was found** (`noodle=0 status=0`, `foreign=0 status=0`); a code with a finding stays in the console. The switch is now called "Hide AI codes with nothing found"; a filter that was switched off stays off. Tested on a PC; not yet on the printer.
- `dark-mode-light`: **the chamber light and the spaghetti detection of one print; the dark mode is gone.** The screen no longer asks anything when you switch the light off during a print, and its light button shows the real lamp. A light switched off during a print switches the spaghetti detection off for that print too and stays off until it is over; switched on again, the detection comes back unless it was switched off by itself. A light switched on during a print stays lit with a sleeping screen. A touch of the sleeping screen looks inside; a pause wakes and lights; a resume leaves a switched-off light alone; every print start and end shows the screen and the chamber (a screen that never sleeps keeps a switched-off light on for 8 minutes at most). The phone's tap on an AI alarm lights nothing that was switched off. No saved setting changes. Tested on a PC only.
- `screen-spaghetti-switch`: **with "Spaghetti" off for the running print the printer screen itself ignores a spaghetti report:** no warning window and no pause, also when the AI service does report (the grey pictures switched off or failing). A report that came while it was off stays ignored after switching on again, until another one arrives. The other warnings are not touched. Tested on a PC only (the screen program in a simulator); no real alarm has been seen with it.
- `dark-mode-light`, `ai-fixes`: **two fixes from a review by the 03.02 / 03.04 project's agent.** The plate check borrows a light switched off during the print and gives it back (before, it said the light was switched on and looked into the dark); after the check a sleeping screen's rule decides again (before, the lamp could stay lit for the rest of the print). Tested on a PC only.
- **A second switch, "Spaghetti"** (`dark-mode-light` in Fluidd, under the chamber light; `screen-spaghetti-switch`, new, on the screen above Lighting, with its own icon): the spaghetti detection of the running print alone. Off leaves the light, on lights it; outside a print faint, unusable and showing the saved setting; off and unusable with the detection off in the printer's settings. The screen part changes QIDI's screen program and was tested in a simulator only.
- `phone-notifications`: **a picture with the end of a print and with an error** (an error message names the file and what happened; a cancel brings none). Tested on a PC only.
- `ai-spaghetti-rearm` (new, part of every install): **a spaghetti pause is possible again after a resume, at most 3 times per print.** QIDI's screen program ignored every spaghetti report after "Continue Printing"; that one instruction is taken out, a small add-on inside the AI service counts from zero after such a resume and stops passing alarms on after the third pause that really happened (one console line), and `RESUME` clears an old report. Tested on a PC only (screen program in a simulator: second report ignored by QIDI's program, pausing again with the change; the service's own byte code under Python 3.9), not on a printer.
- `pause-light` (new): **a pause wakes the printer screen and lights the chamber, also with the light switched off**; without a touch both go dark again when the screen goes to sleep. Before, a pause did not touch the light: with the screen already asleep it stayed as it was, lit all night during a print with the AI on. **A resume lights the chamber at once**, before its preparation (except with the light switched off during this print). The light switch is not changed; with the case light switched off for good the chamber stays dark. The pause notification on the phone has a third button, "Get a photo". Tested on a PC only; waking the screen while an AI alarm window is open has not been tried.
- `phone-notifications`: **filament drying in the chamber is announced on the phone** (taken over from the 03.02 / 03.04 project): when it starts (with its end time), halfway (without sound and without a button), and when it ends (finished, or stopped before its time), the others with a "Get a photo" button. A small Klipper add-on (`q2_drying_notify.py`) reads the state of QIDI's controller; the drying of a QIDI Box is not announced. Tested on a PC; on the owner's printer a real drying on 6/7 December brought start, stopped, halfway and finished to the phone (halfway was not yet quiet then).
- `phone-notifications`: **every picture is taken the same way.** "Get a photo" (during a print, a drying or with nothing running) and the picture of a pause: a chamber light that is off is switched on, the camera gets 5 s (as for the AI's plate check), the picture is taken and the light goes out again - also with the light switched off. Before, "Get a photo" during a print did not touch the light, and the pause picture waited 2 s. The lamp is driven by a command of its own (`TWEAKED_PHOTO_LIGHT`, `q2_photo_light.py`), not by the light switch. **Fixed with it:** the pause picture used the light switch (`SET_PIN`); when the chamber was dark at a pause, switching it off again 15 s later counted as the user switching the light off for the print (found 3.12.2026 by running the printer's `smart_output_pin.py` against a pretend Klipper; not seen happening on the printer). Tested on a PC only; not installed on the printer.
- `fluidd-chart-section` (new): **the temperature chart in Fluidd is a section of its own, under Thermals, closed until its arrow is pressed.** The section is made of Fluidd's own card and chart, so it looks and folds like the others. The list of sensors stays in Thermals; a click on a sensor's name still shows or hides its line. The choice open/closed is remembered in each browser. While the dashboard layout is being arranged, or with Fluidd's "show chart" off, the section is not there. Reload an open Fluidd page once. Tested on a PC; installed on the author's printer on 3.12.2026 and checked there in a desktop and a narrow phone-sized browser view: only the arrow folds it, the arrow is the same button as on the other sections, the chart is drawn (260 px, 180 px narrow), the space between sections is Fluidd's (16 px, 8 px), a sensor's name hides and shows its line, the section stays when Thermals is folded, no warnings in the browser console. Not seen on a real phone.
- `fluidd-chart-section`: **the chart from Thermals is moved into the section** (never a second one drawn), the section comes back after a visit to another page, and neither it nor the Spaghetti switch appears with a delay or a flash (measured with a pretend printer in Chrome and Firefox by the 03.02 / 03.04 project's agent).
- `fluidd-drying-button`: **the list of filament types is readable on the dark theme** (it had black letters on the browser's dark list; seen by the owner on 3.12.2026). Tested on a PC; installed on the author's printer on 3.12.2026, where the entries are white on the card's dark colour (read from the page).
- `idle-timeout-drying`, `fluidd-drying-button`: **the chamber is lit while a drying is prepared.** The case light now comes on before the printer homes and lowers the bed for a drying (`prepare_filament_dry`), and again at the start of the drying if it is dark, only with the light's switch on. Fluidd's "Lower the bed" no longer wakes the printer screen: the screen's report that it is awake waited behind the whole preparation, so on 3.12.2026 on the author's printer the chamber lit about 50 s after the press. The screen wakes when the drying starts, as before. A light switched on by the preparation goes off again after 10 minutes if no drying runs, nothing prints and the screen sleeps. Reload an open Fluidd page once. Tested on a PC; installed on the author's printer on 3.12.2026 and seen there with a sleeping screen: the chamber lit at the press of "Lower the bed", the screen stayed dark until the drying started. The 10 minute switch-off has not been watched.
- `idle-timeout-drying`: **"turning off heaters" is said only when something was heating.** "Idle timeout: turning off heaters" (or "Pause timeout: ...") also appeared on a cold printer: seen on the author's printer on 3.12.2026, twice after a cancelled print with every heater target at 0. From reading Klipper's code: a switch of the case light counts as activity, so 5 minutes later the idle timeout runs again. Now the line is printed only when a heater has a target at that moment (nozzle, bed, chamber, or a QIDI Box heater, so also during drying). Everything else the timeout does is unchanged and still runs on a cold printer: fan off, heater targets to 0, Box heater off, motors off. Tested on a PC. Installed on the author's printer on 3.12.2026 and seen there: after 5 minutes of idle with everything cold the timeout ran and printed nothing; with the bed set to 40 C (the timeout shortened to 60 s for the test) it printed the line and switched the bed off. Not seen during a pause, nor with a Box.
- Installer: **a short window instead of the long list.** `plan` and `install` now say what changes by the module's name, in groups ("Printer screen", "Fluidd", "Camera AI", ...), marked new or changed; on a first install (more than 20 changes) only the number per group. Below: how many fixes are already up to date, what is restarted, and where the details are. File paths, commands, the module ids and QIDI's own Python warning go to the log file only (without a log file they are shown as before). While it installs: the counters and one line of restarts. Errors, warnings about files that are left alone, and questions stay on screen. Every module has a "group" and a "short" name for this. What is installed and how has not changed; the update from Fluidd writes to the printer's journal as before. Tested on a PC with a pretend printer, and on 3.12.2026 on the author's printer: the update named the 4 modules that changed (3 files), and a second run said everything is up to date. A first install has been seen only with the pretend printer.
- `start-keep-xy`: **part of every install now** (was optional; leave it out with `--skip start-keep-xy`). A print start keeps homed X and Y at two of its homings. Seen in a real print on the author's printer on 1.12.2026. A printer that does not have it gets it from the installer on the PC; the update from Fluidd only updates modules that are already installed.
- `ai-fixes`: **a sleeping printer screen wakes at a print start**, like after a touch, and goes to sleep again by itself. QIDI's screen program wakes at a touch and at the end of a print, not at its start. The print worker of Klipper now sends the console word `q2_wake_screen` for every new print file, also with the foreign-object check switched off; `screen-drying-autoshow` wakes the screen on it, and the filter "Hide screen and light status" hides the line. Without `screen-drying-autoshow` nothing wakes. Tested on a PC; installed on the author's printer on 3.12.2026 and seen there at a print start with a sleeping screen (a file with only a pause, foreign-object check, spaghetti detection and timelapse switched off): the screen and the case light came on at once. The same was then seen at a real print from OrcaSlicer, cancelled during the first homing. With the wake taken off the printer for one test the same day (check, spaghetti detection and timelapse off, same kind of print), the case light came on at the start and the screen stayed dark until the cancel. A start with the check on has not been watched yet.
- `fluidd-drying-button`: **while a drying runs, a pulsing orange icon stands in Fluidd's top bar**, left of "upload and print" (the left panel is often hidden). Pointing at it shows the time left. It is next to the emergency stop, so it is not a button: a click does nothing. The page asks the printer for the drying state every 3 s while it is visible, and at once after a command from the drying window (up to 2.12.2026's build every 10 s: the owner counted 6 s on 3.12.2026). On a narrow screen (phone) the printer's name in the top bar is hidden while the buttons would run over it; the menu button stays. Tested on a PC; installed on the author's printer on 2.12.2026, where the layout was looked at in a desktop browser (also at phone width, with a drying pretended in the browser only). Seen by the owner during a real drying on 3.12.2026; it appeared a little after the start. Not checked on a real phone.
- `maintenance-reminders`, `end-guard`: **no more red lines in Fluidd's console for notices.** The two maintenance reminders and "Print finished. The chamber heater stays on ..." still send the red line, because it opens the window on the printer screen; `fluidd-console-filters` now hides its copy and the console gets a plain line ("Tweaked maintenance: ...", "Tweaked end guard: ..."). The filter is the former "Hide update notice commands", renamed "Hide update commands and red notices", so a switch you turned off stays off and an update from Fluidd replaces the old one. Without `fluidd-console-filters` both lines show. Tested on a PC; installed on the author's printer on 2.12.2026, the notices themselves not yet seen there.
- `park-rear-right`: **no more detour to the front right corner before the filament cut.** QIDI's `CLEAR_NOZZLE` macro ends with a move to X260 after the wipe; at a print start the head then ran back along the whole front to the cutter. The move is left out: the head goes from the wipe to the front and on to the next step. The macro is also called by two commands of the screen program (`M4029`, which then waits for the nozzle at the new place, and `M4032`, which cuts right after). The change was made first in the 03.04 project (same author). The gain is the look of the start; the time saved is under a second. Tested on a PC and installed on the author's printer on 2.12.2026; the author then watched a print start there: the head goes from the wipe straight to the cut.
- Installer: **an update keeps an optional module that only patches bytes of a program.** `keep_installed` recognised optional modules by their own files or by their lines in a configuration file, so such a module would have been taken off by an update without `--with`. Now it counts as installed when all the byte patches of one of its versions are in the program on the printer. No optional module of this release is of that kind, so nothing changes on any printer today. The code comes from the 03.04 project (same author). Tested against a pretend printer, and on 2.12.2026 on the author's printer by reading only: the 9 modules of the project that patch bytes, pretended to be optional, were all recognised from the printer's own programs (screen program and AI program), none with changed bytes and none with QIDI's original bytes at the same places. The changed installer file was installed on that printer from the PC (the updater's check still answered "Tweaked is up to date"). An update with a real optional module of this kind has not happened, because there is none.

## 1.4.6 - 2026-12-02
Twelfth release. **The window about a new version no longer stays on the printer screen after an update from Fluidd.** All test files pass on Windows and in a clean Linux copy.
- `update-notice`: **after an update from Fluidd the window about the new version no longer stays on the printer screen.** It belongs to QIDI's screen program, which the update did not restart; now it does (the screen blinks for a moment and the case light comes on, as at any start of the screen program). It also works for the update from 1.4.5, whose updater restarts what the new release's modules name. That a restart of the screen program takes the window away was seen on the author's printer on 2.12.2026 (restarted by hand); the restart by the update itself was then seen on the author's printer on 2.12.2026, before this release, with a test package of this change that was signed but not published (the installed 1.4.5 updater read it from the printer's own disk, and the window on the screen was sent by hand with the notice's own message): the Install button installed it in about 40 s, restarted Klipper and the screen program, and the window was gone. After the release the whole way was seen on the author's printer on 2.12.2026: the printer announced 1.4.6 from GitHub (after a restart of the notice service), the Install button installed it in about a minute (download, 2 files, restarts of Klipper and of the screen program), and the window on the printer screen was gone.
- Seen at a real print start on the author's printer on 2.12.2026: the "Print started" phone message of `phone-notifications` (new in 1.4.3) arrived right after the print was started.

## 1.4.5 - 2026-12-02
Eleventh release. **Fewer and quieter notices about a new version, and a console that is easy to read:** a release is announced twice at most, never at night and never as a red error line; the console filters have plain names. All test files pass on Windows and in a clean Linux copy.
- `update-notice`: **no announcement between 20:00 and 7:00** by the printer's clock (screen, console, phone, Fluidd window): it waits for the morning. Looking for a release (every 12 hours) goes on, it is silent. This is about the update notice only: the print messages of `phone-notifications` come at any hour. Releases up to 1.4.4 do not have this, so the announcement of 1.4.5 itself may still arrive at night. Tested on a PC only.
- `update-notice`: **a new release is announced twice at most**, on every channel: at once, and once more about 24 hours later if it is still not installed ("Last reminder."); then silence until the next release. The Fluidd window with Install is opened twice at most per release as well (the first with the first announcement, the second when Fluidd is opened at least 10 minutes later or with the second announcement). **No red line for an update any more:** the console gets a plain line; the red "error" copy is still sent, because it is what opens the window on the printer screen, and is hidden in the console by `fluidd-console-filters`. Tested on a PC; installed on the author's printer on 2.12.2026, the new announcements not yet seen there.
- `fluidd-console-filters`: **the console filters have plain names now**, seven switches (ticked = hidden): Hide timelapse info, Hide screen and light status, Hide settings saved by the screen, Hide AI status codes, Hide phone message commands, Hide update notice commands, Hide pop-up window commands. They also hide more than before: the settings the printer screen saves again at every start, what it sends about the timelapse, the "Light sync" line, the technical lines of Fluidd windows and the red copy of the update notice. The six "Echo of ... (hidden by Tweaked)" filters of earlier releases are turned into these by the installer on the PC, and after an update with the Install button in Fluidd by `update-notice`'s service (the update itself does not run actions of modules without files; the service does it once, after the update is finished, and only when filters of an earlier release are there). Your own, rewritten and switched-off filters are respected. Only the display changes. The installer's way was seen on the author's printer on 2.12.2026 (uninstall to QIDI's files and a fresh install over the home network: the six old filters became the seven new ones, seen in Fluidd); the way after the Install button was seen on the author's printer on 2.12.2026, after the release: the Install button took it from 1.4.4 to 1.4.5 in under a minute (download from GitHub, 7 files, one Klipper restart), and 2 seconds later the six old filters were the seven new ones. The window about the new version stayed on the printer screen until the screen program was restarted (fixed in 1.4.6).
- Correction to the 1.4.4 notes below, from reading Fluidd's code: Fluidd does bring back a window that nobody closed when the page is loaded again, and closing it with the cross does send a command.

## 1.4.4 - 2026-12-02
Tenth release. **The Install window of the update from Fluidd is shown again when somebody opens Fluidd.** In 1.4.3 the window was sent only at the moment of the check (every 12 hours): whoever had no Fluidd page open at that moment never saw it, only the red console line. Now `update-notice` watches Moonraker's log, and when a web client opens Fluidd while a release waits, the window opens a few seconds later. At most twice per release (the first window says it comes back once, the second is marked "Last reminder"), never within 10 minutes of the previous one (a page that only reconnects must not use up the next window), never during a print, never when the release is installed already; a new release starts the count again. After the second window only the red console line stays, and `TWEAKED_UPDATE_CHECK` opens the window by hand. The count is of windows shown, not of windows closed: closing with the cross cannot be seen. Written test first (14 new tests), all test files pass on Windows and in a clean Linux copy. Seen on the author's printer on 2.12.2026: the 1.4.3 release from GitHub installed through the Install button (download and check about 40 s, 2 files, one Klipper restart, ready about 26 s later; the printer was idle and cold); the window itself was seen opening live in Fluidd when the page was open at the moment of the check. The new window on opening Fluidd is not seen on a printer yet.

## 1.4.3 - 2026-12-02
Ninth release, and the first one that can be installed **from Fluidd**: the `self-update` module (on by default) shows a window with an Install button when a newer signed release exists. **If your printer has release 1.0.0 to 1.3.1, it does not have the update notice yet: install this release once with the installer on your PC (`install.bat`), as before; from then on the printer offers new releases itself.** Without `self-update` (`--skip self-update`) nothing changes: the printer only announces releases.

- New optional step `--kernel ask|yes|no` (with `--kernel-image FILE`) and tool `tools/kernel.py` (status, backup, flash, set-flag, clear-flag, rollback, restore-recovery, rescue-help): puts the tweaked kernel "v6" on the printer's `recovery` partition and sets a 32-byte start flag in `misc`. You supply the image; its SHA-256 is checked before anything is written, copies of `recovery` and `misc` go to this PC first, everything written is read back, nothing is done while printing or heating, and the way back is `rollback` (SSH) or the Maskrom steps in `rescue-help`. The flag, restarts and a power cut were proven on a live 02.04 printer with an earlier PC script; the tool itself (written by the 03.04 project, wired in here) is tested only against a pretend printer, not yet on a real one. On 03.04 the U-Boot flag reader is NOT confirmed. The card `kernel-v6` has no files and is never offered by the optional-module loop.
- Installer: after an install that includes `zram-swap`, a read-only check reports whether the memory limits are really in place (zram swap active, AI service limit 240 MB; on the factory kernel it says so and skips). A problem is shown, never fixed by the installer and never a failed install.
- New module `zram-swap` (on by default, harmless on the stock kernel): **memory setup of the tweaked "v6" kernel, now automatic.**
  At every start it sets up one swap device in compressed RAM (320 MB, lz4, RAM use capped at 150 MB, priority 100; nothing is
  written to the eMMC, started twice it changes nothing) and adds `MemoryHigh=240M` for the AI service (QIDI's 200M would
  throttle it once the kernel has a memory controller; `MemoryMax` stays). A second service then **checks**, after the AI service
  is up, that the limit is really 240M, that the `oom_score_adj` of `algo_app` is what `algo-app-oom-priority` sets, and that
  zram0 is swap with the configured size, RAM cap and priority: what is safe to fix (the limit of the running service, the
  `oom_score_adj` of the running process, a missing swap, the RAM cap) it fixes, one line per problem goes to the journal
  (`journalctl -t q2-zram`) and into `/run/q2-zram.status`; no line means all in place. It never stops, restarts or kills
  anything. Based on the module of the 03.02 project (same author); size 320 MB / 150 MB because a 192 MB zram was full in a
  print on 1.12.2026. **Tested on a PC only** (scripts run on a fake `/sys`, `/proc` and `/run` with stand-ins for
  `systemctl`, `mkswap` and the like); not yet installed or seen on a printer.
- `phone-notifications`: **"Print started" now arrives as soon as the printer takes the print file**, so you know at once
  that the print was accepted. Before, the notification macro sent it only at the first layer or after two minutes of
  printing, and it cannot run at all while the start sequence (heating, bed levelling) holds the G-code queue: on
  01.12.2026 the file was started at 16:45:33 and the message came at about 16:52:40. A new small Klipper part
  (`q2_print_start.py`, read only) watches the print state and starts the sender in the background, without waiting for it.
  The message says the file name, the layer count (read from the start of the file, because the printer learns it only later;
  left out when the file does not say it) and the slicer's estimate from Moonraker with the earliest finish time:
  "estimated 55 min + preparing, done after 18:45" (left out without an estimate). One start message per print:
  none after a pause, and none when a print goes on after a power cut. A print cancelled during the plate check or the start
  sequence now gets its "Print cancelled" message ("stopped before the first layer"); before, such a print could end without
  any message. A print that has ended is also reported when the next file is already being unpacked. The 25/50/75 %
  messages are unchanged. **Tested on a PC only, not on the printer yet.**
- New module `drying-lower-no-rehome` (on by default): **"Lower the bed" of the filament drying no longer homes again when
  the printer is already homed** (screen and Fluidd call the same QIDI macro). With all axes homed the bed goes down to
  Z200 first and the head then to the rear; with any axis not homed QIDI's homing runs as before. Tried on the author's printer on 01.12.2026: after `G28`, *Lower the
  bed* went down without homing and a drying was then started normally.
- New module `screen-gcode-print-button` (on by default): **a plain `.gcode` file can be started from the printer's screen.** On the *Match filament* page the Print button was left as it was when the file has no list of used extruders (OrcaSlicer writes none into a plain `.gcode`): grey after every start of the screen program, active only after a `.3mf` was viewed (both seen on the author's printer, 01.12.2026). One instruction in the screen program now lets QIDI's own button rule run in that case too. Checked on a PC (disassembly and emulation) and then on the author's printer on 01.12.2026: Print was active for a plain `.gcode` and the print started with the Box setting off; it was stopped at the start, so no filament was used. Not tried with a Box.
- `ai-fixes`: the bed is lowered 5 mm for the foreign-object check **only once**. With Z unknown every check lowered it again, so a series of cancelled starts walked the bed towards the bottom (seen on the author's printer, 01.12.2026). The check now remembers the step counters of the Z motors after the drop and does not lower the bed while they are unchanged; any real Z movement (a homed print, a move from the screen) or a restart of Klipper makes it lower the bed again. A bed pushed by hand with the motors off is not noticed. Tried on the author's printer on 01.12.2026 (motors off, two starts without heating): the Z step counters moved by 5 mm at the first check and not at all at the second, which said the bed had already been lowered.
- `ai-fixes`: **Stop during the foreign-object check now ends like every stock Stop**: the check is cancelled and QIDI's
  `CANCEL_PRINT` runs once (with homed axes the bed goes down to Z100 and the head parks; heaters and motors off). Before,
  only the waiting file was cancelled. One exception: while a **filament drying** runs and nothing prints, a Stop from the
  screen, the web interface or the phone does nothing and says so, because the stock macro would switch the heaters off
  (stop the drying on the drying screen; a typed `CANCEL_PRINT` still works as before). The drying exception was tried on the
  author's printer on 01.12.2026 (once, no Box connected): during a drying started on the screen, the cancel request that a Stop
  button sends (`print.cancel`, sent from a computer) changed nothing and printed the message, and the drying screen's own stop
  still ended the drying and switched the heaters off. A Stop while the check waits for Stop/Continue (an object was
  reported) was tried on the same printer that day, several times, from the screen and from the phone: `CANCEL_PRINT` ran
  once for each such Stop and the print ended cancelled. Z was not homed at those moments, so nothing moved; the move down to Z100
  in that state was not seen. A Stop while the check is still looking was tested on a PC only.
- `phone-notifications`: at a pause for an **AI alarm** (foreign object or spaghetti) the buttons are named and ordered like
  those in the printer's window, `Stop Printing` and `Continue Printing`, and with the touch module installed they press the
  button on the screen, so the window closes too. Only while this pause is that alarm; otherwise, or when the touch does not
  work, the plain command is sent as before. Tried on the author's printer on 01.12.2026 with the previous version of this
  change: the AI overwrites its stored alarm with `status=0` 1-2 s after the pause, so (a) `Stop Printing` on the phone only
  cancelled the print and left the window on the screen, and (b) one foreign-object pause was announced as "AI spaghetti".
  Fixed: a new small Klipper part (`q2_ai_alarm.py`, read only) remembers for 30 s that the AI raised an alarm, the pause
  reason comes from it, and the buttons no longer depend on the stored record. The screenshot of that day confirms where the
  two buttons are. The fixed version was tried on the author's printer on 01.12.2026 with foreign-object alarms at the start
  of a print: the pause was announced as "AI foreign object", and both buttons pressed the one in the printer's window and
  closed it, with the screen awake and also with the screen dark after the 300 s idle timeout had passed (about 11 s from
  the screen waking to the action). After `Continue Printing` the printer homed and began its start sequence; the print was
  stopped there before any filament was pushed out, so a print running on to its end after Continue was not seen. A
  spaghetti alarm during a print was not tried on the printer (tested on a PC only).
- `fluidd-fixes`: **no more red "502 Bad Gateway" window while Moonraker restarts** (during an installation or an uninstall that restarts it). Fluidd opened it for the requests the web server answered with 502 in those seconds and kept it until someone closed it, although its own "connecting to Moonraker" screen already shows what is going on. Other errors are shown as before. Tested on a PC by running Fluidd's own error handler with the change, and on the author's printer on 30.11.2026: during one restart of Moonraker with Fluidd open, 29 requests were answered with 502 and no window appeared; a different error still opened one. After installing, reload the Fluidd page once with Ctrl+F5 (a plain reload can keep the old file for a while).
- **New module `self-update`: update Tweaked from Fluidd** (on by default since it should reach everyone, `--skip self-update` leaves it out; it installs only a release signed with the project's key and only after you press Install). A window in Fluidd offers Install (or `TWEAKED_UPDATE_CHECK`, `TWEAKED_UPDATE CONFIRM=YES`); the printer downloads the newest release itself, believes it only after checking an Ed25519 signature with the key installed with the module, and updates only the modules it already has, with the installer's own code. Never during a print or with a heater on, never to an older version, never on other firmware, never without the click; old files come back if something fails or Klipper is not ready four minutes after the restart, and an update cut off by a power cut is undone at the next run. After a start of the printer an unfinished update is finished or undone by itself while Klipper is in error or shut down; with a ready Klipper the console only asks for `TWEAKED_UPDATE CONFIRM=YES`, and an update whose files Klipper has once started with is never undone by itself. The release files are built with `tools/release.py` (in a git checkout with the release tags). Tried on the author's printer on 29.11.2026 with a throwaway key and trial releases served from files on the printer: the installation, the check at GitHub, a release with a bad signature (refused), a good update (Klipper restarted in about 20 s), a broken one (undone after 240 s) and a power cut while the updater waited for a broken Klipper (undone by itself after the next start, ready about 5.5 min after switching on); the printer was then put back with no differences. In that trial the **Install** button did nothing: QIDI's Klipper cuts a line at `;`, also inside quotes, and the macro's start message had one (the trial ran the macro's shell command instead). Fixed since, with a test that reads every G-code line of the modules the way QIDI's Klipper does. Also since that trial: the update's lines reach the printer's journal at once and name the backup "on the printer", and a check that finds a release writes a line too. **The fixed button was tried on the same printer later that evening and worked**: the window opened in Fluidd, one click installed the trial release (3 files, one Klipper restart, about 40 s), the journal had those lines, and the printer was then put back with no differences. The other steps of the first trial were not repeated, and a download of a real release from GitHub has not been tried on a printer. The project's signing key was made on 2.12.2026; its public half is in `modules/self-update/files/release.public`, the secret half is kept by the author off the repository. Release 1.4.3 is the first signed with it; the path through a real GitHub release has not been tried on a printer before this release.
- `update-notice`: when `self-update` is installed and the release carries an update bundle, the message also opens a window in Fluidd with an Install button. A repository without any release is no longer reported as a failed check.
- Installer: **a Klipper that reports an error no longer stops the installer or the uninstall** (it can neither print nor heat then). Before, a printer whose configuration Klipper could not load could not be repaired by the installer, and an update from Fluidd cut off in that state by a power cut could not be undone by anything (found 29.11.2026 by reading QIDI's Klipper and on a pretend printer). With `self-update` on the printer, an installation also refuses while the printer is working on an update itself, and closes an update from Fluidd that never finished before it writes. A release that broke Moonraker itself would still need a repair by hand: nobody can then ask the printer what it is doing. Tested on a PC; the power cut with a broken Klipper was then tried on the author's printer (29.11.2026), where the updater undid the update by itself. The installer's side of this has not been tried on a printer.
- Installer: the counting line is drawn only in a window; output that goes to a file, a pipe or the printer's journal gets one line per finished step (`Installing 233/233`), a run that only restarts services no longer reports a backup of 0 files, and a Klipper error is named once per run.
- Installer: **uninstall after an update from Fluidd** puts back files the update changed to newer versions, takes newer lines out of the configuration files and, when the backup of the first install is there, removes what the update added. A copy of the project older than the printer's version stops before changing anything (install, plan and uninstall). Tested offline only.
- Installer: **faster over a slow connection.** The SSH connection is compressed (the files shrink to about half), and an installation sends the files in a few uploads of up to 16 MB, written by one command each, instead of one file at a time. Tried once on 28.11.2026 over the author's slow link, into a temporary folder on the printer: 34 files (36.3 MB) took 38.5 s, against 72 s with the old installer. A whole cycle on the same printer and link the same day: a fresh installation on the factory files (233 files, 274 MB) took 8 min 9 s, 5 min 24 s of it writing the files, and the uninstall back to the factory files took 4 min 37 s. The old installer on 27.11.2026 (times read from its logs): 10 to 11.5 minutes for the installation (3 runs, 232 files) and a little over 5.5 minutes for the uninstall (3 runs). The new installer was timed once, the speed of the link changes, and the small sample compresses better than the whole set (to 33 % of its size, the whole set to 46 %). All these times were measured over Tailscale, from outside the printer's home network; on the home network it will likely be faster (not measured there). Part of the time is the printer writing to its own disk, which a faster network does not shorten.
- Installer: **file copying more than twice as fast again.** On Windows the connection now gets a 4 MB send buffer (the system's 64 KB held uploads to a far-away printer at about half speed), and uploads are unpacked in 1 MiB pieces (the disk is mounted `sync`, where small writes are slow). The installer's temporary files stay on the printer's disk, not in its memory. Measured on 28.11.2026 over Tailscale into a temporary folder on the author's printer (nothing was installed): the whole set, 231 files (274 MB), was copied in 153 s, against 330 s with the version above, measured an hour earlier; a sample of 34 files (36 MB) in 20 s against 39 s. Every file arrived complete and no temporary files stayed behind. A whole cycle with this code on the author's printer the same evening, over the same link (Tailscale and the phone-notification settings deliberately left in place): the uninstall back to the factory files took 3 min 52 s (4 min 37 s in the morning), and a fresh installation of 233 files (274 MB) 5 min 28 s (8 min 9 s), 2 min 38 s of it writing the files (5 min 24 s). Afterwards the 233 installed files, the services and the Fluidd settings were the same as before, the plan showed nothing left to change, and no temporary files stayed behind. Not tried: a printer where `sudo` asks for a password, and a home network.
- Installer: **a file can no longer be left half-written.** Each file is written beside its place (`*.q2tmp`), put on the disk and renamed over the old one, so a power cut leaves the old file or the new one (before, a cut at the wrong moment could leave a damaged file that neither a new run nor the uninstall repaired; simulated, never seen on a printer). If the connection is lost during an upload, the next run and the uninstall ask the printer which files it wrote. Tested on a PC with real shell commands in a temporary folder and a pretend printer, and tried once on the author's printer on 28.11.2026 in a temporary folder: an error forced in the middle of an upload was reported, the file before it stayed written, the existing file it failed on kept its old content and the file after it was not created; after a connection cut on purpose 2 of 20 files were complete, none half-written, and the installer recognised those 2. A second trial the same day forced errors at the other steps of writing a file (making its folder, putting it on the disk, renaming it): each was reported, and the same upload repeated without the fault completed (after the last two a `.q2tmp` copy stays beside the file until it is written again). After another cut connection, the functions a next run uses recognised the 2 files already written and wrote the other 18; the cut upload's temporary folder stays in `/tmp`, which the printer empties when it starts. After the uninstall and the fresh installation timed above (Tailscale and the phone-notification settings were deliberately left in place) the 233 installed files were identical to those before. Not tried: a power cut, a printer where `sudo` asks for a password, and a print after that installation.
- **Six optional modules are now installed by default** (each can be left out with `--skip`): `printer-screen-view` and `printer-screen-touch` (the printer's screen in a Fluidd window; touch stays off in every new window, but whoever can open your Fluidd can then press the real screen), `algo-app-gate`, `algo-app-malloc` (effect not measured), `algo-app-stream-decrypt` and `journal-retention` (system log 7 days, up to 2 GB). An update of an existing installation installs those that are missing. Still optional: `phone-notifications` and `start-keep-xy` (`self-update` became a default module later, see below). Not tried yet: a print in the dark with `algo-app-gate`.
- New optional module `start-keep-xy` (`--with start-keep-xy`): two homings of a print start keep homed X and Y and home only Z. The first one of `PRINT_START`: only when the foreign-object check of `ai-fixes` has just homed X and Y itself and went through without a report, pause, cancel or Continue. The one inside `G29`, a moment before the bed mesh: after `PRINT_START` itself has homed everything. Both need a one-time mark, so "Home All", the second homing of `PRINT_START` (after the filament cutter) and `G29` started from the screen or the console home everything as before. Expected saving at the first one about 9-10 s (the time of that XY homing in the printer's log on 26.11.2026); the second one is not measured. A head pushed by hand or steps lost between the second homing and the bed mesh are no longer corrected by a new homing. Covered by tests; installed on the author's printer on 27.11.2026; **no** print start with it has been tried yet.
- `ai-fixes`: cancelling a print while the foreign-object check is still running no longer ends with the screen window "SDCARD_RESET_FILE cannot be run from the sdcard". QIDI's Moonraker sends that command after every cancel; until the check returned, Klipper counted it as a command from the print file and refused it. Now, only while the check runs and the file is already closed, the reset is carried out at once; a reset inside a print file is refused as before. Seen on the author's printer on 26.11.2026 (a cancel during `G28 X Y`, with the motor-current restore below); the same refusal could also happen in release 1.4.1 on a cancel during the check, if the command arrived before the check had noticed the cancel (read from the code, never seen in a log). The fix is covered by tests with a pretend command queue and was tried once on the author's printer on 26.11.2026 (the same cancel during `G28 X Y`): no such error in the log, the motor current put back, the printer in standby.
- `ai-fixes`: before the foreign-object check looks at the plate, the printer now moves the head out of the way. At the start of a print (only when the check is switched on): the bed goes 5 mm down if its height is unknown (without keeping that made-up height: Klipper's safe_z_home way, `note_z_not_homed`), or down to 50 mm if its height is known and it is closer than that; X and Y are homed if needed (never Z: homing Z presses the nozzle on a plate nobody has looked at yet); the head drives to the rear right corner (X260 Y260); then the light, the 5 s wait and the 20 s check as before. The print file homes everything afterwards (QIDI's `PRINT_START` does a full `G28`). Cancel or pause stops the sequence. A movement the printer refuses stops the print with that error; any other failure of this step skips the check, says so in the console and lets the print go on (if the made-up height could not be forgotten, the motors are switched off). Why: on 26.11.2026 the AI reported an object on an empty plate with the head near the middle after a Home, and did not with the head in that corner (2 starts). A print starts later by the time of these moves: about 20 s on the author's printer with the motors off before the start (after a Home the moves took about 7 s). If the homing is cut short by a cancel (QIDI then drops the rest of the running homing macro, so the X and Y motors would stay at the homing current, 0.9 A instead of 1.07 A, until the next homing) or fails, the current of X and Y and G90 are put back. Tried on the author's printer on 26.11.2026 with a file that neither heats nor extrudes, the version without that last fix: motors off before the start (2 times), after a Home with the bed at 20 mm (once) and a cancel during the homing (once, where the low current was seen): no foreign-object report on the empty plate, the bed only moved down. The fix for the cut homing was then tried the same way (once): after the cancel the console said the current was put back, X and Y read 1.07 A again and nothing else moved. Not seen: a real print, a real object on the plate, a bed lower than 50 mm.
- Installer: **`algo-app-recycle` is taken off the printer.** The module left the project in 1.4.1, but an update left its service switched on without a word. Install and both kinds of uninstall now stop `q2-algo-recycle.service` and remove its two files (`plan` lists them; a file you changed yourself is reported and left alone). Tested offline against a pretend printer; not tried on a real printer yet.

## 1.4.2 - 2026-11-27
Eighth release: three installer fixes, and the foreign-object check at the start of a print waits for the camera and writes down what it saw. A new move of the toolhead before that check is being tried separately and is NOT in this release. Installer tried on the author's printer on 27.11.2026, without a print: return to the official 02.04 originals; a fresh install of this release; an update that added one module without naming the installed ones; an uninstall with the backups on the PC; a new install; and release 1.3.2, installed with its own installer on the originals, then updated to this release without `--with` (3 files changed in under a minute, the six optional modules still in the project were kept). **An update does not remove `algo-app-recycle`** (gone from the project since 1.4.1): in that test it stayed switched on and the installer said nothing about it; the commands in the 1.4.1 notes removed it. NOT tried: the refusal while a print is running (tested offline only), and a complete print with this release.

- Installer: **it no longer restarts a printer that is busy.** Until now it asked only once, at the start, whether the printer was idle; a print started while it waited for your answers, or while it copied files, got Klipper and the screen restarted. It now asks again before the first file is written and before anything is restarted (install and both kinds of uninstall); if the printer prints, is paused or a heater is on, it stops there, says so, and the next run does what is still missing. The read-only toolhead check sends no G-code into a running print, and the Tailscale and notification steps are skipped then. A Klipper that does not answer because it is still restarting is waited for (up to 150 s). Tested offline against a pretend printer; the refusal was not tried on a real printer during a print.
- Installer: **an update keeps your optional modules.** Without `--with` (as `install.bat` runs it) the "Printer screen" window disappeared from Fluidd and the other optional modules kept their old files, with no warning. The installer now recognises the optional modules on the printer (their own files in a version of ours, or their lines in the configuration), says which ones it keeps, and updates them. `--skip NAME` leaves one out of that run; its files stay on the printer, so the next run without `--skip` takes it up again. Phone notifications are set up (test message) only when you ask for them with `--with phone-notifications` or `--notify yes`, not on every update; their listener service is restarted when its files change.
- Installer: **uninstall leaves the camera AI service the way QIDI's package sets it (switched on).** Both kinds of uninstall disabled `algo_app.service`. Note that on the official 02.04 this service cannot start at all: QIDI ships it without 153 of its library files (see `ai-libraries`), so after an uninstall it restarts every 15 seconds, like on a printer fresh from the package (seen on the author's printer on 27.11.2026). A new install repairs and switches it on, also after an uninstall with an earlier version.
- `ai-fixes`: the foreign-object check at the start of a print switches the case light on itself (if it is off) and waits 5 seconds before it starts the AI. Why (test on the printer without a print, 26.11.2026): started at once with the light, the AI wrote a "foreign object" alarm within four seconds in 2 of 2 runs, from badly exposed, completely white frames of an EMPTY plate (the screen window appeared while the console said "nothing found"); started 5 s after the light it wrote no alarm in 0 of 2 runs. Measured on the camera stream: the frames 1.5-2.5 s after the light came on scored 0.83-0.90 "foreign", from 3.3 s on 0.03-0.18. The wait is written in the console, the check stops at once when the print is cancelled or paused during it, and the stored alarm is still cleared first. A print starts about 5 seconds later. Tried on the author's printer on 26.11.2026 without a print: no alarm with the toolhead in the rear right corner (2 starts of 2), but one alarm on the empty plate with the toolhead near the middle after a Home. So **the position of the toolhead is a second source of false alarms, and this release does not fix it.** Not seen in a complete print.
- `ai-fixes`: the foreign-object check at the start of a print now writes down WHEN. (1) If the AI reports an object in the first 6 seconds (which the check does not judge), the console and `klippy.log` get a line with the date and time of the report, and that this print is not paused by it. (2) If an AI alarm (`qdc_ai_error_code` with `foreign` above 0) is already stored when the print starts, a line says so, with the time the alarm was raised (from its `time=`) and the time the print started. Why: on 25.11.2026 the printer screen showed the AI's window "Foreign object detected on platform" (QDC_500_005_005_001) through two whole prints on an empty plate, while the console and the log said "nothing found"; the AI itself had raised the alarm about 4 s after the check started, inside the seconds the check does not judge (and in the second print the alarm was probably the stored one from the first, a hypothesis). (3) The log also says where the toolhead and the bed stand (X, Y, Z and the homed axes) and whether the case light is on or off at the start of the check and at the time of such a report (a line with the date and time). Only log lines are added: the verdict, the pause logic and the AI's own alarm are unchanged, and the window on the screen cannot carry a time (its text is a fixed file of the screen program). Tested offline (5 new tests, both main ones fail without the change); installed on the author's printer, the line with the toolhead position seen on 26.11.2026; not seen in a complete print.
- `ai-fixes`: the AI alarm text that the printer screen reads (`qdc_ai_error_code` with `status=1`) is cleared at the end of every print (complete, cancelled, error, standby) and when the foreign-object check starts, each time with a log line that says what was cleared and when. Why: the old pre-print check of QIDI cleared it before it started (its code is still in the stock `save_variables.py`, commented out), the check restored by this project did not, and the screen program decides whether to show its "Foreign object detected" window from this text each time the print state changes (found by reading the screen program, 25.11.2026). So an alarm left from one print opened the window again 0.15 s after the start of the next one (seen in the second print of 25.11.2026: the window with nothing new in the log). The first alarm of a print, raised by the AI itself, is not changed, and neither is a pause; the window on the screen is still closed by pressing a button (that the end-of-print clearing does not close it is a reading of the screen code, not seen). Tested offline (5 more tests, 24 in the file). Seen on the author's printer on 25.11.2026 in four start-and-cancel tests on an empty plate (camera picture before): the AI reported an object in 2 of the 4 (at 4 s and at 1 s after the check started, the case light already on), in one of them our check found an object too after its first 6 seconds, and the end-of-print clearing wrote `foreign=0 status=0`.
- `ai-fixes`: when the AI reports an object at the start of a print (in the first seconds or after them), the foreign-object check saves the pictures the AI looked at (`/history_frames?type=foreign`, up to 3) and one current picture (`/capture`) as JPEG files in `/home/qidi/printer_data/logs/q2-alarm-frames/` (the newest 12 files are kept) and says so in the console and the log. Why: on 25.11.2026 the printer reported an object on an empty plate in 2 of 4 tests and not a single picture of what the AI had seen existed, so nobody could tell a mistake of the model from a real object or a bad exposure. Only reading and a few small files; nothing in the verdict, the pause or the alarm changes. Tested offline (5 tests; the three main ones fail without the change). On the author's printer (25-26.11.2026) the `/history_frames` pictures were saved and could be looked at. **Known limit:** the current picture (`/capture`) was never saved there, because it takes 1-6 s to answer and the module waits only 0.5 s.

## 1.4.1 - 2026-11-25
Seventh release: small fixes, no new features. Everything else is as in 1.4.0. Not tested in a real print yet: the brightness gate in the dark, prints of 10 hours or more, a power cut on the zram kernel. Memory measurements on the zram kernel (author's printer, one variant, n=2 prints) are in the project notes, not a claim for every printer.

- Removed the optional module `algo-app-recycle` (`--with algo-app-recycle`, which restarted the AI service two minutes after a print). `algo-app-stream-decrypt` now gives the noodle model back after a print by itself (seen on the author's printer on 24.11. and 25.11.2026: the model is released two minutes after the end, the service keeps running), and it was the one module that restarted a service on its own. It gives back less than the restart did (on a stock kernel 177 to 135 MB, against 193 to 97 MB after a restart); the owner decided that is enough. The module is not part of the installer any more. If you installed it earlier, it keeps working until you remove it: `sudo systemctl disable --now q2-algo-recycle`, then `sudo rm -r /etc/systemd/system/q2-algo-recycle.service /usr/local/lib/q2-algo-recycle`, then `sudo systemctl daemon-reload`. Or run `py tools/install.py uninstall --host PRINTER_IP` and then the installer again (the uninstall takes out the files an earlier install added, using the backup in `backups/` on your PC; not tried yet for a module that is no longer in the project). Re-installing the official 02.04 package from USB does not remove it: that puts back QIDI's files only. Without `algo-app-stream-decrypt` nothing gives the model back after a print any more.
- Docs: the module list in `docs/FIXES.md` and `docs/FIXES.pl.md` was missing nine modules (`algo-app-gate`, `algo-app-malloc`, `algo-app-oom-priority`, `algo-app-recycle`, `algo-app-stream-decrypt`, `printer-screen-view`, `printer-screen-touch`, `update-notice`, `maintenance-reminders`); they are listed now, with what was and was not seen on a printer. The README module count (71) was out of date: 80 modules, 72 installed by default and 8 optional. Corrections to the 1.3.2 notes below: both the console filter for the screen-state echo and the new short screen line (`Light sync: screen OFF, ...`) were seen on 24.11.2026 in Fluidd's console after the release, including in the history of a print; the notes say "not yet seen".
- `ai-fixes`: the foreign-object check at the start of a print asks the AI service again when the first answer is late (up to 5 tries, one second apart, so at most about 5 s); until now one missing answer within 0.2 s skipped the whole check ("PEI foreign object check: unavailable; continuing without popup."). Seen once, on 25.11.2026 in the first print on the zram kernel, after the AI service had been swapped out overnight (its memory use had dropped from about 87 to 35 MB); that this is the cause is a hypothesis, not proven. A service that answers with an error, or does not exist, is not waited for: the print still goes on without the check. Tested offline, and on the author's printer on 25.11.2026 (zram kernel, AI service paused with SIGSTOP at the start of a print): silent for 2 s the check still ran ("nothing found"); silent for 4 s or 10 s it gave up after about 4-5 s ("unavailable", print not paused), and the version without this fix gave up already at 2 s. One trial each, so the limit between 2 and 4 s is a rough measurement. The 0.27 s answer time of a cold, swapped-out service was measured once (n=1).
- `update-notice` looks for a new release every 12 hours instead of once a day (still one small request to GitHub's public 'latest release' address each time; a new release is shown at most one message per version, as before). Tested offline; takes effect when the module is installed.

## 1.4.0 - 2026-11-24
Sixth release: the installer is simpler and less strict about our own files. Everything else is as in 1.3.2. Seen on the author's printer: the installer change (below); the rest of the testing status is that of 1.3.2 - not yet tested in a real print are the brightness gate in the dark, a print on another kernel or with swap, and prints of 10 hours or more.

- Installer, simpler and less strict about OUR files: a text file that our modules edit (the Fluidd web page, Klipper and Moonraker `.py` files) is now also accepted when it is the 02.04 original everywhere EXCEPT in the places our modules edit, whatever stands in those places. Until now such a file had to match the SHA-256 of a result we had produced, so a printer with only some of the optional modules, or with an older release of one edit, was refused (found by a user). The hash list stays as the first, quick check and is still used for the binary files; this is only a second check after it, so nothing that was accepted before is refused now. A change anywhere else in the file (another tool, a hand edit, a different Fluidd) still stops the installer. Checked offline on the real 02.04 files: every file that releases 1.0.0 to 1.3.2 can produce, for each module alone and for all together (246 files), is recognised; 600 random single-byte changes outside our places are all refused. Tried on the author's printer (24.11.2026): `index.html` set to the file of the user's report (original plus drying and screen-view scripts, SHA-256 214c6c1a...), `plan` with the full set and without the screen modules both accepted it as ours, and a normal install put the file back to the all-modules version (same SHA-256 as before the test).

## 1.3.2 - 2026-11-24
Fifth release. Contains a fix for a user's installer problem, new optional modules and the first real print with them. Seen in a real print on the author's printer (24.11.2026, 1 h PLA tube, stock kernel, old `q2-algo-recycle` off): the model loaded in blocks, the model released 2 min after the end, the "PEI foreign object check" lines (at the start of the print: "looking at the plate" / "nothing found"), the phone messages at start, 25/50/75 % with photo buttons, the timelapse video, and the Fluidd console without the echo lines. Lowest free memory 85 MB (81 MB just after the end), no OOM, no restart. NOT tested in a real print yet: the brightness gate in the dark, a print on another kernel or with swap, long prints (10 h and more), the new short screen line on a real screen change, the installer fix on the user's printer (tested offline, with his file's exact SHA-256).

- Installer: a Fluidd web page (`index.html`) with just SOME of our optional modules (for example the drying button and the screen window without the touch button) was refused with "neither the 02.04 original nor a version of ours", although every byte was ours; the installer knew only the result of all modules together and of earlier releases. It now also accepts every mix of our modules that edit that file (found by a user: his file is the original plus the two script tags, SHA-256 214c6c1a...). Tested with synthetic modules and with the real files offline; not yet seen on his printer. A file with anything else in it is still refused.
- `fluidd-console-filters`: the filter for the screen-state echo never matched (Fluidd adds the `$ ` in front of a command only when it draws the line, the filters see the raw text); it now looks for `SMART_STATUS MODE=`. The installer replaces the old value, but only when it is exactly the one this project shipped before; a value you wrote stays. Labels of existing filters are refreshed too (switch on/off is never touched). Not yet seen on a printer.
- New module `update-notice` (installed by default, `--skip update-notice` leaves it out): once a day the printer asks GitHub for the latest published release
  (one HTTPS request, generic name `q2-update-notice`, nothing about you) and, when it is newer than the installed version, shows one
  message per release (Fluidd console, printer screen, and phone when phone-notifications is installed): "New TWEAKED version X.Y.Z
  (currently A.B.C). Download and install with the help of a computer." It never downloads or installs anything, never speaks during a
  print, accepts only plain-digit tags, and has an off switch file. Tested offline against fake GitHub and Moonraker servers (19 tests);
  installed on the author's printer and seen on 24.11 with a faked lower version: phone message, window on the printer screen and red line in the Fluidd console; never yet with a really newer release. Release step: `modules/update-notice/files/VERSION` must equal `VERSION` (a test checks it).
- New optional module `algo-app-stream-decrypt` (`--with algo-app-stream-decrypt`): the AI service decrypts its 44.6 MB model block by block
  (1 MiB) instead of holding three whole copies for a moment (about 134 MB more than needed when the model is loaded in a print's second layer;
  worked out from the service's code, not measured). Same key, cipher and result file, byte for byte; a replacement for that one method, applied
  inside the service after QIDI's module is imported (no file of QIDI's is edited), only when the method still looks exactly as expected, and QIDI's
  own method does the job if anything goes wrong. Tested offline (26 tests, including real AES). The block-by-block part is installed on the author's
  printer; seen in a real print on 24.11.2026: the model was loaded in 43 blocks of at most 1 MiB (44.6 MB) in the print's second layer. Lowest free memory of that 1 h print was 85 MB, inside the range of earlier prints of the same length, so this is NOT a proof of a gain.
  Second part of the same module (separate off switch `Q2_STREAM_RELEASE=off`, tested offline with a fake clock; installed, and seen in the same print: "noodle model released after the print (process memory 177 -> 135 MB)" 2 min 4 s after the end): the
  service gives the noodle model back 120 s after a print (QIDI's own `detector_release()`, garbage collection, `malloc_trim`) instead of keeping
  ~100 MB until a restart; never while printing, paused or starting a print; a QIDI change to the objects it looks at makes it do nothing.
- Ghidra scripts used for the screen-program audit are now in `tools/ghscripts/` (four small scripts and a README; no QIDI code or binary).

## 1.3.1 - 2026-11-23
Fix release, no new features. Version 1.3.0 failed its automatic tests on Python 3.9 (and would not have run there): two places wrote files
with `Path.write_text(..., newline=...)`, which only exists from Python 3.10. They now use `open(..., newline="\n")`, which works from 3.9
(`tools/orca_profiles.py` for the `hook` command and profile copies, `tools/orca_machine_hook.py` for the maintainer's profile generator).
A new test (`tests/test_py39_compat.py`) scans tools, tests and module files for this mistake. Nothing else changed since 1.3.0, so everything
the 1.3.0 notes say about what is and is not tested still applies.

## 1.3.0 - 2026-11-23
Fourth release. Everything listed here is installed on the author's printer except the OrcaSlicer changes (profiles and `hook` command, tested
offline and by slicing in OrcaSlicer 2.5.2). Seen in the first real print with these modules (23.11.2026, 52 min): the phone messages at 25/50/75 %
and the end, the print-hours counter, KAMP, the timelapse notes and video, and the AI service's memory (flat, no restart). Not tested in a real
print yet: the brightness gate in the dark, the new "PEI foreign object check" lines, the "Get a timelapse" link buttons at the end of a print
(link buttons tried by hand), the Fluidd console filters on screen, `algo-app-recycle`, a full first install and uninstall with the new installer
on a printer, and the chamber-fan code from the OrcaSlicer printer profiles on a printer (only the first filament counts; a Box with mixed
materials is not handled).

- Console: every screen on/off change printed three lines (`$ SMART_STATUS ...`, `// SMART_STATUS state updated ...` and the light line). Now it is
  one: the two SMART_STATUS lines are hidden by `fluidd-console-filters`, and `console-english` shortens the light line from
  `[smart_output_pin caselight] Lighting sync: SCREEN=OFF, PRINT=standby, AI=1, TIMELAPSE=1 -> LIGHT=OFF` to
  `Light sync: screen OFF, standby, AI=1, timelapse=1 -> LIGHT=OFF` (same values; MODE is always 1 when this line appears). Not yet seen on a printer.
- `fluidd-console-filters`: two more hidden lines, the echo of the phone-message command (`RUN_SHELL_COMMAND CMD=q2_notify ...`, with the raw
  message text) and of the update notice's `RESPOND TYPE=error MSG="New TWEAKED version ...` (the red line with the message stays). Seen in
  Fluidd's console on 24.11.2026; the new filters themselves are not yet seen working on a printer.
- New module `fluidd-console-filters`: hides two internal lines in Fluidd's console, the echo of the timelapse's per-frame command
  (`MACRO=TIMELAPSE_TAKE_FRAME VARIABLE=takingframe`, one per layer) and the AI service's status code
  (`SAVE_VARIABLE ... qdc_ai_error_code`, e.g. `noodle=0 status=0`, written when the service restarts). Two "contains" filters in Fluidd's
  console filters (Moonraker database, so every browser); the lines are only hidden from the display, the log keeps them. Your own filters
  and a filter you switched off stay; uninstall puts the saved list back. The readable lines stay ("Timelapse is on: layer N/total",
  "PEI foreign object check: ...").
- OrcaSlicer: for printer profiles added by 1.2.0 or older (no fan code) there is `py tools/orca_profiles.py hook --apply`: it adds the
  fan code to the project's `(Tweaked)` printer profiles that have none, keeps print_host, the API key and everything else, leaves a profile with
  its own before-layer code alone, makes a zip backup first and bumps the profile's `updated_time`. The installer's OrcaSlicer step now says
  when it finds such a profile and when OrcaSlicer is older than 2.5.2 (the version the code was checked with). When OrcaSlicer has several user
  folders the installer takes the one named in `OrcaSlicer.conf` (`preset_folder`) instead of stopping to ask.
- OrcaSlicer: the chamber fan (M106 P3) per material now comes from the printer profiles `Qidi Q2 ... (Tweaked)`
  (`before_layer_change_gcode`, once before layer 1, from the first filament's type: PLA/TPU 100 %, PETG 75 %, PA 25 %,
  ABS/ASA/PC none - the same values as before), not from 331 `(Tweaked)` copies of the library filaments. OrcaSlicer lists
  user presets flat, so the copies filled the list; the ordinary grouped filaments are used now. `orca-profiles/filament/`
  and `tools/orca_filaments.py` are gone, `tools/orca_machine_hook.py` writes the hook into the four printer profiles
  (taken over from the 03.02 port). `orca_profiles.py uninstall` still removes the old copies (unchanged ones) after a zip backup.
  Checked by slicing in OrcaSlicer 2.5.2 only (not on a printer); only the first filament counts.
- `phone-notifications`: a failed attachment upload is no longer silent. The upload may take up to 15 min (it is stopped after 30 s without any data) and is
  treated as failed when the server refuses it (`--fail`); then the same message goes out as plain text with "(the attachment could not be sent)".
  Found on the first real print (23.11.2026): the public ntfy.sh answers 413 ("attachment too large, or bandwidth limit reached") to a 3 MB or 6.4 MB
  timelapse video from the printer, a 200 kB file goes through; the old 60 s limit hid it completely.
  So the video is no longer uploaded: the button "Get a timelapse" (was "Show timelapse") now sends a message with link buttons that open the file from the printer's
  own web server, one per address it has ("Home network", "Tailscale"; read from the printer when the message is made). New `--view LABEL=URL` option in the sender.
- `ai-fixes`: the pre-print foreign-object check always ends with a result line and no longer shows the internal command name. Every line now starts with
  "PEI foreign object check:", a clean check says "nothing found.". Fixed: when the AI service ended its own 15 s window and zeroed its counters the loop
  returned silently, so the console showed only "looking at the plate" (real print 23.11.2026).
- `timelapse-progress-note`: the console note comes every 50 layers instead of every 20 (still also at layer 1).
- Installer: faster (23.11.2026, measured on the real printer over Tailscale). A plan with nothing to change went from 25-29 s to about 10 s,
  installing one file from about a minute to 16 s; the first run (empty cache) from about 25 s to 17 s. The printer's files are no longer
  hashed again each time: the PC remembers a hash together with the file's identity on the printer (size, ctime in nanoseconds, inode;
  `work/hash-cache-<printer>.json`) and hashes only files whose identity changed, in parallel chunks; `--rehash` ignores the memory for one run.
  Also fewer round trips: all service checks in one command, config files read in one command, owner/mode of the backed-up files in one
  command, and a written file is verified in the same command as the write. Modules are unchanged (still one by one, `--skip` works per module).
- New optional module `algo-app-gate`: brightness gate for the AI service. With the case light off the camera frame is almost uniform dark
  grey with the toolhead's green/red LEDs, and the noodle model read the LEDs as noodle in about 3 % of the dark frames (lab, 978 real
  frames: 20 false positives on 652 dark frames at MEDIUM, 0 on 326 light frames); the service counts them for the whole print and never
  forgets them. One file of our own, `cv2/q2gate/__init__.py`, is loaded by OpenCV's own loader; the wrapper around `cv2.VideoCapture`
  hands a frame with mean grey below 22 to the models as a uniform frame (19), every other frame untouched. No QIDI file is changed;
  remove = delete the file. Log lines start with `q2gate`; off without restart: `echo off > /etc/q2-algo-gate.conf`. Note: the wrapper is
  never a subclass - a Python subclass of `cv2.VideoCapture` crashes the printer's OpenCV 4.12 (aarch64) with `free(): invalid pointer`
  (measured; a first version did it and the service restarted every few seconds). Measured at rest: CPU 7.2 % of one core vs 6.9-7.0 %
  without the gate, free RAM the same. Seen on the idle printer; not seen in a real print yet.
- Phone notifications: the end of a print is now reported correctly (22.11.2026). On the QIDI printer print_stats jumps to "standby"
  and is wiped the moment a print ends, so a finished print was reported as "Print cancelled ... layer 0/0 after 0 min". The macro now
  remembers file name, layer, time and filament while the print runs and sends both texts; the sender asks Moonraker's history
  (`q2_notify_eta.py --end`) and picks "Print finished" (with time, grams or metres of filament, timelapse button), "Print cancelled",
  "Print stopped" (error, shutdown) or, without an answer, "Print ended". Tested with a pretend Moonraker; a real print end not seen yet.
- `printer-screen-touch`: dragging in the "Printer screen" window now scrolls the printer's screen (a swipe: press, move, release),
  and the browser's own "drag the picture" is switched off. The moving part is not proven on the real touch panel yet (only the tap was).
- New optional modules for the AI service's memory (all three came from the memory audit of 22.11.2026; not proven over many prints):
  `algo-app-oom-priority` (default on: the kernel's out-of-memory killer takes `algo_app` first and protects Klipper and Moonraker),
  `algo-app-malloc` (`--with`: `MALLOC_ARENA_MAX=2`, effect not measured) and `algo-app-recycle` (`--with`: restarts `algo_app` two
  minutes after a print when it is over 130 MB, never starts a stopped one, never touches a printing or paused printer).
- `ai-fixes`: the pre-print foreign-object check (M4050) no longer judges the first 6 seconds (the camera is badly exposed right after
  the light comes on; on real frames of an empty plate that was the only false alarm). The check still takes its 20 s.
- Phone notifications (ntfy), message texts reworked after the first real print (22.11.2026):
  * No more icons: every message goes out without tags (no rocket, camera, hourglass, check mark, warning, wrench, tada, movie camera
    in front of or under the title). Priorities stay, so a pause still rings louder.
  * "Print started" now says how long the print will take: the slicer's whole estimate and the finish time (e.g. "estimated 4h 58m, done at 19:51").
    Left out when the print file carries no estimate.
  * The "Camera" message (the reply to "Get a photo") now has its own button "Get another photo", so the next picture needs no
    scrolling back to the first message. The message stays after the tap, like the first one.
  * Pause and cancel messages no longer say "Layer 0/0": before the first layer they say "Before the first layer" (e.g. the check for foreign
    objects at the start), with the layer numbers they show "Layer 12/100, 12%". Not seen on a real printer yet (tests only).
- New optional module `printer-screen-view` (`--with printer-screen-view`): a "Printer screen" entry in Fluidd's left navigation
  panel opens a window with a live picture of the printer's touch screen (about twice a second while open). Look only: no touch,
  nothing sent to the printer. A small service reads `/dev/fb0` and serves it on 127.0.0.1 (shown through Fluidd's unused `/webcam4/`).
  Installed and seen working on the author's printer (idle); not watched during a print yet.
- New optional module `printer-screen-touch` (`--with printer-screen-touch`, needs `printer-screen-view`): a "Touch" button in the
  "Printer screen" window. Off every time the window opens; when switched on, a click in the picture presses the same place on the real
  touch screen. Separate small service (127.0.0.1 only; accepts only same-site JSON, 4 taps a second at most). Coordinates 1:1 with the
  480x272 picture, from one test on 06.11.2026; tried on the printer on 22.11.2026 (all taps from the Fluidd window hit their place, up to the drying page; nothing was started).
- `printer-screen-touch` / `printer-screen-view` hardening (from a security audit, 22.11.2026; the touch part was only ever "off" as a
  variable in the Fluidd page, so any client on the network could POST a tap):
  * Touch is now off **in the service**: it must be armed first (`?action=arm`, valid 60 s, renewed every 20 s by the open window while its
    Touch button is on; `disarm` on switching off, closing the window or leaving the page; off after every service start). A tap without
    arming gets 403. Every request must also carry `X-Q2-Touch: 1`, so a page of another site needs a CORS preflight, which is never granted.
    Honest limit: a client that knows the protocol can still arm and tap, like it can already use Moonraker (printer commands, E-STOP) on this network.
  * The root scripts moved from `/home/qidi/q2-screen/` (writable by Klipper/Moonraker) to `/usr/local/lib/q2-screen/` (root only); the update removes the old copies.
  * A tap always sends its "release", even if a write fails or the service is stopped in the middle of it (SIGTERM).
  * The window clicks only on a loaded 480x272 picture shown less than 1.5 s ago; no refresh while the tab is hidden; an error message
    clears with the next good picture and the touch warning has its own line.
- Installer: a new systemd service is now enabled in the same run that installs its unit file (before, the first run only
  copied the files and "enable" had to be repeated by running the installer a second time).

## 1.2.0 - 2026-11-21
Third release. Everything listed here is installed on the author's printer. Not tested in a real print yet: the phone
messages (ETA below 50 %, "Get a photo", filament in grams), the maintenance reminder after a real print (only forced on
the screen), the bed mesh, and the Upload & Print guard repairing a really broken Fluidd (stand-in tests only).

- New module `maintenance-reminders`: counts the printer's print hours and, after a print that crosses a multiple of an interval,
  shows an extra window on the printer screen (and sends a phone message when `phone-notifications` is installed): X/Y rails every
  100 h, Z lead screws and fans every 300 h of printing, as two separate windows/messages (QIDI's manual: rails every 2-4 weeks,
  Z screws every 1-3 months). Only a notice, once per interval, no buttons. `TWEAKED_MAINT_STATUS` shows the hours.
  `phone-notifications`: the Photo button is now "Get a photo".
- `phone-notifications`: a "Photo" button on the start and 25/50/75 % messages sends the camera picture on request (any state;
  the message stays after the tap, unlike Resume/Cancel). The "Print finished" message now also says how much filament was used
  (whole grams: the slicer's weight of the file in proportion to the length used, from Moonraker; metres when that is not known). The message
  scripts no longer loop for ever if a time/filament token cannot be replaced. Tested on stand-ins only; not on a real print.
- `send-and-print-guard` no longer depends on checksums. It looks for the Upload & Print bug in the active Fluidd bundle by its code:
  repaired = nothing to do, the known broken code found once = repaired (only while the printer is idle), anything else = nothing
  changed and the run still ends OK. Before, any change to Fluidd or to the screen program made it stop ("Bundle differs from the
  known original") until new checksums were added. New tests (they did not exist). Tried on stand-ins and one real run on the printer.

- `box-homing-timeout` is now installed by default (it only changes homing that involves a QIDI Box board, so it does nothing without a Box): someone who adds a third Box
  does not have to search for the fix. Home all (G28) was run on a printer without a Box after installing it: no error.
- Installer: all optional extras now come at the end, one after the other: question, yes = installed right away, no = the next
  question (optional modules such as `journal-retention`, phone notifications, toolhead check, Tailscale, OrcaSlicer profiles).
  Without a window to ask in (a scripted run) nothing optional is offered; `--with`, `--notify yes|no` and the other flags still work.
- Phone notifications: the generated channel name is saved in `backups/notify-<printer>-channel.txt` on the PC (and the install log says where),
  so it is not lost if the window is closed.
- New optional module `phone-notifications`: messages on your phone through ntfy (free, no account): start, 25/50/75 %, finished,
  cancelled, **pause with its reason** (AI spaghetti / AI foreign object / filament runout / M0 or M25 / manual) with a camera picture and
  Resume / Cancel buttons, printer errors, a print interrupted by a restart, and the timelapse video on a button. The installer asks at
  the start (`--notify ask|yes|no`) and shows the random channel name at the end (window only, not in the log). Uninstall removes the settings.
  Pausing is unchanged. The tests run the scripts and the Klipper templates against stand-ins; not tried on a real print yet.
- `fluidd-fixes`: Fluidd's print ETA ("File") now uses the same progress as the printer's screen (the slicer's M73 progress,
  `elapsed x (100-P)/P`) instead of the position in the file, so Fluidd and the screen show the same time left. It no longer uses the
  duration of an earlier run of the same file. Seen on a real print only through the numbers (screen 30 min, this formula 30.6 min); not yet seen live.
  Same for up to 50 % progress: the screen then shows the slicer's estimate minus the print time (its `prediction`, e.g. 3644 s = 1h0m44),
  and Fluidd now does the same; above 50 % both extrapolate from the real pace. Found in the screen program; not seen live.
- `phone-notifications`: the 25 % and 50 % messages now show the same time left as the screen (the slicer's estimate from Moonraker minus
  the print time; extrapolation as before when there is no estimate or above 50 %). New small helper `q2_notify_eta.py`. Tested only
  against a stand-in Moonraker, not on a real print.
- New module `fluidd-full-display`: the installer switches Fluidd's "Enable Full Display" setting on.
- New module `timelapse-progress-note`: one short console note "Timelapse is on: layer N/total" at layer 1 and then every 20 layers.
  Fluidd's per-layer timelapse line (`SET_GCODE_VARIABLE ... takingframe VALUE=False`, an echo from Moonraker's timelapse component) can then
  be hidden with a Fluidd console filter. Not tested on a real print yet.
- Removed `adaptive-bed-mesh` (bed mesh only under the first layer). The 20.11.2026 test print showed it never worked
  with OrcaSlicer files: they are `.gcode.3mf` (a ZIP), which the module read as plain text, so it always fell back to
  the whole plate - and QIDI's own KAMP macro, which replaces `BED_MESH_CALIBRATE`, ignored the area anyway. QIDI's macro
  already narrows the mesh to the objects (in X; that print: 24 points instead of 36), so the module is not needed.
  The installer does not take it off a printer that has it: there it stays harmless (it passes on to QIDI's macro).
- Docs: step-by-step guide for the manual, optional toolhead accelerometer fix from a Windows PC
  (`docs/TOOLHEAD_ACCELEROMETER.md`, Polish version too). The flashing commands are the ones run on the author's
  printer on 18.11.2026; the guide's PowerShell commands and its `/tmp` folder were not run exactly as written, and
  going back to the original firmware is not tested. The installer still never flashes the toolhead.

## 1.1.0 - 2026-11-20
Second release. Everything listed here is installed on the author's printer. Not tested on the printer yet: the
bed mesh under the first layer in a real print (after its last fix), resuming after a real power cut
(`power-loss-resume-homing`), and the code-review fixes below in a print.

- Fixes from a code review of everything since 1.0.0 (tested with new unit tests; installed on the author's printer, not tested in a print yet):
  - Installer: when the run that finishes a stopped install is stopped too, the next run still restarts Klipper
    (before, it could say "nothing to do" with the new files not loaded yet).
  - Uninstall takes out the printer.cfg / macro edits of a module that a later install left out (`--skip`).
  - A wrong sudo password is noticed right after it is typed (asked again, up to 3 times), not halfway through.
  - `adaptive-bed-mesh`: a file printed object by object gets the whole plate measured (only the first object
    was measured before); G91 counts the extrusion as relative, as Klipper does.
  - Small: Moonraker database names are URL-encoded; a hand-edited Orca index line without a tab is skipped.
- New module `thr-accel-check` (from the 03.02 port, read only): QIDI's Q2 toolhead firmware has an accelerometer bug
  (about 390 samples a second instead of 1600, QIDI_Q2 #39). At the end of an install the installer says so and asks
  whether to check the printer (`--toolhead yes|no`); the console command `TWEAKED_THR_CHECK` measures the rate and
  identifies the toolhead bootloader and firmware (memory reads only), the installer prints whether you have the
  bug and what is recommended, and keeps a backup of the toolhead firmware on the PC. Flashing stays manual, at
  your own risk: docs/TOOLHEAD_ACCELEROMETER.md.
- OrcaSlicer filament profiles (orca-profiles/filament/, imported in OrcaSlicer with File > Import > Import
  Configs): a "(Tweaked)" copy of each of the 331 OrcaFilamentLibrary filaments usable on the Q2 with the chamber
  fan set like QIDI's own profiles - the library leaves it off. PLA and TPU 100%, PETG 75%, nylon 25%,
  ABS/ASA/PC 0%, 0% after the print. Generated by tools/orca_filaments.py.
  tools/orca_profiles.py install adds them by itself for the filaments enabled in OrcaSlicer, and the installer
  now asks at the end whether to add the project's OrcaSlicer profiles on that computer (--orca yes|no).
- New module power-loss-resume-homing: resuming after a real power cut no longer ends in a Klipper shutdown while X/Y
  home (QIDITECH/klipper#18) - X and Y are switched on before homing.
- New `adaptive-bed-mesh`: the bed mesh before a print is measured only where the first layer is printed - models,
  wipe tower, brim and skirt, read from the file itself - plus 10 mm, not the whole plate. A quicker start for small
  prints and fewer nozzle presses on the PEI. Whole plate as before for G29 from the screen or console, files without
  layer markers, a first layer over most of the plate, or any error.
  Fix: its command was called Q2_ADAPTIVE_MESH, which Klipper reads as the G-code "Q2" and QIDI's Klipper
  drops silently - G29 then measured no mesh at all. Renamed to TWEAKED_ADAPTIVE_MESH; a new test
  (tests/test_command_names.py) checks every module command name the way Klipper parses it.
  Fix: on the printer it then failed reading the mesh settings (configfile.get_status needs eventtime) and fell back
  to the whole plate; a new test runs the whole command against Klipper-like objects.
- Installer and `tools/printer.py`: when the printer accepts your SSH key, no password is asked to log in; when
  sudo on the printer also needs none, nothing is asked at all. Nothing changes for everyone else (password as
  before). The project never changes sudo settings on the printer.
- From reviewing the Q2's system and QIDI_Q2 issues against 02.04:
  - `adb-root-shell-off`: QIDI's ADB service (root shell without a password over the network on the Max 4) is
    turned off; skipped when the printer has no such service. Installer: enabling/disabling a service the printer
    does not have is now skipped instead of failing.
  - `qidi-tuning-calm`: QIDI's CPU tuning script ran again about every 35 s forever; now about every 1.5 min.
  - `box-homing-timeout` (optional, `--with box-homing-timeout`): 3+ QIDI Boxes - "Communication timeout during
    homing" on tool changes (QIDI_Q2 #33); 250 ms instead of 50 ms only for homing that involves a Box board.
  - Root filesystem `sync` (QIDI's failing Rockchip first-boot script): measured and left as it is on purpose -
    nothing is lost when the printer is switched off at the mains; see docs/FIXES.md, Not included.
- Installer: a printer is recognised by its own ID (the processor's serial number), not by the address used. Backups
  made over the home network and over Tailscale now belong to the same printer (uninstall and resumed runs see all of
  them, oldest first by time). Older backups without an ID are matched by address or by the printer's saved SSH key.
- Installer: a run that only adds new modules to an already installed printer is no longer taken for a first
  install (each run now records how many of the modules' files were already ours). Before, uninstall after such a run
  would have put back only the newly added modules.
- `console-english`: the last 7 Chinese console messages (AI switches and sensitivity, PEI plate check, power-loss
  resume) are now English.
- Fixes from an independent audit of the changes since 1.0 (16.11.2026):
  - Uninstall uses **all** backups of the printer, not only the newest: a later small run (or an update) no longer
    hides the originals saved by the first install. Files go back to what was there before our first change.
    Backups from before the newest first install (e.g. before a reflash) are left out; if no first-install
    backup is found, uninstall says so and points to `--from-stock`.
  - A run that stopped half-way is finished by the next run: the restarts it still owed are done.
  - Tailscale: Moonraker trusts Tailscale addresses (else Fluidd/OrcaSlicer got "401 Unauthorized"); the version
    and its SHA-256 are pinned in the project and a newer pin is offered as an update; a half-finished install is
    completed and stays removable (marker written first); TUN loaded at boot when it needed modprobe; the login
    link is never written to the log; uninstall logs out first; Ctrl+C at a question is handled; a user's own
    Tailscale is never touched.
  - Time zone: names from the PC are cleaned (POSIX rules and paths refused, `_dstoff` handled), a zone the
    printer does not know is skipped, and a failure no longer stops the install.
  - Fluidd: a bed mesh card the user only collapsed is left alone.
  - Docs: `reactor-timer-scan` does change one thing (a re-run request for a paused timer is dropped) - now said.
- Installer: optional **Tailscale** for remote access (QIDI's cloud does not serve 02.04). Asked at the end of
  the install (default yes); the official static build is downloaded on the PC, checked by SHA-256, copied to
  the printer and started (userspace networking when the kernel has no TUN). Login link right away or later.
  Uninstall removes it only if the installer added it (marker in /etc/default/tailscaled). `--tailscale ask|yes|no`.
- New Klipper modules from Valve-Oil (thelegendtubaguy), adapted to 02.04 and part of a normal install:
  `reactor-timer-scan` (a timer is not re-armed while its callback runs; next wake-up computed locally) and
  `webhooks-status-diff` (unchanged status objects skipped, deep comparison only when a value differs).
  `webhooks-status-diff` sends the same messages; `reactor-timer-scan` additionally drops a request to re-run a
  timer whose callback is paused (no nested run) - nothing in Klipper's own code relies on it. Prepared with Codex "Stefan".
- New module `printer-timezone`: the installer sets the printer's time zone to the one of the PC it runs on
  (after a reflash the printer runs on UTC). Windows zone names are mapped to IANA names with the Unicode CLDR
  table (`tools/windows_zones.py`). Uninstall puts the previous zone back.
- New module `fluidd-bed-mesh-card`: the bed mesh card is switched on on Fluidd's dashboard (QIDI ships it off),
  so a mesh can be loaded after homing and its deviations seen in 3D. The saved layout is kept and put back on
  uninstall.
- Installer: the backup reads all original files from QIDI's package in one pass instead of one pass per file
  (it took very long on a fresh install), and the backup and the install show a progress bar.
- Installer: a Moonraker database entry that did not exist before the install is removed again on uninstall.
- OrcaSlicer profiles: `tools/orca_profiles.py install --apply` stopped with "Could not check whether OrcaSlicer
  is running" on Windows in a non-English language with Python 3.15 (`tasklist` writes in the console code page,
  Python 3.15 reads UTF-8). The list is now read leniently.

## 1.0.0 - 2026-11-14
First release. Tested with a full reflash (eMMC by USB-C, USB updates 1.1.1 -> 02.01 -> 02.04) and an install
from a fresh copy of the project on 14.11.2026.

- Installer: on a freshly flashed printer the folder `/home/qidi/download` does not exist yet, so locking it
  (`firmware-download-guard`) stopped the install half-way - files on the printer, services not restarted.
  The folder is now made before it is locked. Found in the reflash test on 14.11.2026.
- Installer: everything it prints also goes to `logs/<command>-<time>.txt` in the project folder (no password
  in it), so an error is not lost when the window closes. If an install stops after files were written, it now
  says so plainly: run it again or restart the printer before printing.
- Fix in `print-cache-protection`: a print started from the screen's "recently printed" entry (the file with
  the clock icon, the copy in the print cache) was refused and the screen stayed on "Preparing to print... 10%".
  The screen starts that entry as `/.cache/<name>` without copying; the module took only names relative to the
  G-code directory. Such a start now prints the file from the print cache, as QIDI's code does, and full paths
  are taken again, but only inside the G-code directory and the print cache. The log now shows what the screen
  asked for, and a refused start names the file. Tested on the printer.
- Uninstall puts Fluidd's Z direction setting (`fluidd-z-like-screen`) back to the value it had before the install
  (`--from-stock`: QIDI's factory value); before, uninstall left it changed.
- Docs: module count, release status and credits (Klipper, Valve-Oil, n3oney, AFSFigueiredo, ValitovTimur,
  ololonly, QIDI, Codex "Stefan", Claude) updated; rows of the fixes list moved to
  the right sections; Valve-Oil's Max 4 / Plus 5 Box fixes that the Q2's older code does not need are listed.
- New module `probe-retry-fix`: when a probe point's two samples disagree, QIDI re-zeroed the nozzle load cell
  while the nozzle was still pressed on the bed (the next samples then triggered in the air, 2.9 and 5.9 mm in
  this printer's logs) and reset the retry count, so a point that never agreed was probed forever and print
  start hung. The load cell is now re-zeroed after the nozzle lifts, and a point fails after
  `samples_tolerance_retries` tries. Same fix as Valve-Oil for the Max 4 and Plus 5.
- Four small fixes from upstream Klipper (QIDI's Klipper is upstream from August 2024), each checked to be
  missing in 02.04: `mcu-restart-shutdown` (a board that restarts on its own, e.g. a QIDI Box losing power,
  now stops Klipper cleanly - the shutdown code itself failed with an error), `homing-trsync` (two timing
  fixes for homing across two boards, as the Q2 does for Z with the nozzle sensor), `heater-comm-loss-message`
  (a lost board is reported as lost instead of first as a heater error) and `serialqueue-clock-margin`
  (wider margin against a 31-bit clock overflow).
- New module `load-temp-memory` (QIDI_Q2 #26): a filament loaded after a hotter material (e.g. PLA after
  PETG) no longer has to push the old material out at its own, too low temperature (crackling, ground or
  broken filament). The printer remembers the temperature of the material in the nozzle (load, unload, print);
  the push runs at the higher of the two temperatures, the flush after it at the new filament's temperature.
  Unload uses the higher temperature as well. Nothing hotter remembered: as in QIDI's macros.
- New module `box-fan-threshold` (QIDI_Q2 #25): the QIDI Box heater fan threshold (Box temperature above
  which the two heater fans run while the Box is not heating; QIDI: 35 C) can be set with
  `SET_BOX_FAN_TEMP TEMP=40` and is kept across restarts. A change in box.cfg never lasted: the screen
  program writes its own box.cfg template over the file at every start (also in 03.02). The value is kept in
  saved_variables.cfg; QIDI's files are not changed.
- New module `z-home-random-point`: Home All homes Z at a random point within 10 mm of the plate centre instead
  of always the same spot, spreading the nozzle-probe wear on the PEI (only with a fresh bed mesh before every
  print, G29 k=1, QIDI's default).
- New module `moonraker-box-status-merge`: Moonraker keeps the BOX and drying status complete - nested updates
  from QIDI's Klipper are merged instead of replacing whole sub-objects (QIDI's own fix from 03.02; affects the
  QIDI app's 30-second refresh and Moonraker's status diffs).
- New module `dns-fallback-global`: the printer's fallback DNS are 1.1.1.1 and 8.8.8.8, as in QIDI's 03.02
  international package, instead of the Chinese public DNS 114.114.114.114 and 223.5.5.5 that 02.04's network
  hook adds (one line of QIDI's hook changed; installer: new generated-file kind that edits that line and puts it
  back on uninstall, also without a PC backup).
- New module `fluidd-z-like-screen`: Fluidd's Z arrows now mirror the printer's screen - down moves the
  bed down, up moves it up (before, with QIDI's factory setting, Fluidd's down arrow raised the bed towards the
  nozzle). The installer
  sets Fluidd's Z direction setting on the printer (new installer action: one Moonraker database entry,
  set only when different).
- New module `z-home-guard`: "Home Z" on its own (`G28 Z` from Fluidd, QIDI Studio or the console) is refused
  unless X and Y are homed and the nozzle is over the build plate - the Q2 homes Z with the nozzle as the
  probe, and QIDI's own safety (head to the plate centre first) covers only Home All. The head is never moved;
  Home All, printing and QIDI's macros are unchanged.
- Every drying end now lands on the screen's drying settings page: time up (as in stock firmware), Stop on
  the screen and a stop from Fluidd or the console (before: Stop led to the Function list). A Stop usually
  means something is not as you wanted - filament, temperature or time to change - so the settings are the
  useful place to land, not the Function list; "back" from there still leads to the Function list and home.
- A second drying start while a drying runs is refused (console `SET_FILAMENT_DRY`, `prepare_filament_dry`):
  it restarted the drying behind the screen's back, so the screen showed no drying although it ran, and
  `prepare_filament_dry` would home and move the bed during drying. Stop first, then start again - as on
  the screen.
- New module `screen-gradient-cache-off`: the screen's drying Start button no longer stays drawn grey after
  a drying ends. The screen's graphics library (LVGL 8.3) reused a cached colour gradient that was keyed by
  memory address and size only, so the grey (disabled) look could stick to the enabled button. Same in stock
  firmware. The gradient cache is now off (LVGL's own workaround).
- Drying is locked while the printer is busy, like on the screen: the
  Fluidd drying entry shows an in-page notice instead of the window during a print, pause, calibration,
  homing or any running task; `SET_FILAMENT_DRY` and `prepare_filament_dry` refuse to start in that state
  (Klipper's idle_timeout state "Printing"). A drying stop is passed to QIDI only while drying runs, so a
  stop typed during a print can no longer switch the bed and chamber heaters off. A drying started from
  Fluidd opens the screen's drying page through the Function page, so "back" from the drying page
  leads to the Function list, as after a start from the screen.
- New module `screen-drying-countdown-roundup`: the screen's drying time left is rounded up (a 5-minute
  drying shows 05min, 04min ... 01min instead of 04min ... 00min; above one hour whole hours rounded up).
- Drying end: the printer beeps like at the end of a print (`idle-timeout-drying`), and the screen wakes up
  (`screen-drying-autoshow`). A drying start from Fluidd also wakes the screen and the chamber light, which
  then go to sleep by themselves as after one touch.
- Drying start is refused (screen, Fluidd, console) unless the bed is lowered (Z ≥ 190, `prepare_filament_dry`).
  In the Fluidd window Start stays grey with a hint until the bed is lowered, and Stop is grey when nothing
  is drying.
- New module `screen-drying-start-button`: the screen's drying Start button no longer stays grey after a
  screen restart during drying.
- Fluidd drying window: "Lower the bed" also wakes the printer screen and the chamber light (console line
  `q2_wake_screen`), and the Start button is green.
- `idle-timeout-drying`: the idle timeout is set once for the whole drying time instead of every 10 s, so the
  console is no longer flooded with "idle_timeout: Timeout set to 600.00 s".
- New module `screen-drying-autoshow`: the screen wakes up and opens its drying page by itself
  when drying is started from Fluidd.
- New module `fluidd-drying-button`: a "Filament drying" entry in Fluidd's left panel and a window with the
  printer screen's own settings and commands (tested: lower the bed, start, time left, stop).
- New module `screen-drying-layout`: on the screen's drying page the time and temperatures are shown in one
  line instead of overlapping the step list (checked on the screen).

## 0.9.0-rc2 - 2026-11-10
- Installer recognises earlier versions of its own files (`modules/LOCK-history.json`, `previous` edits
  for configuration files) and upgrades them instead of refusing.
- `install.py uninstall --from-stock`: uninstall without the PC backup, using the originals from the
  official package.
- Clearer message when a printer has other modifications (what to do first).
- `install.bat`: guided install for Windows (double-click).
- `screen/README.md`, automatic offline tests on GitHub (Python 3.9 and 3.13), problem-report template.
- Macro comments in English (park-rear-right).

## 0.9.0-rc1 - 2026-11-10
- First public release candidate: 40 modules, installer with backup / plan / install / uninstall,
  OrcaSlicer profiles, recovery guide (EN/PL).
