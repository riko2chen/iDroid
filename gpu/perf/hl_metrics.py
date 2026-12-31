# SPDX-License-Identifier: GPL-3.0-or-later
"""Duo trial measurements. No scoring of a heartbeat or submitted frames as FPS."""
from collections import Counter
import math
import re
import statistics
from pathlib import Path

import duo_cadence
import duo_dependencies
import duo_glass
import duo_passes
import hl_footprint

AREA = re.compile(r' xr10area=(\d+):(\w+):([^: ]+):([^: ]+):([0-9,x]+|-)')


def area_totals(lines):
    """Keep unaligned potential savings separate from applied, aligned work."""
    counts = Counter()
    before = after = potential = 0

    def rectangle(value):
        left, top, width, height = map(int, re.split(r'[,x]', value))
        return left, top, left + width, top + height

    def pixels(r):
        return (r[2] - r[0]) * (r[3] - r[1])

    for line in lines:
        for _, kind, original, chosen, candidate in AREA.findall(line):
            b, c = rectangle(original), rectangle(chosen)
            if not (b[0] <= c[0] < c[2] <= b[2] and b[1] <= c[1] < c[3] <= b[3]):
                raise ValueError('applied area outside original bounds')
            counts[kind] += 1
            before += pixels(b)
            after += pixels(c)
            if candidate != '-':
                potential += max(0, pixels(b) - pixels(rectangle(candidate)))
            if b != c:
                counts['applied'] += 1
    if before:
        return dict(counts=dict(counts), original_px=before, actual_px=after,
                    raw_possible_px=potential, actual_saved_px=before-after)


def quantiles(values):
    xs = sorted(values)
    if not xs:
        return None
    return {'n': len(xs), 'p50': round(statistics.median(xs), 3),
            'p95': round(xs[math.ceil(.95 * len(xs)) - 1], 3),
            'p99': round(xs[math.ceil(.99 * len(xs)) - 1], 3),
            'max': round(xs[-1], 3)}


def presented(times):
    stamps = sorted(set(t for t in times if 0 < t < 2**63 - 1))
    if len(stamps) < 2:
        raise ValueError('Missing independent SurfaceFlinger timestamps')
    gaps = [(b - a) / 1e6 for a, b in zip(stamps, stamps[1:])]
    # Reciprocal of the mean of the slowest ceil(1%) frame intervals.
    tail = sorted(gaps, reverse=True)[:math.ceil(len(gaps) / 100)]
    return dict(fps=round(1000 / statistics.mean(gaps), 2),
                low1=round(1000 / statistics.mean(tail), 2), gap_ms=quantiles(gaps),
                gap_over_1beat=sum(x > 8.75 for x in gaps), duration_ms=round(sum(gaps), 2))


def union(intervals, lo, hi):
    last = lo
    elapsed = 0
    for start, end in sorted(intervals):
        left = max(start, last)
        right = min(end, hi)
        if right > left:
            elapsed += right - left
            last = right
    return elapsed


def reload_path(desc, interrupts):
    """Classify a whole pass. Its duration does not isolate attachment IO."""
    if int(interrupts):
        return 'interrupted'
    slots = {int(i) for i in re.findall(r'/(\d+)#\d+,[^,/]+,Memoryless,', desc)}
    if not slots:
        return 'no scratch colour'
    discard = re.search(r'~([0-9a-f]+)(?::[ds]+)?$', desc)
    if discard and all(int(discard[1], 16) >> i & 1 for i in slots):
        return 'scratch colours discarded'
    return 'other scratch colour'


