#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Based on the zram-swap tests of the QIDI Q2 03.02 Tweaked project (same author, GPL).
"""zram-swap: swap in compressed RAM at every start, and a check that the limits of the AI service are in place.

The shell scripts run here on a FAKE /sys, /proc and /run tree in a temporary folder, with stand-ins for systemctl,
logger, mkswap, swapon and swapoff - nothing real is touched. The script tests are skipped on Windows (the scripts are
for the printer's sh); run them in WSL/Linux:  python3 tests/test_zram_swap.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOD = ROOT / "modules" / "zram-swap"
FILES = MOD / "files"
START = FILES / "q2_zram.sh"
CHECK = FILES / "q2_zram_check.sh"

HIGH = "251658240"      # 240M
MAX = "262144000"       # 250M
ZSIZE = "335544320"     # 320M
ZLIMIT = "157286400"    # 150M
PID = "4242"

FAKE_SYSTEMCTL = """#!/bin/sh
echo "$*" >> "$FAKE/systemctl.log"
case "$1" in
  is-active)
    if [ -e "$FAKE/algo_down" ]; then echo inactive; exit 3; fi
    echo active; exit 0 ;;
  show)
    case "$*" in
      *MainPID*) echo "MainPID=$(cat "$FAKE/mainpid")" ;;
      *MemoryHigh*) echo "MemoryHigh=$(cat "$FAKE/prop_high")" ;;
      *MemoryMax*) echo "MemoryMax=$(cat "$FAKE/prop_max")" ;;
    esac
    exit 0 ;;
  set-property)
    if [ -e "$FAKE/setprop_fail" ]; then echo "Failed to set properties" >&2; exit 1; fi
    echo 251658240 > "$FAKE/prop_high"
    [ -e "$FAKE_CG_HIGH" ] && echo 251658240 > "$FAKE_CG_HIGH"
    exit 0 ;;
esac
exit 0
"""
FAKE_LOGGER = """#!/bin/sh
echo "$*" >> "$FAKE/logger.log"
"""
FAKE_MKSWAP = """#!/bin/sh
echo "mkswap $*" >> "$FAKE/swap.log"
[ -e "$FAKE/mkswap_fail" ] && exit 1
exit 0
"""
FAKE_SWAPON = """#!/bin/sh
echo "swapon $*" >> "$FAKE/swap.log"
[ -e "$FAKE/swapon_fail" ] && exit 1
# the real kernel turns "320M" into bytes when it is written; the stand-in does that here (swapon comes after both writes)
for f in disksize mem_limit; do
  v=$(cat "$Z/$f" 2>/dev/null)
  case "$v" in *M) echo $(( ${v%M} * 1048576 )) > "$Z/$f" ;; esac
