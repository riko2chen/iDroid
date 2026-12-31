#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a single, replayable trial against an already provisioned fitted Duo."""
import argparse
import csv
import json
from pathlib import Path
import random
import re
import subprocess
import time

import hl_device as dev
import hl_interaction
import hl_profile

ROOT = dev.HERE.parents[1]
LAYOUTS = {'inner-today': 0, 'inner-grids': 1, 'inner-app-library': 2,
           'cover-today': 0, 'cover-home': 1, 'cover-page2': 2, 'cover-app-library': 3}


EXTRA = ['inner-settings', 'cover-settings', 'inner-settings-fold', 'cover-settings-fold',
         'inner-fold', 'cover-fold']


def gestures(split, seed, case):
    if 'settings' in case:
        return hl_interaction.settings_plan(split, seed, case.startswith('inner'))
    cover = case.startswith('cover')
    if split == 'fixed':
        # On the fitted cover the host's floating handle intercepts the
        # standard 82%,58% start. Use the same lane as page navigation,
        # and record this plan so old traces cannot be paired with it.
        if cover:
            return ','.join(['850/82/18/74', '850/18/82/74'] * 6)
        return ''
    # Independent streams: a held-out episode is not a prefix of a training run.
    rng = random.Random(f'{split}/{seed}/{case}/v1')
    durations = [420, 850, 1350] * 2
    rng.shuffle(durations)
    seq = []
    for ms in durations:
        edge = rng.randint(17, 32)
        y = rng.randint(65 if cover else 54, 78)
        xr = 100 - edge
        if case.endswith('library') or ('grids' in case and rng.getrandbits(1)):
            xr, edge = edge, xr
        for a, b in ((xr, edge), (edge, xr)):
            seq.append(f'{ms + rng.randint(-80, 80)}/{a}/{b}/{y}')
    return ','.join(seq)


def thermal(env):
    return next((int(s.split(':')[-1]) for s in env if s.startswith('Thermal Status:')), None)


def telemetry(env):
    out = {'thermal': thermal(env)}
    for row in env:
        if row.startswith('cpu '):
            out['cpu_ticks'] = list(map(int, row.split()[1:9]))
        elif re.fullmatch(r'\s*\d+\s+\d+', row):
            a, b = map(int, row.split())
            if b:
                out['kgsl_last_window_pct'] = round(100 * a / b, 2)
        elif row.strip().startswith('temperature:'):
            out['battery_c'] = float(row.split()[-1]) / 10
        elif m := re.search(r'TOTAL PSS:\s*(\d+)', row):
            out['panel_pss_kb'] = int(m[1])
    return out


def resync(directory, target, observations):
    directory.mkdir(exist_ok=True)
    # Persist the state *before* navigation. Never mask a defective first frame.
    inner = target.startswith('inner')
    w, h = (2200, 2480) if inner else (1172, 2748)
    for step in range(4):
        seen = dev.capture(directory / f'start-{step}.png')
        observations.append(seen)
        kind = seen['kind']
        if seen['issues'] or kind not in LAYOUTS or kind.startswith('inner') != inner:
            raise ValueError('invalid starting layout ' + repr(seen))
        if target == kind:
            return
        if step == 3:
            break
        a, b = (.83, .34 if inner else .18)
        if LAYOUTS[target] < LAYOUTS[kind]:
            a, b = b, a
        dev.foreground()
        dev.shell(f'input swipe {int(a*w)} {int(h*.74)} {int(b*w)} {int(h*.74)} 450')
        time.sleep(2)
    raise ValueError('requested screen was not reached')


