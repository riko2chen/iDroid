# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare sampled GPU passes at one Duo canvas size. See gpu/README.md."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import statistics

from duo_cadence import p95

HEADER = re.compile(r'm2v-passes start=(?:\?|\d+) ns=(\?|\d+) truncated=false ')
SCHEDULE = re.compile(r'start=(\d+) ns=\d+ truncated=false recording=(\d+) commit=(\d+) scheduled=(\d+) retiring=(\d+)')
PASS = re.compile(r' (R\d+x\d+)(/\S+?)@(\d+)=(\d+|\?)(?=\s|$)')
SLOT = re.compile(r'/(\d+)#\d+,([^,/]+),')


def queue_windows(buffers):
    # Retirements can arrive out of order. Assign overlapping spans to the
    # earliest start only. A sampled trace gives a lower bound on coverage.
    spans = []
    for start, end, scheduled, pair in sorted(buffers):
        if pair and spans and scheduled >= spans[0][0]:
            covered = earlier_pair = 0
            for left, right, xr in reversed(spans):
                if right <= scheduled:
                    break
                delta = min(start, right) - max(scheduled, left)
                covered += delta
                if xr:
                    earlier_pair += delta
            yield start - scheduled, covered, earlier_pair
        left = max(start, spans[-1][1]) if spans else start
        if end > left:
            spans.append((left, end, pair))


def analyze(lines, canvas):
    times = defaultdict(list)
    counts = Counter()
    buffers = []
    canvas_buffers = []
    for line in lines:
        header = HEADER.search(line)
        if not header:
            continue
        xr = []
        pair = False
        for size, desc, interrupts, ns in PASS.findall(line):
            if size != 'R' + canvas:
                continue
            slots = SLOT.findall(desc)
            if not slots or slots[0][0] != '0':
                continue
            fmt = slots[0][1]
            if fmt == 'RGB10A82PXR10':
                stage = 'XR10'
                counts['slots-' + str(len(slots))] += 1
                counts['interruptions'] += int(interrupts)
                target = desc.partition(',')[0]
                action = desc.split(',', 3)[-1]
                xr.append((target, action.partition('>')[0], ns))
            elif fmt in ('RGBA8Unorm', 'BGRA8Unorm'):
                stage = 'RGBA8'
            else:
                continue
            if ns != '?':
                times[stage].append(int(ns) / 1e6)
        if xr and header[1] != '?':
            times['XR10-buffer'].append(int(header[1]) / 1e6)
            if len(xr) == 1:
                action = xr[0][1]
                if action in ('Clear+Store', 'Load+Store') and xr[0][2] != '?':
                    name = 'single-clear' if action == 'Clear+Store' else 'single-reload'
                    times[name].append(int(xr[0][2]) / 1e6)
            if (len(xr) == 2 and xr[0][0] == xr[1][0]
                    and xr[0][1] == 'Clear+Store' and xr[1][1] == 'Load+Store'
                    and all(ns != '?' for _, _, ns in xr)):
                times['pair-first'].append(int(xr[0][2]) / 1e6)
                times['pair-reload'].append(int(xr[1][2]) / 1e6)
                # Calibrated GPU start shares the host timeline. Scheduling is
                # an earlier CPU marker, so the interval also includes dependencies.
                pair = True
        if stamps := SCHEDULE.search(line):
            start, record, commit, scheduled, retired = map(int, stamps.groups())
            if 0 < record <= commit <= scheduled <= start <= retired:
                buffers.append((start, start + int(header[1]), scheduled, pair))
                canvas_buffers.append((start, start + int(header[1]), scheduled, bool(xr)))
                if pair:
                    times['pair-record'].append((commit - record) / 1e6)
                    times['pair-submit'].append((scheduled - commit) / 1e6)
                    times['pair-to-gpu'].append((start - scheduled) / 1e6)
            elif pair:
                counts['invalid-timeline'] += 1
        if pair:
            times['XR10-pair'].append(sum(int(ns) for _, _, ns in xr) / 1e6)
    for wait, covered, earlier in queue_windows(buffers):
        times['queue-window'].append(wait / 1e6)
        times['queue-covered'].append(covered / 1e6)
        times['queue-prior-pair'].append(earlier / 1e6)
        times['queue-uncovered'].append((wait - covered) / 1e6)
    # The same target can be cleared in one buffer and reloaded in another.
    # Include every full-size XR10 buffer without guessing a swap from timing.
    for wait, covered, earlier in queue_windows(canvas_buffers):
        times['canvas-wait'].append(wait / 1e6)
        times['canvas-prior-xr'].append(earlier / 1e6)
        times['canvas-prior-other'].append((covered - earlier) / 1e6)
        times['canvas-uncovered'].append((wait - covered) / 1e6)
    return times, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canvas', help='guest size, e.g. 1688x1902')
    parser.add_argument('logs', nargs='+', type=Path)
    args = parser.parse_args()
    for path in args.logs:
        with path.open(errors='replace') as source:
            times, counts = analyze(source, args.canvas)
        print(path, dict(counts))
        for name, samples in sorted(times.items()):
            print(f'{name:12} n={len(samples):5} median={statistics.median(samples):6.2f} '
                  f'p95={p95(samples):6.2f} mean={statistics.mean(samples):6.2f} ms')
        if not times:
            print('No timed samples for this canvas.')


if __name__ == '__main__':
    main()
