#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bound CPU work and Metal waits in matched swipe intervals."""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
import struct

from ca_lab import tasks
from hl_metrics import quantiles
import hl_producer

HOME_ROW = struct.Struct('<4Q')
HOME = ('', 'cells', 'page', 'list_layout', 'folder_layout', 'send_event')
ROW = struct.Struct('<5Q')
PHASES = ('', 'queue_slot', 'commit', 'commit_wait', 'scheduled', 'completed',
          'taken', 'new_command_buffer')


def scopes(data):
    if not data or len(data) % ROW.size or len(data) > 32*1024*1024:
        raise ValueError('bad CPU scope log length')
    for kind, obj, begin, end, tid in ROW.iter_unpack(data):
        if not 0 < kind < len(PHASES) or not tid or not 0 < begin <= end:
            raise ValueError('bad CPU scope row')
        yield PHASES[kind], obj, begin, end, tid


def home_times(data):
    if not data or len(data) % HOME_ROW.size or len(data) > 4194304:
        raise ValueError('bad Home scope log length')
    groups = defaultdict(list)
    for kind, state, begin, end in HOME_ROW.iter_unpack(data):
        if not 0 < kind < len(HOME) or not 0 < begin <= end:
            raise ValueError('bad Home scope row')
        groups[HOME[kind]].append((begin, end))
        if kind == 1 and state & 0x800:
            # Compare native state before each partially visible request.
            shape = ('detached', 'taller_than_window', 'within_window', 'unknown')[state >> 12 & 3]
            mode = 'mode_changed' if state & 0x400 else ('equal', 'prefetch_only',
                     'visible_only', 'both_sets')[state >> 8 & 3]
            groups['cells/' + shape + '/' + mode].append((begin, end))
    return groups


def sampled_cpu(lines, pids):
    threads, scans = defaultdict(list), []
    for line in lines:
        fields = line.split()
        if fields[0] == 'scan':
            a, b = map(int, fields[1:])
            if a > b:
                raise ValueError('negative scan duration')
            scans.append((b-a)/1e6)
            continue
        at, pid, tid, run, wait = map(int, fields[:5])
        if pid not in pids or len(fields) != 6:
            raise ValueError('unexpected CPU sample')
        series = threads[pid, tid]
        if series and (series[-1][0] >= at or series[-1][1] > run or series[-1][2] > wait):
            raise ValueError('unordered or reused CPU thread')
        series.append((at, run, wait, fields[-1]))
    if not scans:
        raise ValueError('missing CPU samples')
    return threads, quantiles(scans)


def thread_interval(series, lo, hi):
    # Only include counter samples entirely inside the enqueue pair. Linux
    # updates accounting at scheduling boundaries, so deltas can include
    # earlier activity. Don't turn the remainder into a sleep measurement.
    a = bisect_left(series, (lo,))
    b = bisect_right(series, (hi+1,)) - 1
    if b <= a or any(series[i+1][0] - series[i][0] > 16_000_000 for i in range(a, b)):
        return None
    start, end = series[a], series[b]
    if start[0]-lo > 16_000_000 or hi-end[0] > 16_000_000:
        return None
    return dict(sample_ms=(end[0]-start[0])/1e6, run_ms=(end[1]-start[1])/1e6,
                runnable_delay_ms=(end[2]-start[2])/1e6,
                wchan=Counter(row[3] for row in series[a:b+1]))


