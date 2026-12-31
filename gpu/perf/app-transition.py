#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure guest app transitions from the iDroid SurfaceFlinger layer."""

import argparse
from pathlib import Path
import re
import shlex
import statistics
import subprocess

from present import MAX_INT64


CAPTURE = r"""
set -e
die() { echo "app-transition: $*" >&2; exit 1; }
focused() {
    dumpsys window | grep -aF mCurrentFocus | grep -qE 'dev[.]idroid[.]panel/(dev[.]idroid[.]panel)?[.]MainActivity([ }]|$)' ||
        die "iDroid MainActivity is not in front"
}
focused
layers=$(dumpsys SurfaceFlinger --list)
if [ -z "$layer" ]; then
    layer=$(printf '%s\n' "$layers" | grep -oE 'iDroid panel#[0-9]+' | sort -u)
    [ "$(printf '%s\n' "$layer" | grep -c .)" = 1 ] ||
        die "expected exactly one iDroid GPU layer; specify --layer"
else
    printf '%s\n' "$layers" | grep -qF -- "$layer" ||
        die "requested layer was not found"
fi
size=$(wm size | awk '/size: [0-9]+x[0-9]+$/ { s=$NF } END { print s }')
width=${size%x*}
height=${size#*x}
[ -n "$width" ] && [ "$height" -gt "$width" ] || die "expected portrait display"
point() {
    [ "$1" -lt "$width" ] && [ "$2" -lt "$height" ] ||
        die "coordinates $1,$2 fall outside ${width}x${height}"
}
point "$tap_x" "$tap_y"
if [ "$action" = swipe ]; then
    point "$exit_x1" "$exit_y1"
    point "$exit_x2" "$exit_y2"
fi
echo "@@ layer $layer"
transition() {
    name=$1
    shift
    echo "@@ phase $name"
    focused
    # The lab may wait for a quiescent pair before issuing a single input.
    # The analyzer still rejects activity in that pair after the retry limit.
    previous=$(dumpsys SurfaceFlinger --latency "$layer")
    remaining=${quiet_retries:-0}
    while :; do
        sleep 0.15
        focused
        current=$(dumpsys SurfaceFlinger --latency "$layer")
        if [ "$previous" = "$current" ] || [ "$remaining" = 0 ]; then break; fi
        previous=$current
        remaining=$((remaining - 1))
    done
    printf '@@ quiet\n%s\n@@ baseline\n%s\n' "$previous" "$current"
    if [ -n "$clock" ]; then
        stamp=$("$clock") || die "the device clock helper failed"
        case "$stamp" in ''|0|*[!0-9]*) die "expected one CLOCK_MONOTONIC nanosecond integer";; esac
        echo "@@ input_ns $stamp"
    fi
    # Sample during the input too, including while a swipe is still in progress.
    "$@" &
    pid=$!
    elapsed=0
    while [ "$elapsed" -lt "$window" ]; do
        step=$((window - elapsed))
        if [ "$step" -gt 150 ]; then step=150; fi
        sleep "$(printf '0.%03d' "$step")"
        last=$(dumpsys SurfaceFlinger --latency "$layer")
        printf '@@ sample\n%s\n' "$last"
        elapsed=$((elapsed + step))
    done
    wait "$pid" || die "$name input failed"
    # Retain *every* extra post-input sample, including stalls.
    remaining=${quiet_retries:-0}
    while :; do
        sleep 0.15
        next=$(dumpsys SurfaceFlinger --latency "$layer")
        if [ "$next" = "$last" ] || [ "$remaining" = 0 ]; then break; fi
        printf '@@ sample\n%s\n' "$next"
        last=$next
        remaining=$((remaining - 1))
    done
    printf '@@ settled\n%s\n' "$next"
    focused
    echo "@@ finished"
}
if [ "$action" != exit_only ]; then transition open input tap "$tap_x" "$tap_y"; fi
case "$action" in
  back|exit_only) transition exit input keyevent KEYCODE_BACK ;;
  swipe) transition exit input swipe "$exit_x1" "$exit_y1" "$exit_x2" "$exit_y2" "$exit_ms" ;;
esac
"""