def record(root, row):
    # A JSON line is the durable event. Summary is always rebuildable.
    with (root / 'trials.jsonl').open('a') as f:
        print(json.dumps(row, ensure_ascii=False, sort_keys=True), file=f)
    with (root / 'summary.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow('trial split case seed result thermal window_fps interval_fps p50 p95 p99 low1 busy_ms queue_p50 xr10'.split())
        for line in (root / 'trials.jsonl').read_text().splitlines():
            r = json.loads(line)
            m = r.get('metrics', {})
            g = m.get('gpu', {})
            writer.writerow([r[k] for k in ('trial', 'split', 'case', 'seed', 'result')] +
                            [r.get('before', {}).get('thermal'), m.get('window_fps'), m.get('fps')] +
                            [m.get('gap_ms', {}).get(k) for k in ('p50', 'p95', 'p99')] +
                            [m.get('low1'), g.get('busy_ms'), (g.get('queue_ms') or {}).get('p50'),
                             g.get('xr10_per_swap')])


def episode(args, props, output, case, i):
    slug = f'{args.trial}-{i:03}-{case}'
    directory = output / slug
    directory.mkdir()
    inner = case.startswith('inner')
    row = dict(trial=args.trial, split=args.split, seed=args.seed+i, case=case,
               evidence=slug, hypothesis=args.hypothesis, device=props, screenshots=[],
               result='invalid', plan=gestures(args.split, args.seed+i, case))
    try:
        if i == 0 and args.cover_boot:
            hl_interaction.check(directory, row, 'cover-boot', [k for k in LAYOUTS if k.startswith('cover')])
        if dev.shell('cmd device_state print-state') != str(int(inner)):
            dev.panel(inner)
        target = case if case in LAYOUTS else 'inner-grids' if inner else 'cover-home'
        resync(directory, target, row['screenshots'])
        env = dev.environment()
        row['before'] = telemetry(env)
        (directory / 'before.txt').write_text('\n'.join(env))
        if thermal(env) is None or thermal(env) >= 3:
            raise RuntimeError('missing thermal state or severe throttling')
        if 'settings' in case:
            hl_interaction.settings(directory, row, inner, case.endswith('fold'))
        else:
            if case.endswith('fold'):
                for j in range(4):
                    dest = not inner if j % 2 == 0 else inner
                    dev.panel(dest)
                    kinds = [k for k in LAYOUTS if k.startswith('inner') == dest]
                    hl_interaction.check(directory, row, f'hinge-{j}', kinds)
                resync(directory / 'returned', target, row['screenshots'])
            row['metrics'] = dev.drag(directory, inner, row['plan'])
        env = dev.environment()
        row['after'] = telemetry(env)
        (directory / 'after.txt').write_text('\n'.join(env))
        end = dev.capture(directory / 'end.png')
        row['screenshots'].append(end)
        if end['issues'] or end['kind'] not in LAYOUTS or end['kind'].startswith('inner') != inner:
            raise ValueError('invalid ending layout')
        if thermal(env) is None or thermal(env) >= 3:
            raise RuntimeError('missing thermal state or severe throttling')
        if row['before'].get('cpu_ticks') and row['after'].get('cpu_ticks'):
            ticks = [a-b for a,b in zip(row['after']['cpu_ticks'], row['before']['cpu_ticks'])]
            if sum(ticks) > 0:
                row['cpu_nonidle_pct'] = round(100 * (1 - sum(ticks[3:5]) / sum(ticks)), 2)
        row['result'] = 'measured'
    except Exception as exc:
        row['failure'] = str(exc)
        raise
    finally:
        record(output, row)
        print(slug, row['result'], 'window_fps', row.get('metrics', {}).get('window_fps'), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--helper', required=True, type=Path)
    parser.add_argument('--root', default=ROOT/'build'/'hl', type=Path)
    parser.add_argument('--trial', required=True)
    parser.add_argument('--hypothesis', required=True)
    parser.add_argument('--split', choices=['fixed','train','validation'], required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--cases', nargs='+', choices=list(LAYOUTS)+EXTRA, default=['inner-today','cover-home','cover-home','inner-today'])
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--profile', choices=hl_profile.PROFILES, default='current')
    parser.add_argument('--cover-boot', action='store_true', help='restart guest on the cover')
    parser.add_argument('--build', type=Path, help='explicit local builder writing $HL_APK')
    parser.add_argument('--apk', type=Path, help='install this signed iDroid update in place')
    args = parser.parse_args()
    if args.build and not args.apk:
        parser.error('--build requires --apk')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', args.trial) or args.repeat < 1:
        parser.error('expected lowercase trial and positive repeat')
    output = args.root
    output.mkdir(parents=True, exist_ok=True)
    cases = list(args.cases) * args.repeat
    if args.split != 'fixed':
        random.Random(f'{args.split}/{args.seed}/order').shuffle(cases)
    with dev.exclusive(args.serial, args.helper):
        trial = output / args.trial
        trial.mkdir()
        paths = ('kernel', 'gpu', 'guest', 'app', 'scripts')
        patch = dev.run('git', 'diff', 'HEAD', '--', *paths, cwd=ROOT)
        for item in dev.run('git', 'ls-files', '-z', '--others', '--exclude-standard', '--',
                            *paths, cwd=ROOT).decode().split('\0'):
            if item and Path(item).suffix in ('.py', '.sh', '.h', '.cpp', '.c', '.comp', '.rs', '.m', '.mm', '.patch', '.java'):
                diff = subprocess.run(['git', 'diff', '--no-index', '--', '/dev/null', item],
                                      stdout=subprocess.PIPE, cwd=ROOT)
                if diff.returncode not in (0, 1):
                    diff.check_returncode()
                patch += diff.stdout
        (trial / 'changes.diff').write_bytes(patch)
        with hl_profile.activate(args, trial):
            props = dict(phone=dev.props(), profile=args.profile, cover_boot=args.cover_boot, git=dev.run('git', 'rev-parse', 'HEAD', cwd=ROOT).decode().strip(),
                         changes_sha256=dev.sha_bytes(patch), helper_sha256=dev.sha(args.helper),
                         configs={k: dev.sha_bytes(dev.read_config(k)) for k in ('gpu-host.args', 'ikernel.args')})
            (trial / 'plan.json').write_text(json.dumps(dict(cases=cases, seed=args.seed, split=args.split,
                                                              hypothesis=args.hypothesis, **props), indent=2))
            for i, case in enumerate(cases):
                episode(args, props, output, case, i)


if __name__ == '__main__':
    main()