def gpu(lines, canvas, lo=0, hi=2**63, *, long_enqueues=()):
    swaps = sorted({int(m[1]) for line in lines if (m := duo_glass.SWAP.search(line))
                    and lo <= int(m[1]) < hi})
    if len(swaps) < 2:
        return {}
    first, last = swaps[0], swaps[-1]
    # Normalize by complete inter-swap intervals, excluding both partial edges.
    n = len(swaps) - 1
    busy, xr = [], []
    stages, duration = Counter(), Counter()
    reload_counts, reload_ns = Counter(), Counter()
    chain_counts, chain_ns = Counter(), Counter()
    paths, path_ns = Counter(), Counter()
    samples = []
    missing = invalid = 0
    for line in lines:
        if 'm2v-passes ' not in line:
            continue
        m = duo_passes.SCHEDULE.search(line)
        header = duo_passes.HEADER.search(line)
        if not m or not header or header[1] == '?':
            missing += 1
            continue
        start, record, commit, sched, retired = map(int, m.groups())
        ns = int(header[1])
        if not 0 < record <= commit <= sched <= start < start + ns <= retired:
            invalid += 1
            continue
        busy.append((start, start + ns))
        if not first <= start < last:
            continue
        samples.append(line)
        if ' dep=' in line:
            for kind, shape, elapsed in duo_dependencies.reload_samples(line, canvas):
                if elapsed is not None:
                    reload_counts[kind] += 1
                    reload_ns[kind] += elapsed
                    if kind == 'chain' and shape:
                        chain_counts[shape] += 1
                        chain_ns[shape] += elapsed
        for size, desc, interrupts, elapsed in duo_passes.PASS.findall(line):
            if size == 'R' + canvas and ',RGB10A82PXR10,' in desc.partition('/')[2].partition('/')[0]:
                action = desc.split(',', 3)[3].partition('>')[0]
                stages[action] += 1
                if elapsed != '?':
                    duration[action] += int(elapsed)
                    if action == 'Load+Store':
                        path = reload_path(desc, interrupts)
                        paths[path] += 1
                        path_ns[path] += int(elapsed)
                xr.append(start)
    times, _ = duo_passes.analyze(samples, canvas)
    result = dict(swaps=n, valid_buffers=len(busy), missing=missing, invalid=invalid,
                  xr10=dict(stages), tight=sum('duo queue:' in line for line in lines))
    if any(' dep=' in line for line in samples):
        result['probe'] = True
    if any(' uvdraw=' in line or ' batch=' in line or ' firstdraw=' in line for line in lines):
        # Sampled data is sufficient for topology, never for per-frame cost.
        result['probe'] = True
        return result
    if busy and xr:
        if paths and paths.total() == stages['Load+Store'] and not missing and not invalid:
            result['reload_paths'] = {
                k: dict(count=count, ms_per_swap=round(path_ns[k] / n / 1e6, 3))
                for k, count in paths.items()}
        if long_enqueues and not missing and not invalid:
            result['long_enqueue_overlap'] = gpu_overlap(busy, long_enqueues)
        if (reload_counts and reload_counts.total() == stages['Load+Store'] and
                not missing and not invalid):
            result['reload_bindings'] = {
                k: dict(count=count, ms_per_swap=round(reload_ns[k] / n / 1e6, 3))
                for k, count in reload_counts.items()}
            # Subset of 'chain'. Charge only the final reload. The sizes
            # describe intervening passes, not a proven sampling footprint.
            if chain_ns:
                result['top_reload_chains'] = [
                    dict(sizes=list(shape), count=chain_counts[shape],
                         ms_per_swap=round(ns / n / 1e6, 3))
                    for shape, ns in chain_ns.most_common(8)]
        result.update(busy_ms=round(union(busy, first, last) / n / 1e6, 3),
                      xr10_per_swap=round(len(xr) / n, 3),
                      stage_ms_per_swap={k: round(t / n / 1e6, 3) for k, t in duration.items()},
                      queue_ms=quantiles(times['canvas-wait']),
                      uncovered_ms=quantiles(times['canvas-uncovered']),
                      prior_xr_ms=quantiles(times['canvas-prior-xr']))
    return result


def cadence(lines, display, swaps, delivered):
    """Join by swap identity. Guest ticks and Android ns have different epochs."""
    targets = {}
    duplicate = set()
    for line in lines:
        if match := duo_cadence.CADENCE.search(line):
            panel, swap, submitted, requested = map(int, match.groups())
            if swap in targets:
                duplicate.add(swap)
            if panel == display and submitted and requested:
                targets[swap] = submitted, requested
    lead, transit = [], []
    late = 0
    for swap, sent in delivered.items():
        if swap in duplicate or swap not in swaps or swap not in targets or sent < swaps[swap]:
            continue
        submitted, requested = targets[swap]
        lead.append((requested - submitted) / duo_cadence.TICKS_PER_MS)
        transit.append((sent - swaps[swap]) / 1e6)
        # Swap enqueue is later than cadence logging. If this lower bound
        # already exhausts the remaining lead, delivery cannot meet the request.
        late += transit[-1] > lead[-1]
    return dict(lead_ms=quantiles(lead), enqueued_to_sent_ms=quantiles(transit),
                late_before_delivery=late, joined=len(lead))


def gpu_overlap(busy, gaps):
    """Coverage by recorded GPU work. Uncovered time has no CPU attribution."""
    coverage, uncovered = [], []
    for start, end in gaps:
        if end <= start:
            raise ValueError('nonpositive enqueue interval')
        work = union(busy, start, end)
        coverage.append(100 * work / (end - start))
        uncovered.append((end - start - work) / 1e6)
    return dict(covered_pct=quantiles(coverage), uncovered_ms=quantiles(uncovered))


