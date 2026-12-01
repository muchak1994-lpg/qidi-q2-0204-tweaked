#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# q2-zram check: run by systemd after algo_app is up (q2-zram-check.service). It looks at three things and fixes
# what is safe to fix:
#   1. algo_app MemoryHigh is 240M (a runtime "systemctl set-property --runtime" fixes it); MemoryMax is only reported.
#   2. the oom_score_adj of the running algo_app is what the module algo-app-oom-priority sets (read from its drop-in
#      file; systemd applies it when the service starts; a wrong value of the running process is written again).
#   3. zram0 is swap with the configured size, RAM cap and priority 100 (not active: started; wrong RAM cap: written;
#      wrong size or priority: only reported - that would need a swapoff).
# Silence = all in place. One line per problem goes to the journal (tag q2-zram) and into /run/q2-zram.status.
# It never stops, restarts or kills anything. On the stock kernel (no zram, no memory controller) it does nothing.
# The paths come from variables only so that the tests can run this on a fake /sys, /proc and /run.
SYSD=${Q2_SYS:-/sys}
PROCD=${Q2_PROC:-/proc}
RUND=${Q2_RUN:-/run}
UNITS=${Q2_UNITS:-/etc/systemd/system}
CG=${Q2_CGROUP:-$SYSD/fs/cgroup}
HERE=$(dirname "$0")
SIZE=${Q2_ZRAM_SIZE:-320M}
MEMLIMIT=${Q2_ZRAM_MEMLIMIT:-150M}
HIGH=${Q2_ALGO_MEMORY_HIGH:-240M}
MAX=${Q2_ALGO_MEMORY_MAX:-250M}
WAIT=${Q2_ZRAM_WAIT:-60}          # seconds to wait for algo_app to be active
Z=$SYSD/block/zram0
STATUS=$RUND/q2-zram.status
TMP=$STATUS.tmp.$$
PROBLEMS=$TMP.problems

bounded() { if command -v timeout >/dev/null 2>&1; then timeout 20 "$@"; else "$@"; fi; }

tobytes() {
  case "$1" in
    *[Gg]) echo $(( ${1%?} * 1073741824 )) ;;
    *[Mm]) echo $(( ${1%?} * 1048576 )) ;;
    *[Kk]) echo $(( ${1%?} * 1024 )) ;;
    *) echo "$1" ;;
  esac
}

# one problem: one line in the journal and one in the status file
say() {
  logger -t q2-zram "$*" 2>/dev/null
  printf '%s\n' "$*" >> "$PROBLEMS"
}

finish() {
  mkdir -p "$RUND" 2>/dev/null
  stamp=$(date '+%F %T' 2>/dev/null)
  if [ -s "$PROBLEMS" ]; then
    { echo "q2-zram check $stamp: $(wc -l < "$PROBLEMS" | tr -d ' ') problem(s)"; cat "$PROBLEMS"; } > "$TMP"
  else
    echo "q2-zram check $stamp: ${1:-all in place}" > "$TMP"
  fi
  mv -f "$TMP" "$STATUS" 2>/dev/null
  rm -f "$PROBLEMS"
  exit 0
}

mkdir -p "$RUND" 2>/dev/null
: > "$PROBLEMS"

HAS_ZRAM=0; [ -d "$Z" ] && HAS_ZRAM=1
HAS_MEM=0; grep -qw memory "$CG/cgroup.controllers" 2>/dev/null && HAS_MEM=1
if [ $HAS_ZRAM = 0 ] && [ $HAS_MEM = 0 ]; then
  finish "stock kernel (no zram, no memory controller): nothing to check"
fi

