#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""One native learning iteration from previously recorded episodes, without adb."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

from hl_pack import compile_traces

HERE = Path(__file__).resolve().parent


def run(root, out, training, holdout, hypothesis, iterations):
    if set(training) & set(holdout):
        raise ValueError('a trial cannot also be its own holdout')
    out.mkdir(parents=True, exist_ok=False)
    sources = {}
    for name in ('hl_policy.h', 'hl_replay.cpp', 'hl_pack.py', 'hl_offline.py'):
        file = out/name
        shutil.copyfile(HERE/name, file)
        sources[name] = hashlib.sha256(file.read_bytes()).hexdigest()
    started = time.perf_counter()
    meta = dict(hypothesis=hypothesis, iterations=iterations, sources=sources,
                checkout=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=HERE, text=True).strip(),
                verdict='offline only', splits={})
    exe = out/'hl-replay'
    subprocess.run(['c++', '-std=c++20', '-O3', '-Wall', '-Wextra', '-Werror',
                    str(out/'hl_replay.cpp'), '-o', str(exe)], check=True)
    for split, names in [('train', training), ('holdout', holdout)]:
        if not names:
            continue
        packed = compile_traces(root, names)
        path = out/(split+'.gpu')
        path.write_bytes(packed)
        result = subprocess.run([str(exe), str(path), str(iterations)],
                                text=True, capture_output=True, check=True)
        (out/(split+'.csv')).write_text(result.stdout)
        meta['splits'][split] = dict(trials=names, sha256=hashlib.sha256(packed).hexdigest(),
                                     timing=result.stderr.strip())
        print(split, result.stderr.strip())
        for r in csv.DictReader(result.stdout.splitlines()):
            print(r['case'], r['policy'], 'wait error p50/p95 ms', r['wait_abs_p50_ms'], r['wait_abs_p95_ms'])
    meta['including_build_and_packing_s'] = round(time.perf_counter()-started, 3)
    (out/'experiment.json').write_text(json.dumps(meta, indent=2, ensure_ascii=False)+'\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path, help='fresh output directory, e.g. build/offline-v1')
    p.add_argument('--root', type=Path, default=HERE.parents[1]/'build'/'hl')
    p.add_argument('--train', nargs='+', required=True)
    p.add_argument('--holdout', nargs='+', default=[])
    p.add_argument('--hypothesis', required=True)
    p.add_argument('--iterations', type=int, default=100)
    a = p.parse_args()
    run(a.root, a.out, a.train, a.holdout, a.hypothesis, a.iterations)
