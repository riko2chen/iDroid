#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# One active panel, one host lifetime. Enable --trace-frames before boot.
set -euo pipefail
case ${1:-} in
    duo-inner|duo-cover-gpu) ;;
    *) echo "usage: $0 duo-inner|duo-cover-gpu [420|850|1350]" >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
host=files/duo/gpu-host.log
pid=$(adb shell pidof dev.idroid.panel)
start=$(adb shell run-as dev.idroid.panel stat -c %s "$host")
IDROID_TRACE_GLASS=1 bash app-drag.sh "$@" >"$work/drag"
grep -v '^sf: ns=' "$work/drag"
sleep .5  # include trailing present callbacks
test "$pid" = "$(adb shell pidof dev.idroid.panel)" || { echo "Panel restarted" >&2; exit 1; }
adb shell "run-as dev.idroid.panel tail -c +$((start+1)) $host" >"$work/host"
grep -q 'delivery: seq=' "$work/host" || { echo "No delivery trace. Check --trace-frames." >&2; exit 1; }
adb logcat -b main --pid="$pid" -t 30000 -v raw -s iDroid:I >"$work/panel"
python3 duo_glass.py "$work/host" "$work/panel" "$work/drag"