def phases(lines):
    """Read labeled snapshots while preserving the original SF triplets."""
    phase = snapshots = rows = started = None
    for line in lines:
        if line.startswith("@@ "):
            marker, _, value = line[3:].strip().partition(" ")
            if marker == "phase":
                if phase is not None:
                    raise ValueError(f"{phase}: capture stopped early")
                phase, snapshots = value, []
            elif marker == "finished":
                if phase is None:
                    raise ValueError("unexpected end of capture")
                yield phase, snapshots, started
                phase = snapshots = rows = started = None
            elif marker == "input_ns":
                if not snapshots or snapshots[-1][0] != "baseline" or started is not None or not re.fullmatch(
                    r"[0-9]+", value
                ) or not 0 < int(value) < MAX_INT64:
                    raise ValueError(f"{phase}: invalid input clock marker")
                started = int(value)
                rows = None
            elif marker in ("quiet", "baseline", "sample", "settled") and snapshots is not None:
                rows = []
                snapshots.append((marker, rows))
            elif marker != "layer":
                raise ValueError(f"unexpected marker {marker!r}")
        elif line.strip() and rows is not None:
            rows.append(line)
    if phase is not None:
        raise ValueError(f"{phase}: capture stopped early")


def snapshot(rows):
    if not rows or not re.fullmatch(r"\s*\d+\s*", rows[0]) or not int(rows[0]):
        raise ValueError("SurfaceFlinger returned no layer timing header")
    presented = set()
    for line in rows[1:]:
        fields = line.split()
        if len(fields) != 3 or not all(field.isascii() and field.isdecimal() for field in fields):
            raise ValueError("unexpected SurfaceFlinger timing row")
        requested, actual, ready = map(int, fields)
        if all(0 < time < MAX_INT64 for time in (requested, actual, ready)):
            presented.add((actual, ready))
    return presented


def latest(frames):
    return max((actual for actual, _ in frames), default=0)


def has_new_buffer(previous, current, started=0):
    cutoff = max(latest(previous), started)
    ready_before = {ready for _, ready in previous}
    return any(actual > cutoff and ready > started and ready not in ready_before for actual, ready in current)


def transition_frames(snapshots, started=None):
    markers = [marker for marker, _ in snapshots]
    if markers[:2] != ["quiet", "baseline"] or markers[-1:] != ["settled"] or not markers[2:-1] or any(
        marker != "sample" for marker in markers[2:-1]
    ):
        raise ValueError("missing pre-input, active or settled snapshots")

    quiet, baseline, *active, settled = [snapshot(rows) for _, rows in snapshots]
    cutoff = latest(baseline)
    if started is not None and started < cutoff:
        raise ValueError("input clock precedes the baseline presentation; use Android CLOCK_MONOTONIC")
    if has_new_buffer(quiet, baseline):
        raise ValueError("the layer was already changing before input")
    if has_new_buffer(active[-1], settled, started or 0):
        raise ValueError("the layer was still changing at the end; extend --window-ms")
    first = {}
    previous = set()
    for window in [quiet, baseline, *active, settled]:
        current = {actual for actual, _ in window}
        if previous and not previous.intersection(current):
            raise ValueError("SurfaceFlinger history rolled over between samples")
        previous = current
        for actual, ready in window:
            first[ready] = min(actual, first.get(ready, actual))
    frames, prior = set(), set()
    for ready, actual in first.items():
        if actual <= cutoff:
            continue
        if started is not None and min(actual, ready) <= started:
            prior.add(actual)
        else:
            frames.add(actual)
    return sorted(frames), len(prior - frames)


