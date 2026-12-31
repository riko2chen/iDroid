#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read bounded CATASK1 and CATASK2 observations of the guest's Metal encoder."""
import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import struct

# Fixed-width integer payloads in reims_graphics_wire.h, including float
# and viewport fields transported as their bits. No guest address decoding.
HEADER = struct.Struct('<16Q4d')
SIZES = {4096: 1, 4097: 3, 4098: 3, 4099: 2, 4100: 6, 4101: 4,
         4102: 3, 4103: 5, 4104: 4, 4105: 5, 4106: 3, 4107: 6, 4108: 8, 4109: 6}
SIZES2 = {**SIZES, 4134: 2, 4135: 2}
DRAWS = range(4102, 4110)
PANELS = {(1688, 1902), (780, 1828)}


@dataclass(frozen=True)
class Pass:
    serial: int
    start: int
    cb: int
    target: int
    width: int
    height: int
    fmt: int
    samples: int
    load: int
    store: int
    flags: int
    level: int
    slice: int
    depth: int
    clear: tuple
    ops: tuple
    tid: int = 0
    auxiliary: tuple = ()


def parse(data):
    pos = 0
    seen = set()
    v2 = data.startswith(b'CATASK2')
    version = 0x324b5341544143 if v2 else 0x314b5341544143
    sizes = SIZES2 if v2 else SIZES
    if len(data) > (32 if v2 else 16)*1024*1024:
        raise ValueError('oversize task recording')
    while pos < len(data):
        if len(data) - pos < HEADER.size:
            raise ValueError('truncated task header')
        magic, size, *h = HEADER.unpack_from(data, pos)
        end = pos + 8 * size
        if (magic != version or not (31 if v2 else 22) <= size <= 8192 or end > len(data)
                or not h[0] or h[0] in seen or tuple(h[4:6]) not in PANELS):
            raise ValueError('invalid task header')
        seen.add(h[0])
        pos += HEADER.size
        tid, auxiliary = 0, ()
        if v2:
            tid, *aux = struct.unpack_from('<9Q', data, pos)
            pos += 72
            auxiliary = tuple(aux)
        last = h[1]
        ops = []
        while pos < end:
            if pos + 16 > end:
                raise ValueError('truncated event')
            code, stamp = struct.unpack_from('<2Q', data, pos)
            pos += 16
            tag, count = code & 65535, code >> 16
            if (count > 8 or count != sizes.get(tag, 0) or pos + count*8 > end or
                    stamp < last or (tag == 4 and pos != end)):
                raise ValueError(f'invalid event {tag}/{count}')
            words = struct.unpack_from(f'<{count}Q', data, pos)
            ops.append((tag, stamp, words))
            last = stamp
            pos += count*8
        if not ops or ops[-1][0] != 4:
            raise ValueError('missing encoder end')
        yield Pass(*h[:14], tuple(h[14:]), tuple(ops), tid, auxiliary)
    if not seen:
        raise ValueError('empty recording')


def summary(path):
    groups, tags, first, clears, counts = (Counter() for _ in range(5))
    for p in parse(path.read_bytes()):
        groups[p.width, p.height, p.fmt, p.samples, p.load, p.store, p.flags] += 1
        tags.update(a for a, _, _ in p.ops)
        draws = [a for a, _, _ in p.ops if a in DRAWS]
        counts[len(draws)] += 1
        if draws:
            first[draws[0]] += 1
        if p.load == 2:
            clears[p.clear] += 1
    return dict(passes=groups.total(), targets=groups.most_common(20),
                commands=tags.most_common(), first=first.most_common(),
                draws=counts.most_common(16), clears=clears.most_common(8))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('recordings', type=Path, nargs='+')
    for path in parser.parse_args().recordings:
        print(json.dumps(summary(path)))
