#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild evidence from recorded trials and veto unsafe comparisons."""
from collections import Counter
import argparse
import json
from pathlib import Path

import hl_metrics


def replay(root, row):
    directory = root / row['evidence']
    if row['result'] == 'measured' and (directory / 'present.log').is_file():
        row['metrics'] = hl_metrics.analyze(directory/'present.log', directory/'gpu-host',
                                            directory/'ikernel', row['case'].startswith('inner'))
    return row


def compare(base, cand):
    problems = []
    if any(b.get('result') != 'measured' for b in [base, cand]):
        return ['incomplete or invalid episode'], {}
    if any(not b['screenshots'] or any(s['issues'] for s in b['screenshots']) for b in [base, cand]):
        return ['layout veto'], {}
    for key in ['case', 'plan', 'split', 'seed']:
        if base[key] != cand[key]:
            problems.append('different ' + key)
    if base['device']['phone'][0] != cand['device']['phone'][0]:
        problems.append('different firmware')
    for when in ('before', 'after'):
        a, b = base[when], cand[when]
        if (a.get('thermal') is None or a['thermal'] != b.get('thermal') or
                a.get('battery_c') is None or b.get('battery_c') is None or
                abs(a['battery_c'] - b['battery_c']) > 1):
            problems.append('unmatched thermal state ' + when)
    if any(r['device'].get('profile', 'current') in
           ['uv', 'dependencies', 'tasks', 'tasks-home', 'batch', 'ca-trace', 'current'] for r in [base, cand]):
        problems.append('probe or unclassified configuration')
    if any(r['metrics']['gpu'].get('probe') or r['metrics']['gpu'].get('missing') or
           r['metrics']['gpu'].get('invalid') for r in [base, cand]):
        problems.append('incomplete or instrumented GPU trace')
    if bool(base['metrics']['gpu']) != bool(cand['metrics']['gpu']):
        problems.append('different instrumentation')
    if base['screenshots'][0]['kind'] != cand['screenshots'][0]['kind']:
        problems.append('different starting state')
    if base['screenshots'][-1]['kind'] != cand['screenshots'][-1]['kind']:
        problems.append('different ending state')
    a, b = base['metrics'], cand['metrics']
    delta = {}
    for key in ['window_fps', 'low1', 'command_to_first_ms']:
        delta[key] = round(b[key] - a[key], 3)
    for key in ['busy_ms', 'xr10_per_swap']:
        if key in a['gpu'] and key in b['gpu']:
            delta[key] = round(b['gpu'][key] - a['gpu'][key], 3)
    for key in ['p50', 'p95', 'p99']:
        delta[key] = round(b['gap_ms'][key] - a['gap_ms'][key], 3)
    if delta['window_fps'] <= 0 or delta['low1'] < 0 or any(delta[k] > 0 for k in ['p95','p99']):
        problems.append('no consistent cadence improvement')
    if delta['command_to_first_ms'] > 0:
        problems.append('slower initial response')
    for phase, x in base.get('transitions', {}).items():
        y = cand.get('transitions', {}).get(phase, {})
        if x.get('launch') != y.get('launch') or x.get('launch') == 'unknown':
            problems.append('unmatched launch state')
        if not y or y['command_to_first_ms'] > x['command_to_first_ms']:
            problems.append('missing or slower ' + phase)
    return problems, delta


def review(root, baseline, candidate):
    rows = [replay(root, row) for row in map(json.loads, (root/'trials.jsonl').read_text().splitlines())
            if row['trial'] in (baseline, candidate)]
    arms = [[r for r in rows if r['trial'] == trial] for trial in (baseline, candidate)]
    counts = Counter()
    pairs = []
    if len(arms[0]) != len(arms[1]) or not all(arms):
        counts['unpaired episodes'] += 1
    for a, b in zip(*arms):
        issues, delta = compare(a, b)
        counts.update(issues)
        pairs.append(dict(base=a['evidence'], candidate=b['evidence'], issues=issues, delta=delta))
    # Safe deployment still requires visual, latency, fold and sustained holdout review by the agent.
    return dict(verdict='hold' if counts else 'needs independent review', reasons=dict(counts), pairs=pairs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('baseline')
    parser.add_argument('candidate', nargs='?', help='omit to replay just the baseline trial')
    args = parser.parse_args()
    if args.candidate:
        print(json.dumps(review(args.root, args.baseline, args.candidate), indent=2))
    else:
        seen = False
        with (args.root/'trials.jsonl').open() as log:
            for row in map(json.loads, log):
                if row['trial'] == args.baseline:
                    print(json.dumps(replay(args.root, row), ensure_ascii=False))
                    seen = True
        if not seen:
            parser.error('unknown trial')
