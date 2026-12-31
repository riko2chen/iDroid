# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect XR10 timing markers. Tile-local timestamps are not whole-draw costs."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
from statistics import median

from duo_dependencies import DEP, SPAN

MARK = re.compile(r' batch=(\d+):(\d+):(\d+):(\d+)(?= |$)')


def samples(line, canvas):
    if 'm2v-passes ' not in line or ' truncated=false ' not in line:
        return
    spans, deps = SPAN.findall(line), DEP.findall(line)
    if len(spans) != len(deps):
        return
    marks = defaultdict(list)
    for i, draw, elapsed, total in MARK.findall(line):
        marks[int(i)].append((int(draw), int(elapsed), int(total)))
    for i, (label, interrupts, duration) in enumerate(spans):
        if not label.startswith('R' + canvas + '/0#') or ',RGB10A82PXR10,' not in label:
            continue
        if interrupts != '0' or duration in ('?', '0') or i not in marks:
            continue
        count = int(deps[i][1])
        rows = marks[i]
        if [n for n, _, _ in rows] != list(range(8, count + 1, 8)):
            continue
        if any(end != int(duration) for _, _, end in rows):
            continue
        edges = [0] + [elapsed for _, elapsed, _ in rows] + [int(duration)]
        if edges != sorted(edges):
            continue
        yield (label.split(',')[3].split('>')[0], count), [
            b - a for a, b in zip(edges, edges[1:])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('canvas')
    parser.add_argument('logs', type=Path, nargs='+')
    args = parser.parse_args()
    groups = defaultdict(list)
    for path in args.logs:
        with path.open(errors='replace') as lines:
            for line in lines:
                for key, intervals in samples(line, args.canvas):
                    groups[key].append(intervals)
    for (mode, count), rows in sorted(groups.items(), key=lambda item: -len(item[1])):
        share = median(row[0] / sum(row) for row in rows)
        print(f'{mode} draws={count} n={len(rows)} first8={share:.1%} '
              f'total={median(map(sum, rows))/1e6:.3f}ms')
        print('  median us by marker (may be tile-local)',
              *(f"{8*i if i < len(rows[0]) else 'end'}={median(values)/1000:.2f}"
                for i, values in enumerate(zip(*rows), 1)))


if __name__ == '__main__':
    main()