# ---------------------------------------------------------------- zram
if [ $HAS_ZRAM = 1 ]; then
  swaps=$PROCD/swaps
  if ! grep -q '^/dev/zram0 ' "$swaps" 2>/dev/null; then
    bounded sh "$HERE/q2_zram.sh" start >/dev/null 2>&1
    if grep -q '^/dev/zram0 ' "$swaps" 2>/dev/null; then
      say "zram swap was not active; it was started now (fixed)"
    else
      say "zram swap is not active and could not be started (NOT fixed)"
    fi
  fi
  # On the v6 kernel mem_limit is write-only (reading it gives "Permission denied"); the limit
  # is the 4th number of mm_stat. Older/other kernels: fall back to reading mem_limit.
  readlimit() {
    v=$(awk 'NF>=4{print $4; exit}' "$Z/mm_stat" 2>/dev/null)
    [ -n "$v" ] || v=$(cat "$Z/mem_limit" 2>/dev/null)
    echo "$v"
  }
  if grep -q '^/dev/zram0 ' "$swaps" 2>/dev/null; then
    want=$(tobytes "$SIZE"); have=$(cat "$Z/disksize" 2>/dev/null)
    if [ "$have" != "$want" ]; then
      say "zram0 size is $have bytes, expected $want ($SIZE) (NOT fixed: changing it needs a swapoff; restart the printer)"
    fi
    want=$(tobytes "$MEMLIMIT"); have=$(readlimit)
    if [ "$have" != "$want" ]; then
      echo "$want" > "$Z/mem_limit" 2>/dev/null
      now=$(readlimit)
      if [ "$now" = "$want" ]; then
        say "zram0 mem_limit (RAM cap) was $have bytes, expected $want ($MEMLIMIT) (fixed)"
      else
        say "zram0 mem_limit (RAM cap) is $have bytes, expected $want ($MEMLIMIT) (NOT fixed)"
      fi
    fi
    prio=$(awk '$1=="/dev/zram0"{print $5; exit}' "$swaps" 2>/dev/null)
    if [ "$prio" != "100" ]; then
      say "zram0 swap priority is $prio, expected 100 (NOT fixed: changing it needs a swapoff; restart the printer)"
    fi
  fi
fi

# ---------------------------------------------------------------- algo_app (needs the memory controller)
if [ $HAS_MEM = 1 ]; then
  up=0; waited=0
  while :; do
    [ "$(bounded systemctl is-active algo_app 2>/dev/null)" = "active" ] && { up=1; break; }
    [ "$waited" -ge "$WAIT" ] && break
    sleep 2; waited=$((waited + 2))
  done
  if [ $up = 0 ]; then
    say "algo_app is not running (waited ${WAIT} s): its memory limit and oom_score_adj were not checked"
  else
    # the value the kernel really uses; systemd's own idea of it when the cgroup file cannot be read
    limit() {  # $1: cgroup file, $2: systemd property
      f=$CG/system.slice/algo_app.service/$1
      if [ -r "$f" ]; then cat "$f" 2>/dev/null; else bounded systemctl show -p "$2" algo_app 2>/dev/null | sed -n "s/^$2=//p"; fi
    }
    want=$(tobytes "$HIGH"); have=$(limit memory.high MemoryHigh)
    if [ "$have" != "$want" ]; then
      bounded systemctl set-property --runtime algo_app "MemoryHigh=$HIGH" >/dev/null 2>&1
      now=$(limit memory.high MemoryHigh)
      if [ "$now" = "$want" ]; then
        say "algo_app MemoryHigh was $have, expected $want ($HIGH) (fixed until the next restart of the service)"
      else
        say "algo_app MemoryHigh is $have, expected $want ($HIGH) (NOT fixed)"
      fi
    fi
    want=$(tobytes "$MAX"); have=$(limit memory.max MemoryMax)
    if [ "$have" != "$want" ]; then
      say "algo_app MemoryMax is $have, expected $want ($MAX) (NOT changed: this check leaves MemoryMax alone)"
    fi

    # oom_score_adj: the number comes from the drop-in of the module algo-app-oom-priority; without that module there is nothing to check
    want=$(sed -n 's/^OOMScoreAdjust=\(-\{0,1\}[0-9][0-9]*\)[[:space:]]*$/\1/p' "$UNITS/algo_app.service.d/q2-algo-oom.conf" 2>/dev/null | tail -n 1)
    if [ -n "$want" ]; then
      pid=$(bounded systemctl show -p MainPID algo_app 2>/dev/null | sed -n 's/^MainPID=//p')
      case "$pid" in
        ''|*[!0-9]*|0) say "algo_app has no main process id, oom_score_adj was not checked" ;;
        *)
          f=$PROCD/$pid/oom_score_adj
          have=$(cat "$f" 2>/dev/null)
          if [ "$have" != "$want" ]; then
            echo "$want" > "$f" 2>/dev/null
            now=$(cat "$f" 2>/dev/null)
            if [ "$now" = "$want" ]; then
              say "algo_app oom_score_adj was $have, expected $want (fixed until the next restart of the service)"
            else
              say "algo_app oom_score_adj is $have, expected $want (NOT fixed)"
            fi
          fi ;;
      esac
    fi
  fi
fi

finish