def long_gaps(sf, glass, groups, swaps, *, limit=12_000_000, enqueues=None):
    """First stage with a long *interval* in a matched pair, not a cause label."""
    sent = {key: t for _, group in groups for key, t in group.items()}
    inverse = {}
    for key, (shown, _, _) in glass.items():
        if shown not in sf or key not in sent or key[1] not in swaps:
            continue
        entry = (swaps[key[1]], sent[key], key)
        inverse[shown] = entry if shown not in inverse and entry[0] <= entry[1] <= shown else None
    counts = Counter()
    times = sorted(sf)
    for t, u in zip(times, times[1:]):
        if u - t < limit:
            continue
        if not inverse.get(t) or not inverse.get(u):
            counts['unmatched'] += 1
            continue
        a, b, k = inverse[t]
        d, e, h = inverse[u]
        if h != (k[0]+1, k[1]+1):
            counts['nonconsecutive'] += 1
        elif d-a >= limit:
            counts['enqueued'] += 1
            if enqueues is not None:
                enqueues.append((a, d))
        elif e-b >= limit:
            counts['sent'] += 1
        else:
            counts['presentation'] += 1
    return dict(counts)


def analyze(sf, data, kernel, inner):
    log = Path(sf).read_text(errors='replace').splitlines()
    stamps = {int(m[1]) for line in log if (m := duo_glass.SF.match(line))}
    lo, hi = [int(next(line.split()[1] for line in log if line.startswith(key + ' ')))
              for key in ('input_start', 'input_end')]
    if hi <= lo or not stamps or min(stamps) < lo or max(stamps) > hi:
        raise ValueError('invalid or stale presentation window')
    timing = presented(stamps)
    timing.update(window_fps=round(len(stamps) * 1e9 / (hi - lo), 2),
                  command_to_first_ms=round((min(stamps) - lo) / 1e6, 3))
    lines = []
    for path in (data, kernel):
        if path and Path(path).is_file():
            lines.extend(Path(path).read_text(errors='replace').splitlines())
    # Traced runs have separate overhead. Do not splice them into clean FPS.
    groups, glass, _, sfset, _, swaps, _, _ = duo_glass.collect(lines + log)
    # Log tails can include idle CA ticks recorded while pulling the host trace.
    # Use the drawn swap anchor on the Android clock to keep whole pairs.
    events = [line for line in lines if (m := duo_cadence.CADENCE.search(line))
              and lo <= swaps.get(int(m[2]), -1) < hi]
    v = duo_cadence.sample(events, int(inner))
    tracing = [line for line in lines if 'idroid ca demand ' in line]
    if tracing:
        rates = [tuple(map(int, match.groups())) for line in tracing if
                 (match := re.search(r'periods_60_80_120_other=(\d+):(\d+):(\d+):(\d+)', line))]
        timing['vote_trace'] = dict(
            reasons=dict(Counter(m[1] for line in tracing if (m := re.search(r'reason=(\w+)', line)))),
            stops=len(rates), last_event_stop='demand stop' in tracing[-1],
            completed_periods=dict(zip(('60', '80', '120', 'other'), map(sum, zip(*rates)))))
    req = Counter()
    for value in v['request']:
        tier = min((60, 80, 120), key=lambda hz: abs(value - 1000 / hz))
        req[str(tier) if abs(value - 1000 / tier) < .4 else 'other'] += 1
    # A multiple of 8.33ms can also be one or more missed beats.
    long_enqueues = []
    timing['gaps_50ms'] = long_gaps(sfset, glass, groups, swaps, limit=50_000_000,
                                    enqueues=long_enqueues)
    timing.update(request_intervals=dict(req), submit_ms=quantiles(v['submit']), areas=area_totals(lines),
                  gpu=gpu(lines, '1688x1902' if inner else '780x1828', lo, hi,
                          long_enqueues=long_enqueues))
    footprint = hl_footprint.observe(lines, '1688x1902' if inner else '780x1828')
    if footprint:
        timing['footprint'] = footprint
    coverage = Path(sf).with_name('pass-coverage')
    if timing['gpu']:
        mode = coverage.read_text().strip() if coverage.is_file() else None
        if mode == 'dependencies':
            # Binding traces perturb timing even with every buffer queried.
            # Exclude these runs from performance comparisons and policy training.
            timing['gpu']['probe'] = True
        elif mode != 'full':
            timing['gpu'] = {'probe': True}
    delivered = {swap: sent for _, group in groups for (_, swap), sent in group.items()
                 if lo <= swaps.get(swap, -1) < hi}
    timing['deadline'] = cadence(lines, int(inner), swaps, delivered)
    matched = {t for t, _, _ in glass.values()} & sfset
    timing['matched_glass'] = len(matched)
    timing['gaps_12ms'] = long_gaps(sfset, glass, groups, swaps)
    timing['swap_to_glass_ms'] = quantiles(
        (t - swaps[swap]) / 1e6 for (_, swap), (t, _, _) in glass.items()
        if t in matched and swap in swaps and t >= swaps[swap])
    return timing
