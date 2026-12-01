#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 muchak1994-lpg (QIDI Q2 02.04 Tweaked) - with Claude (Anthropic)
# Based on q2_zram.sh of the QIDI Q2 03.02 Tweaked project (same author, GPL).
# q2-zram: swap in compressed RAM (zram). Needs a kernel with CONFIG_SWAP and CONFIG_ZRAM (the Q2 tweaked "v6" kernel).
# On the stock kernel there is no /sys/block/zram0, so this does nothing and exits cleanly.
# Never touches the eMMC: the swap lives in RAM, compressed (lz4). Everything is undone by a restart.
# Safe to run twice: when zram0 is already swap it changes nothing. Every step is a single write or a short command.
# The paths come from variables only so that the tests can run this on a fake /sys and /proc.
SYSD=${Q2_SYS:-/sys}
PROCD=${Q2_PROC:-/proc}
Z=$SYSD/block/zram0
SIZE=${Q2_ZRAM_SIZE:-320M}        # size of the swap device (uncompressed); about 3x less RAM is really used
MEMLIMIT=${Q2_ZRAM_MEMLIMIT:-150M} # hard cap on the RAM the compressed data may use

# a command that must not hang: 20 s at most (when "timeout" exists)
bounded() { if command -v timeout >/dev/null 2>&1; then timeout 20 "$@"; else "$@"; fi; }

case "$1" in
  start)
    [ -d "$Z" ] || { echo "q2-zram: no zram in this kernel, nothing to do"; exit 0; }
    [ -e "$PROCD/swaps" ] || { echo "q2-zram: kernel has no swap support, nothing to do"; exit 0; }
    if grep -q '^/dev/zram0 ' "$PROCD/swaps"; then echo "q2-zram: already active"; exit 0; fi
    # a leftover, not yet active device must be reset before it can be sized again
    [ "$(cat $Z/disksize 2>/dev/null)" = "0" ] || echo 1 > $Z/reset 2>/dev/null
    echo lz4 > $Z/comp_algorithm 2>/dev/null || echo "q2-zram: lz4 not available, using the default"
    echo "$SIZE" > $Z/disksize || { echo "q2-zram: cannot set size"; exit 1; }
    echo "$MEMLIMIT" > $Z/mem_limit 2>/dev/null
    bounded mkswap /dev/zram0 >/dev/null || { echo "q2-zram: mkswap failed"; exit 1; }
    # priority 100: always used before any other swap; page-cluster 0: read back one page at a time (right for RAM swap)
    bounded swapon -p 100 /dev/zram0 || { echo "q2-zram: swapon failed"; exit 1; }
    echo 0 > $PROCD/sys/vm/page-cluster 2>/dev/null
    echo "q2-zram: $SIZE swap on zram0 (RAM cap $MEMLIMIT)"
    ;;
  stop)
    [ -d "$Z" ] || exit 0
    if grep -q '^/dev/zram0 ' "$PROCD/swaps" 2>/dev/null; then bounded swapoff /dev/zram0 || { echo "q2-zram: swapoff failed (not enough free RAM?), leaving it on"; exit 1; }; fi
    echo 1 > $Z/reset 2>/dev/null
    echo "q2-zram: off"
    ;;
  *)
    echo "usage: $0 start|stop"; exit 2
    ;;
esac
exit 0
