#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Q2 tweaked - phone notifications: seconds left of the running print, from the slicer's estimate.
#
#   q2_notify_eta.py <print time so far in seconds>
#   q2_notify_eta.py --weight <filament used so far in mm>
#   q2_notify_eta.py --layers     -> the layer count of the file that is printing
#   q2_notify_eta.py --end        -> "status<TAB>grams<TAB>millimetres" of the print that has just ended (Moonraker's history)
#
# Time left: prints (estimated_time of the print file from Moonraker) - (print time so far), never below 0 - the same number the
# printer screen shows up to 50 % progress. Prints nothing when there is no estimate or Moonraker does not answer;
# the caller then uses its own extrapolation.
# Weight: prints the whole grams of filament used = the slicer's weight of the print file (filament_weight_total) in
# proportion to the length used (filament_total), never more than the slicer's weight (purge lines); nothing without those
# numbers.
# Layers: read from the start of the print file (in a .gcode.3mf the G-code of the printed plate): the number of
# SET_PRINT_STATS_INFO TOTAL_LAYER=N (what the printer and the later messages show), else the slicer's header
# "; total layer number: N" (OrcaSlicer, QIDI Studio). At the start of a print Klipper does not know the number yet, and
# Moonraker's metadata has none for a .gcode.3mf. Only the first 256 KB are read. Prints nothing without those lines.
# Never fails and never waits long (3 s per request).
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile

BASE = os.environ.get("Q2_MOONRAKER", "http://127.0.0.1:7125")
HEAD = 262144   # bytes of the print file that are read for the layer count (a picture can stand before the lines)


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=3) as r:
        return json.load(r)["result"]


def metadata():
    name = get("/printer/objects/query?print_stats")["status"]["print_stats"]["filename"]
    return name, get("/server/files/metadata?filename=" + urllib.parse.quote(name))


def last_job():
    """The newest finished job of Moonraker's history (status, whole grams or '', whole millimetres), or None. On the QIDI
    printer print_stats is wiped the moment a print ends (state standby, no file name, no counters) and a finished print looks
    like a cancelled one; the history has the truth. Waits a little for a job that is still being written, and ignores a
    job that ended more than 10 minutes ago (the history of an earlier print)."""
    tries = int(os.environ.get("Q2_NOTIFY_END_TRIES", "8"))
    pause = float(os.environ.get("Q2_NOTIFY_END_PAUSE", "1"))
    for i in range(tries):
        try:
            jobs = get("/server/history/list?limit=1&order=desc")["jobs"]
            job = jobs[0] if jobs else None
            if job and job.get("status") != "in_progress" and time.time() - float(job.get("end_time") or 0) < 600:
                used = float(job.get("filament_used") or 0)
                meta = job.get("metadata") or {}
                grams = ""
                try:
                    total, weight = float(meta["filament_total"]), float(meta["filament_weight_total"])
                    if total > 0 and weight > 0:
                        grams = "%d" % round(weight * min(used / total, 1.0))
                except (KeyError, TypeError, ValueError):
                    pass
                return str(job["status"]), grams, "%d" % used
        except Exception:
            pass
        if i + 1 < tries:
            time.sleep(pause)
    return None


def layer_count():
    card = get("/printer/objects/query?virtual_sdcard")["status"]["virtual_sdcard"]
    path = card["file_path"]
    if path.lower().endswith(".3mf"):
        with zipfile.ZipFile(path) as archive:
            with archive.open("Metadata/plate_%d.gcode" % int(card.get("plate_index") or 1)) as f:
                head = f.read(HEAD)
    else:
        with open(path, "rb") as f:
            head = f.read(HEAD)
    # first the command that will tell the printer the total, then the slicer's header
    for line in (rb"^[ \t]*SET_PRINT_STATS_INFO[ \t][^;\n]*?TOTAL_LAYER=(\d+)",
                 rb"^;[ \t]*total layer number[ \t]*:[ \t]*(\d+)"):
        found = re.search(line, head, re.M)
        if found and int(found.group(1)) > 0:
            return int(found.group(1))
    return None


def main():
    try:
        if sys.argv[1] == "--layers":
            count = layer_count()
            if count:
                print(count)
            return
        if sys.argv[1] == "--end":
            job = last_job()
            if job:
                print("\t".join(job))
            return
        weight = sys.argv[1] == "--weight"
        value = float(sys.argv[-1])
        name, meta = metadata()
        if weight:
            total, grams = float(meta["filament_total"]), float(meta["filament_weight_total"])
            if name and total > 0 and grams > 0:
                print("%d" % round(grams * min(value / total, 1.0)))
        elif name and meta["estimated_time"] and float(meta["estimated_time"]) > 0:
            print(max(0, int(float(meta["estimated_time"])) - int(value)))
    except Exception:
        pass


main()
