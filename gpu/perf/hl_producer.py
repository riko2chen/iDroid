# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare observed M2V producer activity inside drawn SwapEnd intervals, offline.

Recording is the first recorded segment. The commit mark follows runtime
commit preparation, so recording-to-commit can include waits. Scheduling
describes the last segment joining a submission. GPU spans are calibrated
command-buffer envelopes and can contain stalls. Retirement is a host mark.

The pass trace contains successful recorded buffers with sampled render or
compute passes. Time outside those lifetimes is time without that evidence.
Canvas size and attachment format select a subset of records without pairing
any buffer to a swap. A swipe command interval measures the shell invocation.
"""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
import json
from pathlib import Path
import re

import duo_cadence
import duo_glass
import duo_passes
from ca_lab import tasks
from hl_metrics import long_gaps, quantiles

TRACE = re.compile(r'm2v-passes start=(\?|\d+) ns=(\?|\d+) truncated=(true|false) '
                   r'recording=(\d+) commit=(\d+) scheduled=(\d+) retiring=(\d+)\b')
INPUT = re.compile(r'^input_(start|end) (\d+)$')
SWIPE = re.compile(r'^swipe_(begin|end) (\d+)$')
NS_PER_MS = 1_000_000
PANELS = {'inner': (1, '1688x1902'), 'cover': (0, '780x1828')}
TASK_FILE_LIMIT = {'CATASK1': 16 * 1024 * 1024, 'CATASK2': 32 * 1024 * 1024}  # task_capture.mm
TASK_MAX_RECORD = 8192 * 8


@dataclass(frozen=True)
class Buffer:
    recording: int
    commit: int
    scheduled: int
    start: int | None
    end: int | None
    retiring: int
    canvas: bool

    def spans(self):
        # CPU markers precede retirement. A split buffer's first GPU segment
        # can already have started when its last segment joins a submission.
        yield 'recording_to_commit', self.recording, self.commit
        yield 'commit_to_scheduled', self.commit, self.scheduled
        yield 'recording_to_retiring', self.recording, self.retiring
        if self.start is not None:
            if self.scheduled <= self.start:
                yield 'scheduled_to_start', self.scheduled, self.start
            yield 'gpu_span', self.start, self.end
            yield 'end_to_retiring', self.end, self.retiring


def parse_buffers(lines, canvas):
    records, counts = [], Counter()
    for line in lines:
        if 'm2v-passes ' not in line:
            continue
        counts['lines'] += 1
        match = TRACE.search(line)
        if not match:
            counts['malformed'] += 1
            continue
        start, duration, truncated, *cpu = match.groups()
        recording, commit, scheduled, retiring = map(int, cpu)
        if not 0 < recording <= commit <= scheduled <= retiring:
            counts['invalid_cpu'] += 1
            continue
        counts['dependencies'] += ' dep=' in line
        counts['truncated'] += truncated == 'true'
        gpu_start = gpu_end = None
        if start == duration == '?':
            counts['missing_gpu'] += 1
        elif start == '?' or duration == '?':
            counts['invalid_gpu'] += 1
        else:
            at, end = int(start), int(start) + int(duration)
            if recording <= at < end <= retiring and scheduled <= end:
                gpu_start, gpu_end = at, end
                counts['start_before_scheduled'] += at < scheduled
            else:
                counts['invalid_gpu'] += 1
        # A hit establishes a canvas pass in this buffer. A truncated record
        # may omit canvas passes, so a miss cannot establish its absence.
        is_canvas = any(size == 'R' + canvas and desc.startswith('/0#') and
                        ',RGB10A82PXR10,' in desc.split('/')[1]
                        for size, desc, _, _ in duo_passes.PASS.findall(line))
        records.append(Buffer(recording, commit, scheduled, gpu_start, gpu_end, retiring, is_canvas))
    return records, dict(counts)


class Coverage:
    """Merged half-open spans and their union length inside any half-open window."""

    def __init__(self, spans):
        self.spans = []
        for a, b in sorted(spans):
            if b <= a:
                continue
            if self.spans and a <= self.spans[-1][1]:
                a, previous_end = self.spans.pop()
                b = max(b, previous_end)
            self.spans.append((a, b))
        self.starts = [a for a, _ in self.spans]

    def inside(self, lo, hi):
        left = max(0, bisect_right(self.starts, lo) - 1)
        right = bisect_left(self.starts, hi)
        for i in range(left, right):
            a, b = self.spans[i]
            if b > lo:
                yield max(a, lo), min(b, hi)

    def elapsed(self, lo, hi):
        return sum(b - a for a, b in self.inside(lo, hi))

    def longest_gap(self, lo, hi):
        longest = 0
        for a, b in self.inside(lo, hi):
            longest = max(longest, a - lo)
            lo = b
        return max(longest, hi - lo)


def frame_intervals(host, present, lo, hi, long_ns, short_ns):
    groups, glass, _, sf, _, swaps, _, _ = duo_glass.collect([*host, *present])
    # Reject ambiguous SwapEnd and presentation identities instead of allowing
    # collect's maps to silently choose the last of two records.
    swap_rows = Counter(int(m[2]) for line in host if (m := duo_glass.SWAP.search(line)))
    glass_rows = Counter((int(m[1]), int(m[2])) for line in host if (m := duo_glass.GLASS.search(line)))
    swaps = {k: t for k, t in swaps.items() if swap_rows[k] == 1 and lo <= t < hi}
    glass = {key: data for key, data in glass.items() if glass_rows[key] == 1}
    by_time = defaultdict(list)
    for swap, timestamp in swaps.items():
        by_time[timestamp].append(swap)
    times = sorted(by_time)
    consecutive = [(a, b) for a, b in zip(times, times[1:])
                   if len(by_time[a]) == len(by_time[b]) == 1 and by_time[b][0] == by_time[a][0] + 1]
    anchors = {t: keys[0] for t, keys in by_time.items() if len(keys) == 1}
    swaps = {key: t for t, key in anchors.items()}
    enqueues = []
    sf_times = sorted(t for t in sf if lo <= t <= hi)
    classes = long_gaps(set(sf_times), glass, groups, swaps, limit=long_ns, enqueues=enqueues)
    long_presents = [(a, b) for a, b in zip(sf_times, sf_times[1:]) if b - a >= long_ns]
    return (anchors, classes, {'consecutive_drawn': consecutive,
                              'short_consecutive_drawn': [(a, b) for a, b in consecutive if b - a <= short_ns],
                              'long_consecutive_drawn': [(a, b) for a, b in consecutive if b - a >= long_ns],
                              'matched_long_enqueue': enqueues}, long_presents)


def input_window(present):
    markers = [m.groups() for line in present if (m := INPUT.match(line))]
    if [kind for kind, _ in markers] != ['start', 'end']:
        raise ValueError('expected one ordered pair of input markers')
    lo, hi = (int(at) for _, at in markers)
    if not 0 < lo < hi:
        raise ValueError('invalid input window')
    return lo, hi


def swipe_commands(present, lo, hi):
    marks = [(m[1], int(m[2])) for line in present if (m := SWIPE.match(line))]
    if [kind for kind, _ in marks] != ['begin', 'end'] * (len(marks) // 2):
        raise ValueError('expected complete alternating swipe command markers')
    stamps = [at for _, at in marks]
    if stamps and (not lo <= stamps[0] <= stamps[-1] <= hi or
                   any(a >= b for a, b in zip(stamps, stamps[1:]))):
        raise ValueError('swipe command markers must increase inside the input window')
    return list(zip(stamps[::2], stamps[1::2]))


def swipe_presentations(present):
    """Count fresh SF buffers per command, including its startup and idle tail."""
    lo, hi = input_window(present)
    commands = swipe_commands(present, lo, hi)
    snapshots = re.findall(r'\bcontinuous_snapshots (\d+)\b', '\n'.join(present))
    if len(snapshots) != 1 or int(snapshots[0]) < 2 or not commands:
        raise ValueError('require continuous snapshots and recorded swipes')
    stamps = sorted(int(m[1]) for line in present if (m := duo_glass.SF.match(line)))
    if len(set(stamps)) != len(stamps) or any(not lo <= t <= hi for t in stamps):
        raise ValueError('duplicate or out-of-window presentation')
    gaps, first, counts = [], [], []
    for a, b in commands:
        xs = stamps[bisect_left(stamps, a):bisect_left(stamps, b)]
        counts.append(len(xs))
        if xs:
            first.append((xs[0] - a) / NS_PER_MS)
        gaps.extend((y - x) / NS_PER_MS for x, y in zip(xs, xs[1:]))
    duration = sum(b - a for a, b in commands)
    # Never discard a stalled command from the FPS denominator.
    tail = sorted(gaps, reverse=True)[:(len(gaps) + 99) // 100]
    return dict(frames=counts, duration_ms=round(duration / NS_PER_MS, 3),
                fps=round(1e9 * sum(counts) / duration, 2), gap_ms=quantiles(gaps),
                low1=round(1000 * len(tail) / sum(tail), 2) if tail else None,
                gaps_ge_50ms=sum(x >= 50 for x in gaps), first_ms=quantiles(first))


def swipe_overlap(windows, commands, origin):
    """Classify complete intervals on the Android input command clock."""
    rows, within = [], []
    counts = Counter()
    for a, b in windows:
        if any(start <= a < b <= end for start, end in commands):
            kind = 'within_one_command'
            within.append((a, b))
        elif any(a < start < b or a < end < b for start, end in commands):
            kind = 'crosses_command_boundary'
        else:
            kind = 'outside_commands'
        counts[kind] += 1
        rows.append(dict(start_ms=round((a - origin) / NS_PER_MS, 3),
                         gap_ms=round((b - a) / NS_PER_MS, 3), relation=kind))
    return dict(counts=dict(counts), intervals=rows), within


def millisecond_quantiles(nanos):
    return quantiles([value / NS_PER_MS for value in nanos])


def buffer_metrics(records, lo, hi):
    by_stage, coverage = defaultdict(list), defaultdict(list)
    for buffer in records:
        for stage, start, end in buffer.spans():
            coverage[stage].append((start, end))
            if lo <= buffer.recording < hi:
                by_stage[stage].append(end - start)
    events = {}
    for field in ('recording', 'commit', 'scheduled', 'start', 'retiring'):
        events[field] = sorted(at for buffer in records if (at := getattr(buffer, field)) is not None)
    cadence = {}
    for field, stamps in events.items():
        in_window = stamps[bisect_left(stamps, lo):bisect_left(stamps, hi)]
        cadence[field] = millisecond_quantiles([b - a for a, b in zip(in_window, in_window[1:])])
    return (dict(rows_recording_in_input=sum(lo <= b.recording < hi for b in records),
                 event_gap_ms=cadence,
                 span_ms={stage: millisecond_quantiles(values) for stage, values in by_stage.items()}),
            {stage: Coverage(spans) for stage, spans in coverage.items()}, events)


def cohort(windows, stages, events, device_gpu):
    result = {'intervals': len(windows), 'enqueue_gap_ms': millisecond_quantiles(b - a for a, b in windows)}
    if not windows or 'recording_to_retiring' not in stages:
        return result
    live = stages['recording_to_retiring']
    result.update(
        span_coverage_ms={name: millisecond_quantiles(span.elapsed(a, b) for a, b in windows)
                          for name, span in stages.items()},
        no_recorded_lifetime_ms=millisecond_quantiles(b - a - live.elapsed(a, b) for a, b in windows),
        longest_no_recorded_lifetime_ms=millisecond_quantiles(live.longest_gap(a, b) for a, b in windows),
        event_counts={name: quantiles([bisect_left(stamps, b) - bisect_left(stamps, a) for a, b in windows])
                      for name, stamps in events.items()},
    )
    if gpu := stages.get('gpu_span'):
        result['gpu_span_pct'] = quantiles([100 * gpu.elapsed(a, b) / (b - a) for a, b in windows])
    if ((waiting := stages.get('scheduled_to_start')) is not None and device_gpu is not None):
        during_gpu, outside_gpu = [], []
        for a, b in windows:
            pending = list(waiting.inside(a, b))
            overlap = sum(device_gpu.elapsed(s, t) for s, t in pending)
            during_gpu.append(overlap)
            outside_gpu.append(sum(t - s for s, t in pending) - overlap)
        result['scheduled_to_start_during_recorded_gpu_ms'] = millisecond_quantiles(during_gpu)
        result['scheduled_to_start_outside_recorded_gpu_ms'] = millisecond_quantiles(outside_gpu)
    return result


def guest_cadence(kernel, display):
    cadence = defaultdict(list)
    for line in kernel:
        if match := duo_cadence.CADENCE.search(line):
            panel, swap, submitted, requested = map(int, match.groups())
            if panel == display and swap:
                cadence[swap].append((submitted, requested))
    return cadence


def anchor_metrics(windows, host, cadence, anchors):
    finish = defaultdict(list)
    for line in host:
        if match := duo_cadence.FRAME.search(line):
            a = int(match[1])
            stages = list(map(int, match[2].split(',')))
            if len(stages) == 7 and a <= stages[0] and stages == sorted(stages):
                finish[a].append(stages[-1])

    values = defaultdict(list)
    for a, b in windows:
        previous = cadence.get(anchors.get(a), [])
        current = cadence.get(anchors.get(b), [])
        if len(previous) == len(current) == 1:
            (sub_a, req_a), (sub_b, req_b) = previous[0], current[0]
            if sub_b > sub_a > 0 and req_a and req_b:
                for name, ticks in [('guest_submit_gap_ms', sub_b - sub_a),
                                    ('guest_requested_gap_ms', req_b - req_a),
                                    ('guest_previous_lead_ms', req_a - sub_a),
                                    ('guest_next_lead_ms', req_b - sub_b)]:
                    values[name].append(ticks / duo_cadence.TICKS_PER_MS)
        if len(finish[a]) == 1:
            values['after_previous_host_finish_ms'].append(max(0, b - finish[a][0]) / NS_PER_MS)
    return {name: quantiles(samples) for name, samples in values.items()}


def guest_pass_metrics(passes):
    durations, to_draw = [], []
    for item in passes:
        durations.append(item.ops[-1][1] - item.start)
        draw = next((at for tag, at, _ in item.ops if tag in tasks.DRAWS), None)
        if draw is not None:
            to_draw.append(draw - item.start)
    return dict(passes=len(passes), passes_with_recognized_draw=len(to_draw),
                begin_to_first_draw_ms=millisecond_quantiles(to_draw),
                begin_to_end_ms=millisecond_quantiles(durations))


def guest_bracket_metrics(runs, brackets, cadence):
    """Locate matched SwapEnd intervals using only guest uptime and swap IDs."""
    samples, per_pair = defaultdict(list), []
    first = min(run[0].start for run in runs)
    last = max(run[-1].start for run in runs)
    run_bounds = [(run, run[0].start, max(p.ops[-1][1] for p in run)) for run in runs]
    for previous_id, next_id in brackets:
        pair = dict(previous_swap=previous_id, next_swap=next_id)
        per_pair.append(pair)
        earlier = cadence.get(previous_id, [])
        later = cadence.get(next_id, [])
        if len(earlier) > 1 or len(later) > 1:
            pair['status'] = 'ambiguous_guest_anchor'
            continue
        if not earlier or not later or not earlier[0][0] or not later[0][0]:
            pair['status'] = 'missing_guest_anchor'
            continue
        # iokit.cpp logs commpage::absolute_time(). CLOCK_UPTIME_RAW is
        # mach_absolute_time in nanos (RgfxRingWriter.hpp), with this exact
        # conversion from the guest's 24 MHz ticks (kernel/commpage.h).
        lo, hi = (ticks * 125 // 3 for ticks in (earlier[0][0], later[0][0]))
        pair.update(previous_guest_submit_ns=lo, next_guest_submit_ns=hi)
        if hi <= lo:
            pair['status'] = 'nonmonotonic_guest_anchors'
            continue
        if not first <= lo < hi <= last:
            pair['status'] = 'outside_guest_capture'
            continue
        candidates = [run for run, start, end in run_bounds if start <= hi and lo <= end]
        if (len(candidates) != 1 or
                not candidates[0][0].start <= lo < hi <= candidates[0][-1].start):
            pair['status'] = 'serial_discontinuity_or_ambiguity'
            continue
        run = candidates[0]
        overlapping = [(p, p.ops[-1][1]) for p in run if p.start < hi and lo <= p.ops[-1][1]]
        if any(p.start < lo < end or p.start < hi < end for p, end in overlapping):
            pair['status'] = 'pass_crosses_guest_anchor'
            continue
        observed = [(p, end) for p, end in overlapping if lo <= p.start]
        if not observed:
            pair['status'] = 'no_observed_pass_in_continuous_bracket'
            continue
        first_begin = observed[0][0].start
        last_end = max(end for _, end in observed)
        recorded = Coverage((p.start, end) for p, end in observed)
        values = dict(guest_submit_gap_ms=hi - lo, prior_submit_to_first_begin_ms=first_begin - lo,
                      first_begin_to_last_end_ms=last_end - first_begin,
                      last_end_to_next_submit_ms=hi - last_end,
                      recorded_pass_union_ms=recorded.elapsed(lo, hi))
        for name, duration in values.items():
            samples[name].append(duration)
        pair.update(status='measured', passes=len(observed), first_pass_guest_begin_ns=first_begin,
                    last_pass_guest_end_ns=last_end,
                    observed_encoder_guest_tids=sorted({p.tid for p, _ in observed if p.tid}),
                    **{k: round(ns / NS_PER_MS, 3) for k, ns in values.items()})
    return dict(candidates=len(brackets), counts=dict(Counter(pair['status'] for pair in per_pair)),
                scope='Joined swap IDs select guest brackets. Canvas passes inside a bracket have no swap attribution.',
                timing={k: millisecond_quantiles(v) for k, v in samples.items()}, pairs=per_pair)


def bracket_key(all_swipes):
    return ('within_swipe_consecutive_guest_brackets' if all_swipes else
            'within_swipe_matched_enqueue_guest_brackets')


def guest_encoder_metrics(data, canvas, long_ms, *, brackets=None, cadence=None, all_swipes=False):
    """Interpret guest-only durations in structurally valid CATASK records."""
    width, height = map(int, canvas.split('x'))
    # Passes append at encoder end. Serial identifies the observed begins.
    passes = sorted(tasks.parse(data), key=lambda item: item.serial)
    if any((p.width, p.height) != (width, height) or not p.cb or not p.start for p in passes):
        raise ValueError('CATASK record has wrong canvas or missing command buffer/time')
    task_format = 'CATASK2' if data.startswith(b'CATASK2') else 'CATASK1'
    file_limit = TASK_FILE_LIMIT[task_format]

    runs = [[passes[0]]]
    missing_serials = time_reversals = 0
    for previous, current in zip(passes, passes[1:]):
        missing = current.serial - previous.serial - 1
        backwards = current.start < previous.start
        missing_serials += missing
        time_reversals += backwards
        if missing or backwards:
            runs.append([])
        runs[-1].append(current)

    first_passes, sizes, group_durations = [], [], []
    same_cb_gaps, changed_cb_gaps = [], []
    observed_cbs = set()
    overlapping = 0
    for run in runs:
        for index, (cb, items) in enumerate(groupby(run, key=lambda item: item.cb)):
            group = list(items)
            sizes.append(len(group))
            group_durations.append(max(p.ops[-1][1] for p in group) - group[0].start)
            # The left edge of a continuous run may be midway through a CB.
            # Only mark the first observed pass after an adjacent CB change.
            if index and cb not in observed_cbs:
                first_passes.append(group[0])
            observed_cbs.add(cb)
        for previous, current in zip(run, run[1:]):
            gap = current.start - previous.ops[-1][1]
            if gap < 0:
                overlapping += 1
            elif previous.cb == current.cb:
                same_cb_gaps.append(gap)
            else:
                changed_cb_gaps.append(gap)

    result = dict(
        source=f'{task_format} backboardd encoder observations on guest CLOCK_UPTIME_RAW',
        scope='Guest durations only. Canvas pass coverage can end at the byte cap.',
        bytes=len(data), file_limit_bytes=file_limit,
        within_one_max_record_of_file_limit=len(data) >= file_limit - TASK_MAX_RECORD,
        continuous_serial_runs=len(runs), missing_serials_between_records=missing_serials,
        serial_time_reversals=time_reversals, overlapping_adjacent_passes=overlapping,
        unique_observed_cb_ids=len(observed_cbs), contiguous_cb_groups=len(sizes),
        passes_per_contiguous_cb_group=quantiles(sizes),
        cb_group_first_begin_to_last_end_ms=millisecond_quantiles(group_durations),
        all_recorded_passes=guest_pass_metrics(passes),
        first_observed_after_cb_change=guest_pass_metrics(first_passes),
        adjacent_pass_end_to_begin_ms=dict(same_cb=millisecond_quantiles(same_cb_gaps),
                                           changed_cb=millisecond_quantiles(changed_cb_gaps)),
        adjacent_pass_gaps_at_least_long_ms=dict(
            same_cb=sum(gap >= long_ms * NS_PER_MS for gap in same_cb_gaps),
            changed_cb=sum(gap >= long_ms * NS_PER_MS for gap in changed_cb_gaps)),
    )
    if brackets is not None:
        result[bracket_key(all_swipes)] = guest_bracket_metrics(runs, brackets, cadence)
    return result


def analyze(host, kernel, present, panel, *, coverage='unknown', long_ms=50, short_ms=12, guest_tasks=None,
            all_swipes=False):
    if not 0 < short_ms < long_ms:
        raise ValueError('expected positive short-ms smaller than long-ms')
    lo, hi = input_window(present)
    display, canvas = PANELS[panel]
    cadence = guest_cadence(kernel, display)
    records, counts = parse_buffers(host, canvas)
    anchors, classes, windows, long_presents = frame_intervals(
        host, present, lo, hi, long_ms * NS_PER_MS, short_ms * NS_PER_MS)
    result = dict(panel=panel, canvas=canvas, pass_coverage=coverage, trace_rows=counts,
                  input_window_ms=(hi - lo) / NS_PER_MS, long_ms=long_ms, short_ms=short_ms,
                  long_presentation_gap_stages=classes,
                  scope='Observed diagnostic spans only. Phase coverage overlaps and has no command-to-swap identity.')
    guest_brackets = None
    if commands := swipe_commands(present, lo, hi):
        overlaps = {}
        overlaps['long_presentation'], _ = swipe_overlap(long_presents, commands, lo)
        overlaps['long_consecutive_drawn'], _ = swipe_overlap(windows['long_consecutive_drawn'], commands, lo)
        overlaps['matched_long_enqueue'], within = swipe_overlap(windows['matched_long_enqueue'], commands, lo)
        windows['within_swipe_command_matched_long_enqueue'] = within
        # Compare steady work and hitches on the same timeline. Keep the
        # strict long-gap cohort above separate from consecutive submissions.
        selected = within
        if all_swipes:
            _, selected = swipe_overlap(windows['consecutive_drawn'], commands, lo)
        guest_brackets = [(anchors[a], anchors[b]) for a, b in selected]
        result['swipe_commands'] = dict(count=len(commands), long_intervals=overlaps,
                                        scope='Swipe input command boundaries on CLOCK_MONOTONIC.')
    if all_swipes and guest_brackets is None:
        raise ValueError('all-swipes requires swipe command markers')
    if guest_tasks is not None:
        guest = guest_encoder_metrics(guest_tasks, canvas, long_ms, brackets=guest_brackets,
                                      cadence=cadence, all_swipes=all_swipes)
        if guest_brackets is not None:
            pairs = guest[bracket_key(all_swipes)]['pairs']
            for pair, (a, b) in zip(pairs, selected, strict=True):
                pair.update(previous_android_enqueue_ns=a, next_android_enqueue_ns=b)
        result['guest_encoder'] = guest
    all_metrics, all_stages, all_events = buffer_metrics(records, lo, hi)
    result['all_buffers'] = all_metrics
    canvas_metrics, canvas_stages, canvas_events = buffer_metrics([b for b in records if b.canvas], lo, hi)
    result['canvas_buffers'] = canvas_metrics
    result['windows'] = {}
    for name, intervals in windows.items():
        result['windows'][name] = dict(
            anchors=anchor_metrics(intervals, host, cadence, anchors),
            all_buffers=cohort(intervals, all_stages, all_events, all_stages.get('gpu_span')),
            canvas_buffers=cohort(intervals, canvas_stages, canvas_events, all_stages.get('gpu_span')),
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('episodes', type=Path, nargs='+', help='Duo trial directories under build/hl')
    parser.add_argument('--panel', choices=PANELS, help='override panel inferred from episode directory name')
    parser.add_argument('--long-ms', type=int, default=50)
    parser.add_argument('--short-ms', type=int, default=12)
    parser.add_argument('--present-only', action='store_true',
                        help='score strict present.log swipe windows without guest or GPU tracing')
    args = parser.parse_args()
    results = {}
    for path in args.episodes:
        if args.present_only:
            try:
                results[str(path)] = swipe_presentations((path / 'present.log').read_text().splitlines())
            except ValueError as error:
                parser.error(f'{path} {error}')
            continue
        choices = [panel for panel in PANELS if panel in path.name.split('-')]
        panel = args.panel or (choices[0] if len(choices) == 1 else None)
        if panel is None:
            parser.error(f'could not infer panel from {path.name}; pass --panel')
        present, host, kernel = [(path / name).read_text(errors='replace').splitlines()
                                 for name in ('present.log', 'gpu-host', 'ikernel')]
        marker = path / 'pass-coverage'
        coverage = marker.read_text().strip() if marker.is_file() else 'unknown'
        task_file = path / 'metal-tasks.bin'
        guest_tasks = task_file.read_bytes() if task_file.is_file() else None
        try:
            results[str(path)] = analyze(host, kernel, present, panel, coverage=coverage,
                                         long_ms=args.long_ms, short_ms=args.short_ms, guest_tasks=guest_tasks)
        except ValueError as error:
            parser.error(f'{path} {error}')
    print(json.dumps(results, indent=2))


if __name__ == '__main__':
    main()