done
echo "/dev/zram0                              partition       327676  0       100" >> "$PROCSWAPS"
exit 0
"""
FAKE_SWAPOFF = """#!/bin/sh
echo "swapoff $*" >> "$FAKE/swap.log"
exit 0
"""


@unittest.skipIf(sys.platform == "win32", "shell scripts for the printer; run in WSL/Linux")
class Rig(unittest.TestCase):
    """A printer on a tweaked kernel, all in order: every test breaks one thing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.dir = Path(self.tmp.name)
        self.fake = d / "fake"
        self.bin = d / "bin"
        self.sys = d / "sys"
        self.proc = d / "proc"
        self.run_dir = d / "run"
        self.units = d / "units"
        for p in (self.fake, self.bin, self.run_dir, self.units / "algo_app.service.d",
                  self.sys / "block" / "zram0", self.sys / "fs/cgroup/system.slice/algo_app.service",
                  self.proc / PID, self.proc / "sys/vm"):
            p.mkdir(parents=True)
        for name, body in (("systemctl", FAKE_SYSTEMCTL), ("logger", FAKE_LOGGER), ("mkswap", FAKE_MKSWAP),
                           ("swapon", FAKE_SWAPON), ("swapoff", FAKE_SWAPOFF)):
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.cg = self.sys / "fs/cgroup/system.slice/algo_app.service"
        self.w(self.sys / "fs/cgroup/cgroup.controllers", "cpuset cpu memory\n")
        self.w(self.cg / "memory.high", HIGH + "\n")
        self.w(self.cg / "memory.max", MAX + "\n")
        self.w(self.fake / "prop_high", HIGH)
        self.w(self.fake / "prop_max", MAX)
        self.w(self.fake / "mainpid", PID)
        self.w(self.proc / PID / "oom_score_adj", "500\n")
        self.w(self.units / "algo_app.service.d/q2-algo-oom.conf", "[Service]\nOOMScoreAdjust=500\n")
        self.w(self.sys / "block/zram0/disksize", ZSIZE + "\n")
        self.w(self.sys / "block/zram0/mem_limit", ZLIMIT + "\n")
        self.w(self.proc / "swaps", "Filename\t\t\t\tType\t\tSize\tUsed\tPriority\n"
                                    "/dev/zram0                              partition       327676  0       100\n")
        self.w(self.proc / "sys/vm/page-cluster", "3\n")

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def w(path, text):
        Path(path).write_text(text)

    def env(self, **extra):
        e = dict(os.environ, PATH="%s:%s" % (self.bin, os.environ["PATH"]), FAKE=str(self.fake),
                 FAKE_CG_HIGH=str(self.cg / "memory.high"), Z=str(self.sys / "block/zram0"), PROCSWAPS=str(self.proc / "swaps"),
                 Q2_SYS=str(self.sys), Q2_PROC=str(self.proc), Q2_RUN=str(self.run_dir), Q2_UNITS=str(self.units),
                 Q2_ZRAM_WAIT="0")
        e.update(extra)
        return e

    def sh(self, script, *args, **extra):
        r = subprocess.run(["sh", str(script), *args], env=self.env(**extra), capture_output=True, text=True, timeout=60)
        return r

    def log(self, name):
        p = self.fake / name
        return p.read_text().splitlines() if p.exists() else []

    def status(self):
        return (self.run_dir / "q2-zram.status").read_text()

    def read(self, path):
        return Path(path).read_text().strip()


