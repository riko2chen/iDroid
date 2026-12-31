#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile complete Duo GPU traces for an offline native policy loop."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import duo_glass
import duo_passes
import hl_metrics


def pack(path, inner):
    # Sampled probes can have perfectly plausible monotonic timestamps.
    # Require positive evidence that this was an every-buffer timing run.
    if (path/'pass-coverage').read_text().strip() != 'full':
        raise ValueError('full pass coverage required')
    log = (path/'present.log').read_text()
    times = re.findall(r'^input_(start|end) (\d+)$', log, re.M)
    if [k for k, _ in times] != ['start', 'end']:
        raise ValueError('invalid command markers')
    begin, end = [int(t) for _, t in times]
    lines = (path/'gpu-host').read_text().splitlines()
    canvas = '1688x1902' if inner else '780x1828'
    swaps = sorted({int(m[1]) for l in lines if (m := duo_glass.SWAP.search(l))
                    and begin <= int(m[1]) < end})
    g = hl_metrics.gpu(lines, canvas, begin, end)
    if not g.get('busy_ms') or g.get('missing') or g.get('invalid') or g.get('probe'):
        raise ValueError('missing, sampled or invalid GPU trace')
    rows = []
    for line in lines:
        if 'm2v-passes ' not in line:
            continue
        start, _, _, scheduled, retired = map(int, duo_passes.SCHEDULE.search(line).groups())
        duration = int(duo_passes.HEADER.search(line)[1])
        if duration <= 0 or retired < start + duration:
            raise ValueError('invalid command duration')
        clear = reload = nc = nr = 0
        for size, desc, _, elapsed in duo_passes.PASS.findall(line):
            if size != 'R'+canvas or ',RGB10A82PXR10,' not in desc.split('/')[1]:
                continue
            if elapsed == '?':
                raise ValueError('missing XR10 interval')
            if ',Clear+Store>' in desc.split('/')[1]:
                clear += int(elapsed)
                nc += 1
            elif ',Load+Store>' in desc.split('/')[1]:
                reload += int(elapsed)
                nr += 1
        if clear + reload > duration:
            raise ValueError('overlapping XR10 stages')
        rows.append((start, scheduled, duration, retired, nc, nr, clear, reload))
    rows.sort()
    if any(a[0]+a[2] > b[0] for a,b in zip(rows, rows[1:])):
        raise ValueError('parallel execution needs a different replay engine')
    head = (path.name, int(inner), swaps[0], swaps[-1], len(swaps)-1, end-begin, len(rows))
    return ' '.join(map(str, head))+'\n'+''.join(' '.join(map(str, r))+'\n' for r in rows)


def compile_traces(root, trials):
    out, included = [], set()
    for r in map(json.loads, (root/'trials.jsonl').read_text().splitlines()):
        if r['trial'] not in trials:
            continue
        if (r['result'] != 'measured' or not r['screenshots'] or
                any(s['issues'] for s in r['screenshots'])):
            raise ValueError('failed case '+r['evidence'])
        path = (root/r['evidence']).resolve()
        if path.parent != root.resolve() or not re.fullmatch('[a-z0-9_-]+', path.name):
            raise ValueError('invalid episode')
        out.append(pack(path, r['case'].startswith('inner')))
        included.add(r['trial'])
    if included != set(trials):
        raise ValueError('trial missing')
    return ('HLGPU1\n'+''.join(out)).encode()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('trials', nargs='+')
    args = parser.parse_args()
    data = compile_traces(args.root, args.trials)
    args.out.write_bytes(data)
    print(args.out, len(data), hashlib.sha256(data).hexdigest())
