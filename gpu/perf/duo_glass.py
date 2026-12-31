# SPDX-License-Identifier: GPL-3.0-or-later
"""Join a single --trace-frames run with optional panel logcat and app-drag output."""
import argparse
import fileinput
import re
import statistics

from duo_cadence import p95

SWAP = re.compile(r'frame: op=swap .*?swap_ns=(\d+) .*?swap=(\d+) .*?state=drawn ')
DELIVERY = re.compile(r'delivery: seq=(\d+) swap=(\d+) sent=(\d+)')
GLASS = re.compile(r'glass: seq=(\d+) swap=(\d+) ns=(\d+) lead=(\d+) ready_age=(\d+)')
PANEL = re.compile(r'display-trace: seq=(\d+) start=(\d+) end=(\d+) skip=(\d+) had=(\d+)')
READY = re.compile(r'display-ready: seq=(\d+) submit=(\d+) signal=(\d+) latch=(\d+) glass=(\d+)')
RECEIVED = re.compile(r'display-trace: seq=(\d+) .* received=(\d+)')
UNLATCHED = re.compile(r'display-unlatched: seq=(\d+)')
RATE = re.compile(r'the display: live refresh ([\d.]+) Hz')
SF = re.compile(r'^sf: ns=(\d+)$')


def collect(lines):
    """Group consecutive deliveries by reported rate. Never join across host restarts."""
    groups = [(None, {})]
    glass, panel, sf, swaps = {}, {}, set(), {}
    seen, unlatched = set(), set()
    received, fences = {}, {}
    for line in lines:
        if match := RATE.search(line):
            groups.append((float(match[1]), {}))
        elif match := DELIVERY.search(line):
            seq, swap, sent = map(int, match.groups())
            if seq in seen:
                raise ValueError('expected a single host run, found repeated delivery sequence')
            seen.add(seq)
            groups[-1][1][seq, swap] = sent
        elif match := GLASS.search(line):
            seq, swap, ns, lead, ready_age = map(int, match.groups())
            glass[seq, swap] = ns, lead, ready_age
        elif match := SWAP.search(line):
            start, swap = map(int, match.groups())
            if swap and start:
                swaps[swap] = start
        elif match := PANEL.search(line):
            seq, start, end, skip, had = map(int, match.groups())
            panel[seq] = start, end, skip, had
            if stamp := RECEIVED.search(line):
                received[seq] = int(stamp[2])
        elif match := READY.search(line):
            seq, submit, signal, latch, glass_ns = map(int, match.groups())
            fences[seq] = submit, signal, glass_ns
        elif match := UNLATCHED.search(line):
            unlatched.add(int(match[1]))
        elif match := SF.search(line):
            sf.add(int(match[1]))
    return groups, glass, panel, sf, unlatched, swaps, received, fences


def measure(groups, glass, panel, sf, unlatched, swaps, received, fences):
    # Missing callbacks can also mean that the trace ended early or a fence was
    # unavailable. Never infer a drop from one missing timestamp.
    sent_count = skipped = observed = replaced = 0
    latency, transit, apply, gaps = [], [], [], []
    presented = set()
    total = []
    stages = {k: [] for k in ('receive', 'pace', 'prepare', 'overlap', 'tail')}
    for group in groups:
        times = set()
        previous = {}
        for key, sent in group.items():
            sent_count += 1
            if not sent:
                continue
            if key[0] in panel:
                start, end, skip, had = panel[key[0]]
                if sent <= start <= end < sent + 1_000_000_000:
                    observed += 1
                    skipped += skip
                    replaced += key[0] in unlatched
                    if had and not skip:
                        apply.append((end - start) / 1e6)
            ns, _, ready_age = glass.get(key, (0, 0, 0))
            if ns <= sent:
                continue
            times.add(ns)
            seq = key[0]
            submit, signal, shown = fences.get(seq, (0, 0, 0))
            recv = received.get(seq, 0)
            begin = panel.get(seq, (0,))[0]
            ready = max(submit, signal)
            if shown == ns and signal and sent <= recv <= begin <= submit <= ready <= ns:
                # The acquire fence is alive during listener pacing too. Split
                # only its remaining wait, at the previous frame's signal.
                previous[seq] = signal
                if seq - 1 in previous:
                    split = min(ready, max(submit, previous[seq - 1]))
                    marks = (sent, recv, begin, submit, split, ready)
                    for values, a, b in zip(stages.values(), marks, marks[1:]):
                        values.append((b - a) / 1e6)
            if 0 < swaps.get(key[1], 0) <= sent:
                total.append((ns - swaps[key[1]]) / 1e6)
            latency.append((ns - sent) / 1e6)
            if 0 < ready_age <= ns - sent:
                transit.append((ns - sent - ready_age) / 1e6)
        presented.update(times)
        ordered = sorted(times)
        gaps.extend((b - a) / 1e6 for a, b in zip(ordered, ordered[1:]))
    return dict(sent=sent_count, timed=len(latency), distinct=len(presented),
                matched=len(presented & sf) if sf else None, skips=(skipped, observed), unlatched=replaced,
                gaps=gaps, total=total, latency=latency, transit=transit, apply=apply, **stages)


def report(name, data):
    print(name, *(f'{k}={v}' for k, v in data.items() if not isinstance(v, list) and v is not None))
    if data['gaps']:
        print(f"  timed presentations: {1000 / statistics.mean(data['gaps']):.1f} FPS")
    if data['receive']:
        keys = ('receive', 'pace', 'prepare', 'overlap', 'tail')
        parts = ' '.join(f'{k}={statistics.mean(data[k]):.2f}' for k in keys)
        print(f"  send to ready, consecutive pairs n={len(data['receive'])}, means (ms): {parts}")
    for k in ('gaps', 'total', 'latency', 'transit', 'apply'):
        v = data[k]
        if v:
            print(f'  {k:8} n={len(v)} median={statistics.median(v):.2f} p95={p95(v):.2f} ms')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', nargs='+')
    args = parser.parse_args()
    with fileinput.input(args.logs) as lines:
        groups, *feedback = collect(lines)
    report('whole run', measure([{k: v for _, g in groups for k, v in g.items()}], *feedback))
    for rate in sorted({hz for hz, g in groups if hz and g}):
        report(f'{rate:g} Hz at send', measure([g for hz, g in groups if hz == rate], *feedback))