class StartScript(Rig):
    def test_stock_kernel_does_nothing(self):
        import shutil
        shutil.rmtree(self.sys / "block" / "zram0")
        r = self.sh(START, "start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no zram", r.stdout)
        self.assertEqual(self.log("swap.log"), [])
        r = self.sh(START, "stop")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(self.log("swap.log"), [])

    def test_already_active_changes_nothing(self):
        before = self.read(self.sys / "block/zram0/disksize")
        r = self.sh(START, "start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already active", r.stdout)
        self.assertEqual(self.log("swap.log"), [])
        self.assertEqual(self.read(self.sys / "block/zram0/disksize"), before)
        self.assertEqual(self.read(self.proc / "sys/vm/page-cluster"), "3")

    def fresh(self):
        self.w(self.proc / "swaps", "Filename\t\t\t\tType\t\tSize\tUsed\tPriority\n")
        self.w(self.sys / "block/zram0/disksize", "0\n")

    def test_fresh_start_sets_up_320m_with_150m_cap(self):
        self.fresh()
        r = self.sh(START, "start")
        self.assertEqual(r.returncode, 0, r.stderr)
        z = self.sys / "block/zram0"
        self.assertEqual(self.read(z / "disksize"), "335544320")
        self.assertEqual(self.read(z / "mem_limit"), "157286400")
        self.assertEqual(self.read(z / "comp_algorithm"), "lz4")
        self.assertEqual(self.read(self.proc / "sys/vm/page-cluster"), "0")
        self.assertEqual(self.log("swap.log"), ["mkswap /dev/zram0", "swapon -p 100 /dev/zram0"])
        # starting a second time: nothing more happens
        r = self.sh(START, "start")
        self.assertEqual(r.returncode, 0)
        self.assertIn("already active", r.stdout)
        self.assertEqual(len(self.log("swap.log")), 2)

    def test_swapon_failure_is_reported_and_ends(self):
        self.fresh()
        self.w(self.fake / "swapon_fail", "")
        r = self.sh(START, "start")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("swapon failed", r.stdout)

    def test_leftover_device_is_reset_first(self):
        self.fresh()
        self.w(self.sys / "block/zram0/disksize", "1048576\n")
        r = self.sh(START, "start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(self.sys / "block/zram0/reset"), "1")

    def test_stop_turns_swap_off(self):
        r = self.sh(START, "stop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.log("swap.log"), ["swapoff /dev/zram0"])

    def test_usage(self):
        self.assertEqual(self.sh(START, "bogus").returncode, 2)


class CheckScript(Rig):
    def lines(self):
        return self.log("logger.log")

    def assert_silent(self):
        self.assertEqual(self.lines(), [])
        self.assertIn("all in place", self.status())
        self.assertEqual(len(self.status().strip().splitlines()), 1)

    def test_stock_kernel_does_nothing(self):
        import shutil
        shutil.rmtree(self.sys / "block" / "zram0")
        (self.sys / "fs/cgroup/cgroup.controllers").write_text("cpuset cpu\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.log("systemctl.log"), [])
        self.assertEqual(self.log("swap.log"), [])
        self.assertIn("stock kernel", self.status())

    def test_everything_in_place_is_silent(self):
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_silent()
        calls = self.log("systemctl.log")
        self.assertFalse([c for c in calls if c.startswith("set-property")], calls)
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "500")

    def test_wrong_memory_high_is_fixed_once(self):
        self.w(self.cg / "memory.high", "209715200\n")          # QIDI's 200M
        self.w(self.fake / "prop_high", "209715200")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("MemoryHigh", self.lines()[0])
        self.assertIn("fixed", self.lines()[0])
        self.assertNotIn("NOT fixed", self.lines()[0])
        self.assertIn("set-property --runtime algo_app MemoryHigh=240M", self.log("systemctl.log"))
        self.assertEqual(self.read(self.cg / "memory.high"), HIGH)
        self.assertIn("MemoryHigh", self.status())
        self.assertNotIn("all in place", self.status())

    def test_memory_high_read_from_systemd_without_cgroup_file(self):
        (self.cg / "memory.high").unlink()
        (self.cg / "memory.max").unlink()
        self.w(self.fake / "prop_high", "209715200")
        self.w(self.fake / "prop_max", MAX)
        r = self.sh(CHECK, FAKE_CG_HIGH="/nonexistent")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertEqual(self.read(self.fake / "prop_high"), HIGH)

    def test_memory_max_is_never_changed(self):
        self.w(self.cg / "memory.max", "max\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("MemoryMax", self.lines()[0])
        self.assertFalse([c for c in self.log("systemctl.log") if "MemoryMax" in c and c.startswith("set-property")])

    def test_wrong_oom_score_is_written(self):
        self.w(self.proc / PID / "oom_score_adj", "0\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("oom_score_adj", self.lines()[0])
        self.assertIn("fixed", self.lines()[0])
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "500")

    def test_oom_value_comes_from_our_module(self):
        self.w(self.units / "algo_app.service.d/q2-algo-oom.conf", "[Service]\nOOMScoreAdjust=300\n")
        self.sh(CHECK)
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "300")

    def test_no_oom_module_means_no_oom_check(self):
        (self.units / "algo_app.service.d/q2-algo-oom.conf").unlink()
        self.w(self.proc / PID / "oom_score_adj", "0\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_silent()
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "0")

    def test_zram_not_in_swaps_is_started(self):
        self.w(self.proc / "swaps", "Filename\t\t\t\tType\t\tSize\tUsed\tPriority\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("swap", self.lines()[0])
        self.assertIn("fixed", self.lines()[0])
        self.assertNotIn("NOT fixed", self.lines()[0])
        self.assertIn("swapon -p 100 /dev/zram0", self.log("swap.log"))
        self.assertIn("/dev/zram0", (self.proc / "swaps").read_text())

    def test_zram_that_cannot_be_started_is_reported_not_fatal(self):
        self.w(self.proc / "swaps", "Filename\t\t\t\tType\t\tSize\tUsed\tPriority\n")
        self.w(self.fake / "swapon_fail", "")
        self.w(self.proc / PID / "oom_score_adj", "0\n")            # a second problem, must still be handled
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 2, self.lines())
        self.assertTrue(any("NOT fixed" in l for l in self.lines()))
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "500")

    def test_wrong_ram_cap_is_written(self):
        self.w(self.sys / "block/zram0/mem_limit", "100663296\n")   # 96M
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("mem_limit", self.lines()[0])
        self.assertIn("(fixed)", self.lines()[0])
        self.assertEqual(self.read(self.sys / "block/zram0/mem_limit"), ZLIMIT)

    def test_ram_cap_is_read_from_mm_stat_when_mem_limit_cannot_be_read(self):
        # v6 kernel: mem_limit is write-only; the limit is the 4th number of mm_stat. The file here
        # holds a wrong value on purpose, so only a check that reads mm_stat stays silent.
        self.w(self.sys / "block/zram0/mem_limit", "1\n")
        self.w(self.sys / "block/zram0/mm_stat", "36564992 12787803 13762560 %s 13762560 164 292 59\n" % ZLIMIT)
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.read(self.sys / "block/zram0/mem_limit"), "1")  # nothing was rewritten

    def test_wrong_size_is_reported_and_left_alone(self):
        self.w(self.sys / "block/zram0/disksize", "201326592\n")    # 192M
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("NOT fixed", self.lines()[0])
        self.assertEqual(self.log("swap.log"), [])                  # no swapoff, no new swapon
        self.assertEqual(self.read(self.sys / "block/zram0/disksize"), "201326592")

    def test_wrong_priority_is_reported_and_left_alone(self):
        self.w(self.proc / "swaps", "Filename\t\t\t\tType\t\tSize\tUsed\tPriority\n"
                                    "/dev/zram0                              partition       327676  0       -2\n")
        r = self.sh(CHECK)
        self.assertEqual(len(self.lines()), 1, self.lines())
        self.assertIn("priority", self.lines()[0])
        self.assertIn("NOT fixed", self.lines()[0])
        self.assertEqual(self.log("swap.log"), [])

    def test_failing_fix_does_not_stop_the_other_checks(self):
        self.w(self.cg / "memory.high", "209715200\n")
        self.w(self.fake / "prop_high", "209715200")
        self.w(self.fake / "setprop_fail", "")
        self.w(self.proc / PID / "oom_score_adj", "0\n")
        self.w(self.sys / "block/zram0/mem_limit", "100663296\n")
        r = self.sh(CHECK)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 3, self.lines())
        self.assertTrue(any("MemoryHigh" in l and "NOT fixed" in l for l in self.lines()))
        self.assertEqual(self.read(self.proc / PID / "oom_score_adj"), "500")
        self.assertEqual(self.read(self.sys / "block/zram0/mem_limit"), ZLIMIT)
        self.assertEqual(len(self.status().strip().splitlines()), 4)  # headline + one line each

    def test_algo_app_not_running_is_reported_after_the_time_limit(self):
        self.w(self.fake / "algo_down", "")
        self.w(self.sys / "block/zram0/mem_limit", "100663296\n")
        r = self.sh(CHECK, Q2_ZRAM_WAIT="2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.lines()), 2, self.lines())
        self.assertTrue(any("algo_app" in l and "not running" in l for l in self.lines()))
        self.assertEqual(self.read(self.sys / "block/zram0/mem_limit"), ZLIMIT)  # zram part still done

    def test_waits_for_algo_app_to_come_up(self):
        self.w(self.fake / "algo_down", "")
        p = subprocess.Popen(["sh", "-c", "sleep 1; rm -f %s" % (self.fake / "algo_down")])
        r = self.sh(CHECK, Q2_ZRAM_WAIT="10")
        p.wait()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_silent()

    def test_never_kills_stops_or_restarts_anything(self):
        self.w(self.cg / "memory.high", "209715200\n")
        self.w(self.fake / "prop_high", "209715200")
        self.w(self.proc / PID / "oom_score_adj", "0\n")
        self.w(self.fake / "algo_down", "")
        self.sh(CHECK, Q2_ZRAM_WAIT="2")
        for call in self.log("systemctl.log"):
            self.assertFalse(re.match(r"(restart|stop|kill|reload|try-restart|disable|mask)\b", call), call)
        self.assertEqual([c for c in self.log("swap.log") if c.startswith("swapoff")], [])

    def test_status_file_is_replaced_each_time(self):
        self.w(self.cg / "memory.high", "209715200\n")
        self.w(self.fake / "prop_high", "209715200")
        self.sh(CHECK)
        self.assertNotIn("all in place", self.status())
        self.sh(CHECK)                                               # now fixed
        self.assertIn("all in place", self.status())
        self.assertEqual([p.name for p in self.run_dir.iterdir()], ["q2-zram.status"])


class ModuleDefinition(unittest.TestCase):
    def setUp(self):
        self.m = json.loads((MOD / "module.json").read_text(encoding="utf-8"))

    def test_default_on_files_and_actions(self):
        self.assertTrue(self.m.get("default", True))
        self.assertNotIn("question", self.m)
        self.assertEqual(sorted(self.m["files"]), [
            "/etc/systemd/system/algo_app.service.d/q2-algo-memory.conf",
            "/etc/systemd/system/q2-zram-check.service",
            "/etc/systemd/system/q2-zram.service",
            "/usr/local/lib/q2-zram/q2_zram.sh",
            "/usr/local/lib/q2-zram/q2_zram_check.sh"])
        for spec in self.m["files"].values():
            self.assertNotIn("edits", spec)
            self.assertTrue((MOD / spec["source"]).is_file())
        self.assertEqual(self.m["actions"], [["systemctl", "daemon-reload"],
                                             ["systemctl", "enable", "--now", "q2-zram.service"],
                                             ["systemctl", "enable", "--now", "q2-zram-check.service"]])
        self.assertEqual(self.m["restart"], ["algo_app"])

    def test_order_is_free(self):
        mine = [m for m in ROOT.glob("modules/*/module.json") if m.parent.name != "zram-swap"]
        others = {json.loads(p.read_text(encoding="utf-8")).get("order") for p in mine}
        self.assertNotIn(self.m["order"], others)

    def test_module_files_have_unix_line_endings(self):
        for f in MOD.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"\r", f.read_bytes(), f)

    def test_memory_high_dropin(self):
        conf = (FILES / "q2-algo-memory.conf").read_text(encoding="utf-8")
        self.assertRegex(conf, r"(?m)^\[Service\]\nMemoryHigh=240M$")
        self.assertNotIn("MemoryMax", re.sub(r"(?m)^#.*$", "", conf))  # QIDI's hard limit is left alone

    def test_defaults_agree_in_both_scripts(self):
        start = START.read_text(encoding="utf-8")
        check = CHECK.read_text(encoding="utf-8")
        for text in (start, check):
            self.assertIn("${Q2_ZRAM_SIZE:-320M}", text)
            self.assertIn("${Q2_ZRAM_MEMLIMIT:-150M}", text)
        self.assertIn("-p 100", start)
        self.assertIn("100", check)

    def test_no_emmc_and_no_files_written(self):
        for text in (START.read_text(encoding="utf-8"), CHECK.read_text(encoding="utf-8")):
            self.assertNotRegex(text, r"mmcblk|/dev/block|dd if|mkfs|swapfile")
        # the start script writes only these sysfs/proc files
        s = START.read_text(encoding="utf-8")
        written = set(re.findall(r"> *\$Z/(\w+)", s)) | set(re.findall(r"> *\$PROCD/sys/([\w/-]+)", s))
        self.assertEqual(written, {"reset", "comp_algorithm", "disksize", "mem_limit", "vm/page-cluster"})

    def test_check_never_restarts_or_kills(self):
        check = re.sub(r"(?m)^\s*#.*$", "", CHECK.read_text(encoding="utf-8"))
        self.assertNotRegex(check, r"systemctl\s+(restart|stop|kill|reload|try-restart|disable|mask)|\bkill\b|pkill|reboot")
        self.assertNotRegex(check, r"set-property(?![^\n]*--runtime)")

    def test_units(self):
        unit = (FILES / "q2-zram.service").read_text(encoding="utf-8")
        self.assertIn("Type=oneshot", unit)
        self.assertIn("RemainAfterExit=yes", unit)
        self.assertIn("Before=algo_app.service klipper.service moonraker.service", unit)
        self.assertRegex(unit, r"(?m)^TimeoutStartSec=\d+$")
        self.assertRegex(unit, r"(?m)^TimeoutStopSec=\d+$")
        chk = (FILES / "q2-zram-check.service").read_text(encoding="utf-8")
        self.assertIn("After=q2-zram.service algo_app.service", chk)
        self.assertNotIn("Type=oneshot", chk)                        # must not hold the boot while it waits for the AI service
        self.assertIn("RemainAfterExit=yes", chk)                    # else the installer thinks it is not running
        self.assertRegex(chk, r"(?m)^RuntimeMaxSec=\d+$")
        self.assertNotRegex(chk, r"(?m)^(Before|Requires|BindsTo)=")  # nothing waits for it, it needs nothing


