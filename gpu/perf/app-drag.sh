#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Start on the guest Home Screen in portrait. Report GPU host deliveries to
# the app, excluding the first log interval which includes time before touch.
set -euo pipefail
case ${1:-home} in
    home|widgets|duo-inner|duo-cover-gpu|duo-cover) ;;
    *) echo "usage: $0 [home|widgets|duo-inner|duo-cover-gpu|duo-cover] [420|850|1350]" >&2; exit 2 ;;
esac
case ${2:-850} in
    420|850|1350) ;;
    *) echo "expected a drag duration of 420, 850 or 1350 ms" >&2; exit 2 ;;
esac
# A replay may supply a comma-separated sequence of duration/start/end/y
# (milliseconds and integer screen percentages). Keep the stock route intact.
plan=${IDROID_DRAG_PLAN:-}
[[ "$plan" =~ ^[0-9/,]*$ ]] || { echo "Invalid drag plan" >&2; exit 2; }
axis=${IDROID_DRAG_AXIS:-horizontal}
[[ "$axis" == horizontal || "$axis" == vertical ]] || exit 2
clock=${IDROID_DRAG_CLOCK:-none}
[[ "$clock" == none || "$clock" =~ ^/data/local/tmp/[A-Za-z0-9_-]+$ ]] || exit 2
adb shell -T sh -s "${1:-home}" "${2:-850}" "$clock" "$axis" "$plan" <<'ANDROID' | awk '
BEGIN { strict = ENVIRON["IDROID_REQUIRE_HISTORY"] == "1" }
$1 == "input_start" { begin = $2; print; next }
$1 == "input_end" { print; next }
$1 == "swipe_begin" || $1 == "swipe_end" { print; next }
$1 == "cover" { cover = 1; next }
# SurfaceFlinger keeps a short rolling history. Only count new presentations.
$1 == "battery" { printf "Battery temperature %.1f C\n", $2 / 10 }
$1 == "snapshot_end" && strict {
    # A complete rolling history must share an actual presentation with
    # the previous poll. Require both timestamps so a repeated buffer alone
    # cannot hide that we missed a whole ring of fresh presentations.
    if (!entries || (snapshots && !overlap)) {
        if (!incomplete) printf "Snapshot %d: previous=%d current=%d shared=0\n", \
            snapshots+1, previous_entries, entries > "/dev/stderr"
        incomplete = 1
    }
    previous_entries = entries
    for (key in prev) delete prev[key]
    for (key in curr) { prev[key] = 1; delete curr[key] }
    snapshots++
    entries = overlap = 0
    next
}
$1 == "before" || $1 == "present" {
    # Ignore empty slots and unsignalled fences in either snapshot.
    for (i = 2; i <= 4; i++) if ($i <= 0 || $i >= 9223372036854775807) next
    if (strict) {
        key = $3 SUBSEP $4
        if (key in prev) overlap = 1
        curr[key] = 1
        entries++
    }
    if ($1 == "before" && $3 > cutoff) cutoff = $3
    if (!($4 in first) || $3 < first[$4]) first[$4] = $3
    next
}
/^gpu-host: the display: [0-9]+ frames to the app in/ && $10 + 0 > 0 {
    if (++intervals == 1) next
    frames += $4
    seconds += $10
    printf "%.1f ", $4 / $10
}
# --trace-draws names pipelines and dispatches. A buffer time covers all
# of its passes, so count shader occurrences separately from the timing.
/^gpu-host: cb [0-9]+ backboardd: .* ran / {
    line = $0
    while (match(line, /[{[][^]}]*(blur|downsample)[^]}]*[]}]/)) {
        name = substr(line, RSTART + 1, RLENGTH - 2)
        shaders[name]++
        line = substr(line, RSTART + RLENGTH)
    }
}
/the GPU: [0-9]+ backboardd: .* render passes,/ {
    gpu_ms += $12
    completed += $6
    for (i = 2; i < NF; i++) {
        if ($i == "posted") buffers += $(i+1)
        if ($i == "render") passes += $(i-1)
    }
}
/gpu-host: swaps: .*mean wait/ {
    swaps += $3
    wait_ms += $3 * $7
    copy_ms += $3 * $10
}
END {
    if (strict && (incomplete || snapshots < 2 || entries)) {
        print "Incomplete SurfaceFlinger snapshot history" > "/dev/stderr"; exit 1
    }
    if (strict) print "continuous_snapshots", snapshots
    if (!cover && intervals < 3) { print "Too few display samples" > "/dev/stderr"; exit 1 }
    if (!cover) printf "\n%d frames in %.2f s, %.1f FPS delivered to the app\n", frames, seconds, frames / seconds
    # As in present.py, take the earliest presentation of each buffer across both
    # snapshots, then sort the distinct refreshes after the pre-drag cutoff.
    for (ready in first) {
        shown = first[ready]
        if (shown <= cutoff || (begin && ready+0 < begin+0) || seen[shown]++) continue
        if (ENVIRON["IDROID_TRACE_GLASS"] == "1") print "sf: ns=" shown
        i = ++count
        while (i > 1 && times[i-1] > shown) { times[i] = times[i-1]; i-- }
        times[i] = shown
    }
    for (j = 2; j <= count; j++) {
        gap = (times[j] - times[j-1]) / 1e6
        sum += gap
        # Insertion sort for the percentiles (up to 127 intervals per snapshot).
        i = ++samples
        while (i > 1 && gaps[i-1] > gap) { gaps[i] = gaps[i-1]; i-- }
        gaps[i] = gap
    }
    if (samples > 1) {
        median = gaps[int((samples+1)/2)]
        if (samples % 2 == 0) median = (median + gaps[samples/2+1])/2
        printf "SurfaceFlinger last %d gaps: %.1f FPS, median %.1f ms, p95 %.1f ms\n", \
            samples, 1000*samples/sum, median, gaps[int((95*samples+99)/100)]
    }
    if (cover && samples < 2) { print "Too few cover samples" > "/dev/stderr"; exit 1 }
    if (buffers) printf "%.1f render passes per compositor buffer\n", passes / buffers
    if (completed) printf "%.2f ms GPU time per completed compositor buffer\n", gpu_ms / completed
    if (swaps) printf "Mean swap wait %.2f ms, copy %.2f ms\n", wait_ms / swaps, copy_ms / swaps
    for (name in shaders) printf "%d pipeline binds: %s\n", shaders[name], name
}'
set -e
size=$(wm size | awk '/size: [0-9]+x[0-9]+$/ {s=$NF} END {print s}')
w=${size%x*}
h=${size#*x}
[ "$w" -gt 0 ] && [ "$h" -gt "$w" ] || { echo "Expected portrait dimensions" >&2; exit 1; }
file=files/gpu-host.log
case "$1" in duo-*) file=files/duo/gpu-host.log ;; esac
log() { run-as dev.idroid.panel "$@" "$file"; }
mode=$1
duration=$2
clock=$3
axis=$4
swipe() {
    if [ "$clock" != none ]; then echo swipe_begin "$("$clock")"; fi
    if [ "$axis" = vertical ]; then
        input swipe "$y" "$1" "$y" "$2" "$duration"
    else
        input swipe "$1" "$y" "$2" "$y" "$duration"
    fi
    if [ "$clock" != none ]; then echo swipe_end "$("$clock")"; fi
}
drag() {
    dumpsys window | grep mCurrentFocus | grep -qE 'dev[.]idroid[.]panel/(dev[.]idroid[.]panel)?[.]MainActivity' ||
        { echo "iDroid lost focus" >&2; exit 1; }
    if [ "$sample_duo" = 0 ]; then
        swipe "$1" "$2"
        return
    fi
    # For example, 45 usable entries last 375 ms at 120 Hz. Leave time for dumpsys,
    # the focus check between gestures and the input command itself.
    swipe "$1" "$2" &
    pid=$!
    samples=$((duration / 200))
    while [ "$samples" -gt 0 ]; do
        sleep 0.20
        latency present
        samples=$((samples - 1))
    done
    wait "$pid"
    latency present
}
left=$((w * 18 / 100))
right=$((w - left))
y=$((h * 58 / 100))
if [ "$1" = widgets ]; then
    tmp=$left
    left=$right
    right=$tmp