def analyze(raw):
    found = False
    good = True
    has_clock = False
    for phase, snapshots, started in phases(raw.splitlines()):
        found = True
        has_clock |= started is not None
        try:
            frames, prior = transition_frames(snapshots, started)
        except ValueError as error:
            print(f"{phase}: unavailable ({error})")
            good = False
            continue
        if started is not None:
            print(f"{phase}: late prior frames filtered: {prior}")
            if frames:
                print(f"  input command to first fresh present: {(frames[0] - started) / 1e6:.2f} ms "
                      "(upper bound from the pre-command timestamp)")
            else:
                print("  input command to first fresh present unavailable: no post-command frame")
        if len(frames) < 2:
            print(f"{phase}: {len(frames)} unique presented frames, too few for intervals")
            good = False
            continue
        gaps = sorted((b - a) / 1e6 for a, b in zip(frames, frames[1:]))
        span = (frames[-1] - frames[0]) / 1e6
        print(f"{phase}: {len(frames)} unique presented frames across {span:.2f} ms "
              f"({1000 * len(gaps) / span:.2f} FPS)")
        print(f"  intervals p50={statistics.median(gaps):.2f} ms "
              f"p95={gaps[(95 * len(gaps) - 1) // 100]:.2f} ms max={gaps[-1]:.2f} ms")
    if not found:
        raise ValueError("no complete phase in the capture")
    if not has_clock:
        print("First-frame latency unavailable: use --clock to timestamp the input command on the device.")
    return 0 if good else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "Start on the guest Home Screen with iDroid's MainActivity in front. "
        "Choose a static destination, and do not touch or fold the device during capture. "
        "A window that still has new presents at its end is rejected."
    ))
    parser.add_argument("tap", metavar="COORD", nargs="*", type=int, help="icon X Y in Android pixels")
    parser.add_argument("--layer", default="", help="exact SF layer name; defaults to the iDroid GPU layer")
    parser.add_argument("--window-ms", type=int, default=750,
                        help="sampling time per action, 200 to 3000 ms (default: 750)")
    parser.add_argument("--quiet-retries", type=int, choices=range(7), default=0,
                        help="wait for stable history before one input, retain all extra end samples")
    parser.add_argument("--clock", default="", metavar="DEVICE_PATH",
                        help="absolute path to an Android executable that prints CLOCK_MONOTONIC nanoseconds")
    exit_mode = parser.add_mutually_exclusive_group()
    exit_mode.add_argument("--exit-swipe", nargs=5, type=int, metavar=("X1", "Y1", "X2", "Y2", "MS"),
                           help="use this Android swipe instead of Back to exit the guest app")
    exit_mode.add_argument("--open-only", action="store_true", help="omit the exit action")
    parser.add_argument("--trace", type=Path, help="save labeled raw SurfaceFlinger snapshots")
    parser.add_argument("--analyze", type=Path, help="replay a saved trace without using ADB")
    args = parser.parse_args()
    try:
        if args.analyze:
            if args.tap or args.trace or args.clock:
                parser.error("--analyze takes no coordinates, --trace or --clock")
            return analyze(args.analyze.read_text())
        if len(args.tap) != 2 or min(args.tap) < 0:
            parser.error("supply two nonnegative icon coordinates X Y")
        if not 200 <= args.window_ms <= 3000:
            parser.error("--window-ms must be between 200 and 3000")
        action = "skip" if args.open_only else "back"
        if args.clock and not args.clock.startswith("/"):
            parser.error("--clock must be an absolute device path")
        variables = dict(zip(("tap_x", "tap_y"), args.tap), layer=args.layer, window=args.window_ms, clock=args.clock)
        if args.exit_swipe:
            *points, duration = args.exit_swipe
            if min(points) < 0 or not 0 < duration <= args.window_ms - 150:
                parser.error("swipe coordinates must be nonnegative and its duration must leave at least "
                             "150 ms in the window")
            action = "swipe"
            variables.update(zip(("exit_x1", "exit_y1", "exit_x2", "exit_y2", "exit_ms"), args.exit_swipe))
        variables["quiet_retries"] = args.quiet_retries
        variables["action"] = action
        prefix = "".join(f"{key}={shlex.quote(str(value))}\n" for key, value in variables.items())
        result = subprocess.run(["adb", "shell", "-T", "sh", "-s"], input=prefix + CAPTURE,
                                text=True, stdout=subprocess.PIPE, timeout=30)
        if args.trace:
            args.trace.write_text(result.stdout)
        if result.returncode:
            return result.returncode
        return analyze(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        parser.exit(1, f"app-transition: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