class InstallOnFakePrinter(unittest.TestCase):
    """The installer puts the five files in (the drop-in folder is shared with other modules), enables both services,
    restarts the AI service, and an uninstall takes everything out again."""

    def test_install_then_uninstall(self):
        sys.path.insert(0, str(ROOT / "tools"))
        sys.path.insert(0, str(ROOT / "tests"))
        import build
        import firmware
        import install
        from test_install import FakePrinter
        mods = [m for m in build.load_modules() if m["id"] in ("zram-swap", "algo-app-oom-priority", "algo-app-malloc")]
        self.assertEqual(len(mods), 3)
        saved = (firmware.load_index, firmware.extract, firmware.extract_many)
        firmware.load_index = lambda: {"files": {}}
        tmp = tempfile.TemporaryDirectory()
        try:
            printer = FakePrinter({})
            built = build.build(mods, stock_reader=lambda p: b"")
            changes = install.plan(printer, mods, built=built)
            backup = install.do_install(printer, mods, changes, "1.2.3.4", backups=Path(tmp.name))
            for path in json.loads((MOD / "module.json").read_text(encoding="utf-8"))["files"]:
                self.assertIsNotNone(printer.read(path), path)
            self.assertIn("/etc/systemd/system/algo_app.service.d/q2-algo-memory.conf", printer.files)
            self.assertIn("/etc/systemd/system/algo_app.service.d/q2-algo-oom.conf", printer.files)  # neighbours stay apart
            self.assertIn(["systemctl", "enable", "--now", "q2-zram.service"], printer.actions)
            self.assertIn(["systemctl", "enable", "--now", "q2-zram-check.service"], printer.actions)
            self.assertIn("algo_app", printer.restarts)
            self.assertEqual(install.plan(printer, mods, built=built), [])
            install.do_uninstall(printer, backup)
            self.assertEqual(printer.files, {})
            self.assertIn(["systemctl", "disable", "--now", "q2-zram-check.service"], printer.actions)
            self.assertIn(["systemctl", "disable", "--now", "q2-zram.service"], printer.actions)
        finally:
            firmware.load_index, firmware.extract, firmware.extract_many = saved
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