fi
dumpsys battery | awk '$1 == "temperature:" {print "battery", $2}'
layer=$(dumpsys SurfaceFlinger --list | grep -oE 'iDroid panel#[0-9]+' | head -1)
# The Duo cover is posted by the SurfaceView canvas. The inner GPU
# layer stays allocated while hidden, so do not sample it on the cover.
if [ "$1" = duo-cover ]; then
    echo cover
    layer=$(dumpsys SurfaceFlinger --list | sed -n 's/^RequestedLayerState{\(.*SurfaceView.*idroid.*(BLAST).*#[0-9]*\) parentId=.*/\1/p' | head -1)
fi
latency() {
    dumpsys SurfaceFlinger --latency "$layer" | awk -v tag="$1" 'NF == 3 {print tag, $1, $2, $3}'
    echo snapshot_end
}
if [ -n "$layer" ]; then latency before; fi
sample_duo=0
if [ -n "$layer" ] && [ "${1#duo-}" != "$1" ]; then sample_duo=1; fi
start=$(log stat -c %s)
if [ "$clock" != none ]; then stamp=$("$clock"); echo input_start "$stamp"; fi
if [ "$axis" = vertical ]; then
    [ -n "${5:-}" ] || exit 2
    tmp=$h; h=$w; w=$tmp
fi
if [ -n "${5:-}" ]; then
    for row in $(echo "$5" | tr , ' '); do
        set -- $(echo "$row" | tr / ' ')
        [ "$#" -eq 4 ] && [ "$1" -ge 200 ] && [ "$1" -le 2000 ] || exit 2
        for p in "$2" "$3" "$4"; do [ "$p" -ge 10 ] && [ "$p" -le 90 ] || exit 2; done
        duration=$1
        y=$((h * $4 / 100))
        drag "$((w * $2 / 100))" "$((w * $3 / 100))"
    done
else
    for i in 1 2 3 4 5 6; do
        drag "$right" "$left"
        drag "$left" "$right"
    done
fi
if [ -n "$layer" ]; then latency present; fi
if [ "$clock" != none ]; then stamp=$("$clock"); echo input_end "$stamp"; fi
if [ "$mode" != duo-cover ]; then log tail -c +$((start + 1)); fi
ANDROID