def study(directory, *, all_swipes=False):
    def lines(name):
        return (directory/name).read_text(errors='replace').splitlines()
    panel, = [name for name in hl_producer.PANELS if name in directory.name.split('-')]
    present, host, kernel = map(lines, ('present.log', 'gpu-host', 'ikernel'))
    data = (directory/'metal-tasks.bin').read_bytes()
    guest = hl_producer.analyze(host, kernel, present, panel, guest_tasks=data,
                                all_swipes=all_swipes)['guest_encoder']
    key = hl_producer.bracket_key(all_swipes)
    pairs = guest[key]['pairs']
    commands = list(scopes((directory/'metal-cpu.bin').read_bytes()))
    cpu = (directory/'sched-pids')
    samples = {}
    cost = None
    if cpu.exists():
        sb, bb = map(int, cpu.read_text().split()[:2])
        samples, cost = sampled_cpu(lines('sched.log'), [sb, bb])
    by_start = defaultdict(list)
    for p in tasks.parse(data):
        by_start[p.start].append(p)
    home_file = directory/'home-time.bin'
    home = home_times(home_file.read_bytes()) if home_file.exists() else {}
    coverage = {k: hl_producer.Coverage(v) for k, v in home.items()}
    phases = defaultdict(list)
    for kind, _, start, end, _ in commands:
        phases[kind].append((end-start)/1e6)
    intervals = []
    for pair in pairs:
        if pair['status'] != 'measured':
            continue
        t0, t1 = pair['previous_guest_submit_ns'], pair['first_pass_guest_begin_ns']
        p, = by_start[t1]
        if not p.tid:
            raise ValueError('need a CATASK2 thread ID')
        prior, after = pair['previous_swap'], pair['next_swap']
        spans = [(max(a, t0), min(b, t1)) for _, _, a, b, tid in commands
                 if tid == p.tid and a < t1 and b > t0]
        row = dict(previous_swap=prior, next_swap=after,
                   pre_canvas_ms=(t1-t0)/1e6, encoder_tid=p.tid,
                   canvas_span_ms=(pair['last_pass_guest_end_ns']-t1)/1e6,
                   post_canvas_ms=(pair['next_guest_submit_ns']-pair['last_pass_guest_end_ns'])/1e6,
                   submit_gap_ms=(pair['next_guest_submit_ns']-t0)/1e6,
                   metal_scopes_before_canvas_ms=hl_producer.Coverage(spans).elapsed(t0, t1)/1e6)
        if coverage:
            row['home_ms'] = {k: v.elapsed(t0, t1)/1e6 for k, v in coverage.items()}
        if samples:
            for label, key in [('encoder', (bb, p.tid)), ('springboard_main', (sb, sb)),
                               ('backboardd_main', (bb, bb))]:
                row[label] = thread_interval(samples.get(key, []), pair['previous_android_enqueue_ns'],
                                              pair['next_android_enqueue_ns'])
        intervals.append(row)
    result = dict(phases_ms={k: quantiles(v) for k, v in phases.items()}, scan_cost_ms=cost,
                  intervals=intervals, matched=len(intervals),
                  pre_canvas_ms=quantiles([i['pre_canvas_ms'] for i in intervals]),
                  metal_scopes_before_canvas_ms=quantiles([i['metal_scopes_before_canvas_ms'] for i in intervals]))
    result.update(cohort=key, pair_status=guest[key]['counts'])
    if intervals:
        # The means partition one population. Medians do not add.
        result['mean_ms'] = {k: sum(i[k] for i in intervals)/len(intervals)
                             for k in ('pre_canvas_ms', 'canvas_span_ms', 'post_canvas_ms', 'submit_gap_ms')}
    if coverage:
        result['home_before_canvas_ms'] = {
            k: quantiles([i['home_ms'][k] for i in intervals]) for k in coverage}
        result['all_recorded_home_ms'] = {
            k: quantiles([(b-a)/1e6 for a, b in spans]) for k, spans in home.items()}
    for label in ('encoder', 'springboard_main', 'backboardd_main'):
        records = [i[label] for i in intervals if i.get(label)]
        if records:
            result[label] = {k: quantiles([i[k] for i in records])
                             for k in ('sample_ms', 'run_ms', 'runnable_delay_ms')}
            result[label]['wchan_samples'] = sum((i['wchan'] for i in records), Counter())
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('episodes', type=Path, nargs='+')
    parser.add_argument('--all-swipes', action='store_true',
                        help='include all consecutive drawn swaps within a swipe command')
    args = parser.parse_args()
    print(json.dumps({str(d): study(d, all_swipes=args.all_swipes) for d in args.episodes}))
