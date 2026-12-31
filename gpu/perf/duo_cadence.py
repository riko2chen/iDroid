# SPDX-License-Identifier: GPL-3.0-or-later
"""Summarize --log frames and --trace-frames from a single Duo drag run."""
import argparse
from collections import Counter
import math
from pathlib import Path
import re
import statistics

CADENCE = re.compile(r'duo cadence: display=(\d+) swap=(\d+) submitted=(\d+) requested=(\d+)')
FRAME = re.compile(r'frame: op=swap .*?swap_ns=(\d+) .*?state=drawn .*?ns=([\d,]+)')
TICKS_PER_MS = 24000  # kernel/commpage.h


def sample(lines, display):
    """Keep the guest and host clocks separate. Only the host has queue timestamps."""
    result = {k: [] for k in ('request', 'submit', 'lead', 'queue', 'post', 'draw', 'finish', 'total')}
    last = None
    for line in lines:
        match = CADENCE.search(line)
        if match:
            panel, swap, submit, request = map(int, match.groups())
            if panel != display:
                last = None
                continue
            if request and submit:
                result['lead'].append((request - submit) / TICKS_PER_MS)
            if last and swap == last[0] + 1 and submit > last[1]:
                result['submit'].append((submit - last[1]) / TICKS_PER_MS)
                if request > last[2]:
                    result['request'].append((request - last[2]) / TICKS_PER_MS)
            last = swap, submit, request
        match = FRAME.search(line)
        if match:
            times = [int(match[1])] + list(map(int, match[2].split(',')))
            if len(times) != 8 or not times[0] or times != sorted(times):
                continue
            for key, i, j in [('queue', 0, 1), ('post', 1, 4), ('draw', 4, 5),
                              ('finish', 5, 7), ('total', 0, 7)]:
                result[key].append((times[j] - times[i]) / 1e6)
    return result


def p95(values):
    return sorted(values)[math.ceil(.95 * len(values)) - 1]


def heartbeat_bins(intervals, hz):
    """Nearest whole heartbeat within 5% of one period, keeping unmatched intervals."""
    bins = Counter()
    for interval in intervals:
        beats = interval * hz / 1000
        n = round(beats)
        bins[n if n > 0 and abs(beats - n) <= .05 else 'other'] += 1
    return bins


def report(values, heartbeat=None):
    for key, v in values.items():
        if v:
            print(f'{key:8} n={len(v):4} median={statistics.median(v):6.2f} p95={p95(v):6.2f} ms')
    if values['request']:
        print('Most frequent requested intervals (ms, count)',
              Counter(round(t, 1) for t in values["request"]).most_common(3))
        if heartbeat:
            print('Requested intervals (beats, count)',
                  heartbeat_bins(values['request'], heartbeat).most_common())
    if values['lead']:
        late = sum(t <= 0 for t in values['lead'])
        print(f'At or past requested time on submission: {late}/{len(values["lead"])}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('display', type=int, choices=[0, 1])
    parser.add_argument('--heartbeat', type=int, help='tested guest heartbeat in Hz')
    parser.add_argument('logs', type=Path, nargs='+')
    args = parser.parse_args()
    if args.heartbeat is not None and args.heartbeat <= 0:
        parser.error('--heartbeat must be positive')
    for path in args.logs:
        with path.open(errors='replace') as source:
            print(path)
            report(sample(source, args.display), args.heartbeat)
