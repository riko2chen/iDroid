#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Replay only the ordered scissor test from real, private backboardd tasks."""
import argparse
import json
from pathlib import Path
import random
from statistics import median
import struct
import tempfile

if __package__:
    from . import benchmark, tasks, usb_replay
else:
    import benchmark, tasks, usb_replay


def boxes(p):
    # Only state known not to introduce additional draws or change the
    # scissor. Samplers and offsets are *not* ignorable for color rendering.
    if (p.fmt != 550 or p.samples != 1 or p.load not in (1, 2) or p.store != 1
            or p.level or p.slice or p.depth or p.flags & ~1536 or not p.target or not p.cb
            or p.ops[0][0] != 1 or p.ops[-1][0] != 4):
        return None
    rect = None
    result = []
    for tag, _, args in p.ops[1:-1]:
        if tag == 4101:
            x, y, w, h = args
            if x+w > p.width or y+h > p.height:
                return None
            rect = (x, y, x+w, y+h)
        elif tag in tasks.DRAWS:
            if rect is None:
                return None
            result.append(rect)
        elif tag not in (4096, 4097, 4098, 4099, 4100, 4134, 4135, 4163):
            return None
    return result if 0 < len(result) <= 256 else None


def choose(path, rng, sample):
    groups = {1: [], 2: []}
    rejected = 0
    full = {1: 0, 2: 0}
    draws = {1: 0, 2: 0}
    distinct = {1: 0, 2: 0}
    gaps = 0
    last = None
    for p in tasks.parse(path.read_bytes()):
        gaps += int(last is not None and p.serial != last+1)
        last = p.serial
        rects = boxes(p)
        if rects is None:
            rejected += 1
        else:
            full[p.load] += int((0, 0, p.width, p.height) in rects)
            draws[p.load] += len(rects)
            distinct[p.load] += len(set(rects))
            groups[p.load].append((p.width, p.height, p.serial, p.load, rects))
    selected = []
    for group in groups.values():
        # Stratify by draw count so infrequent high-cost passes are represented.
        group.sort(key=lambda x: len(x[-1]))
        if len(group) < sample:
            raise ValueError("insufficient eligible passes per load action")
        for i in range(sample):
            selected.append(rng.choice(group[i*len(group)//sample:(i+1)*len(group)//sample]))
    return selected, dict(eligible=[len(v) for v in groups.values()], rejected=rejected,
                          passes_with_full_scissor=full, draws=draws, distinct_per_pass_sum=distinct,
                          discontinuities=gaps, sha256=benchmark.digest(path))


def pack(selected, axes):
    blob = bytearray(struct.pack('<III', 0x31504c43, len(selected), axes))
    for w, h, _, _, rects in selected:
        blob.extend(struct.pack('<III', w, h, len(rects)))
        for rect in rects:
            blob.extend(struct.pack('<4I', *rect))
    return blob


def checked(lines, selected, axes, android):
    rows = [list(map(int, line.split()[1:])) for line in lines if line.startswith('clips ')]
    if len(rows) != len(selected):
        raise ValueError("incomplete replay")
    for i, ((w, h, _, _, boxes), row) in enumerate(zip(selected, rows)):
        if (len(row) != 7 or row[:4] != [i, axes, len(boxes), w*h] or
                not 0 < row[6] <= (65*65 if axes == 2 else w*h)*((len(boxes)+31)//32) or
                (axes != 2 and row[6] != w*h*((len(boxes)+31)//32)) or
                row[4] < 0 or (row[5] <= 0 if android else row[5] != 0)):
            raise ValueError("invalid replay measurement")
    return rows


def experiment(args, run, drivers=()):
    rng = random.Random(args.seed)
    source, selected = [], []
    for path in args.recordings:
        batch, stats = choose(path, rng, args.sample)
        selected.extend(batch)
        source.append(stats)
    rng.shuffle(selected)
    result = dict(source=source, seed=args.seed, samples=[[*p[:-1], len(p[-1])] for p in selected],
                  hashes={p.name: benchmark.digest(p) for p in
                          [args.build/'compare', args.build/'clips.spv', *drivers]}, runs=[])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for src, dest in [('compare', 'compare'), ('clips.spv', 'tile.spv')]:
            (root/dest).symlink_to((args.build/src).resolve())
        inputs = [root/f'{arm}.bin' for arm in range(3)]
        for i, path in enumerate(inputs):
            path.write_bytes(pack(selected, i))
        for r in range(args.rounds):
            # Balance the two extremes and rotate the middle arm.
            order = [(0, 1, 2), (2, 1, 0), (1, 2, 0), (0, 2, 1), (2, 0, 1), (1, 0, 2)]
            for arm in order[r % len(order)]:
                lines, thermal = run(root, inputs[arm], 'clips')
                rows = checked(lines, selected, arm, bool(args.usb))
                driver = benchmark.driver_identity(lines, bool(args.turnip))
                if result.setdefault('driver', driver) != driver:
                    raise ValueError("driver changed during replay")
                result['runs'].append(dict(axes=arm, thermal=thermal, rows=rows,
                                           cells=sum(row[6] for row in rows),
                                           gpu_ms=sum(row[5] for row in rows)/1e6,
                                           plan_ms=sum(row[4] for row in rows)/1e6))
    result['median_gpu_ms'] = [median(r['gpu_ms'] for r in result['runs'] if r['axes'] == i)
                               for i in range(3)]
    result['verified_plane_pixels_per_arm_run'] = sum(
        w*h*((len(rects)+31)//32) for w, h, _, _, rects in selected)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('recordings', nargs='+', type=Path)
    parser.add_argument('--sample', type=int, default=4, help='passes per load action per file')
    parser.add_argument('--seed', type=int, default=345)
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--usb')
    parser.add_argument('--turnip', type=Path)
    args = parser.parse_args()
    if (not 1 <= args.sample*len(args.recordings) <= 64 or args.rounds < 2 or
            args.rounds % 2 or bool(args.turnip) != bool(args.usb)):
        parser.error('use 1..128 passes, even rounds and pair --usb with --turnip')
    if args.usb:
        drivers = [args.turnip/name for name in usb_replay.TURNIP_FILES]
        with usb_replay.target(args.usb, drivers) as run:
            result = experiment(args, run, drivers)
    else:
        result = experiment(args, benchmark.replay)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
