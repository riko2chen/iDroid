# SPDX-License-Identifier: GPL-3.0-or-later
"""Find bound-texture edges between XR10 passes in sampled command buffers."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import statistics

SPAN = re.compile(r' (\S+?)@(\d+)=(\d+|\?)(?= |$)')
DEP = re.compile(r' dep=(\d+):(\d+):(\d+):([01])((?:,[rbwds]\d+\.\d+)*)(?= |$)')
USE = re.compile(r',([rbwds])(\d+)\.(\d+)')


def classify(line, canvas):
    if 'm2v-passes ' not in line or ' truncated=false ' not in line:
        return
    spans = SPAN.findall(line)
    keys = [i for i, (label, _, _) in enumerate(spans)
            if label.startswith('R' + canvas + '/0#') and ',RGB10A82PXR10,' in label.split('/')[1]]
    if len(keys) != 2:
        return
    a, b = keys
    if ',Clear+Store>' not in spans[a][0] or ',Load+Store>' not in spans[b][0]:
        return
    return _edge(spans, DEP.findall(line), a, b)


def reloads(line, canvas):
    """Every consecutive XR10 producer/reload pair, even in 4+ stage frames.

    Pairs can overlap at a reload. Their durations must never be added.
    Unknown attachments, missing dependencies and truncation are not proof of independence.
    """
    for kind, row, _ in _reloads(line, canvas, False):
        yield kind, row


def reload_costs(line, canvas):
    """Charge each reload once. A prefix has no known XR10 producer.

    Earlier passes in this buffer can bind the eventual reload target and
    feed a texture back to it. This is useful even if the prior writer was
    in another buffer. Never join resource IDs across buffers or infer a
    shader read, a copy cost or a legal reordering from a binding.
    """
    for kind, _, ns in reload_samples(line, canvas):
        yield kind, ns


def reload_samples(line, canvas):
    """Keep the ordered intervening canvas sizes when both endpoints are known."""
    for kind, row, ns in _reloads(line, canvas, True):
        yield kind, row[0] if row else None, None if ns == '?' else int(ns)


def _reloads(line, canvas, inspect_prefix):
    if 'm2v-passes ' not in line or ' truncated=false ' not in line:
        return
    spans = SPAN.findall(line)
    deps = DEP.findall(line)
    last = None
    for i, (label, _, ns) in enumerate(spans):
        if not label.startswith('R' + canvas + '/0#') or ',RGB10A82PXR10,' not in label.split('/')[1]:
            continue
        attachment = label.split('/')[1]
        if ',Load+Store>' in attachment:
            if last is not None:
                kind, row = _edge(spans, deps, last, i)
            elif inspect_prefix and i:
                kind, row = _edge(spans, deps, None, i)
                kind = 'prefix ' + kind
            else:
                kind, row = 'unknown producer', None
            yield kind, row, ns
        last = i if ',Load+Store>' in attachment or ',Clear+Store>' in attachment else None


def _edge(spans, deps, a, b):
    if len(deps) != len(spans):
        return 'incomplete', None
    root = int(deps[b][0])
    if a is not None and (root != int(deps[a][0]) or
                          spans[a][0].split(',')[0] != spans[b][0].split(',')[0]):
        return 'different or unknown target', None
    # Zero is a valid hazard ID. The label establishes attachment presence.
    if any(deps[i][3] == '1' or not re.match(r'R\d+x\d+/0#', spans[i][0])
           for i in range(0 if a is None else a, b + 1)):
        return 'incomplete', None
    # Only follow bound reads of a previous slot-zero attachment. A declared
    # resource is not evidence of a shader read. Never follow the final load
    # directly back to the initial attachment.
    paths = {root}
    reused = False
    middle = set()
    reads_root = False
    for i in range(0 if a is None else a + 1, b + 1):
        dest, draws, fetches, _, uses = deps[i]
        dest = int(dest)
        reads = [(int(t), int(n)) for kind, t, n in USE.findall(uses) if kind in 'rb']
        if i == b:
            hits = [n for t, n in reads if t in middle]
            chain = [n for t, n in reads if t in paths and t != root]
            kind = ('chain' if chain else 'both edges' if hits and reads_root else
                    'reads first' if reads_root else 'feeds second' if hits else 'unresolved')
            if reused and chain:
                kind = 'chain-shared-id'
            if a is None:
                return kind, None
            ns = [n for _, _, n in spans[a:b + 1]]
            ms = None if '?' in ns else sum(map(int, ns)) / 1e6
            return kind, (tuple(s.split('/')[0] for s, _, _ in spans[a+1:b]),
                          min(chain or hits, default=None), int(draws), int(fetches), ms)
        if dest in middle and any(t == dest for t, _ in reads):
            reused = True
        elif dest == root or dest in middle:
            return 'reused target', None
        middle.add(dest)
        reads_root |= any(t == root for t, _ in reads)
        if any(t in paths for t, _ in reads):
            paths.add(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all-reloads', action='store_true')
    parser.add_argument('canvas')
    parser.add_argument('logs', nargs='+', type=Path)
    args = parser.parse_args()
    counts = Counter()
    groups = defaultdict(list)
    for path in args.logs:
        with path.open(errors='replace') as f:
            for line in f:
                results = reloads(line, args.canvas) if args.all_reloads else [classify(line, args.canvas)]
                for result in results:
                    if result is None:
                        continue
                    kind, row = result
                    counts[kind] += 1
                    if row:
                        groups[kind, row[0]].append(row)
    print(dict(counts))
    for (kind, shape), rows in sorted(groups.items(), key=lambda item: -len(item[1])):
        print(kind, shape, len(rows), end='')
        for i, name in enumerate(['first-use', 'draws', 'fetches', 'window-ms'], 1):
            vals = [r[i] for r in rows if r[i] is not None]
            if vals:
                print(f' {name}={statistics.median(vals):.2f}', end='')
        print()


if __name__ == '__main__':
    main()
