# SPDX-License-Identifier: GPL-3.0-or-later
"""Report observed Duo shader coordinates and their matching texture bindings."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
from pathlib import Path
import re

from duo_dependencies import DEP, SPAN


DRAW = re.compile(r' uvdraw=(\d+):(\d+):(\d+):(\d+)-(\d+):(\d+)-(\d+):(\d+)'
                  r'((?:,\d+\.\d+)*)(?= |$)')
SOURCE = re.compile(r' uvsource=(\d+):(\d+):(\d+):(\d+)(?= |$)')
DESCRIPTOR = re.compile(r' uvdesc=(\d+):(\d+):(\d+):(\d+):(\d+):(\d+):(\d+)(?= |$)')
TEXTURE = re.compile(r' uvtexture=(\d+):(\d+):(\d+):(\d+):(\d+)x(\d+)(?= |$)')
COORDINATES = re.compile(r' uv=(\d+):(\d+):(\d+):(\d+):(\d+):(\d+):(0x[0-9a-f]+)'
                         r':([^ :]+):([^ :]+):([^ :]+):([^ :]+)(?= |$)')
OPS = {87: 'SampleImplicitLod', 88: 'SampleExplicitLod', 95: 'ImageFetch'}
XR10 = re.compile(r'R\d+x\d+/0#\d+,RGB10A82PXR10,')


@dataclass(frozen=True)
class Draw:
    span: int
    ordinal: int
    hazard: int
    region: tuple[int, int, int, int]
    omitted: int
    bound: frozenset[int]


@dataclass(frozen=True)
class Sample:
    draw: Draw
    pipeline: int
    site: int
    operation: int
    operands: str
    coordinates: tuple[float, float, float, float]
    texture: tuple[int, int, int] | None
    plane: str | None
    xr10_source: bool


def read_row(line):
    """Reconcile records within one sampled command buffer."""
    if 'm2v-passes ' not in line:
        return {}, {}, []
    line = line.rstrip()
    draws = {}
    for span, ordinal, hazard, x0, x1, y0, y1, omitted, bindings in DRAW.findall(line):
        bound = frozenset(int(binding.split('.')[1]) for binding in bindings.split(',')[1:])
        region = tuple(map(int, (x0, x1, y0, y1)))
        draw = Draw(int(span), int(ordinal), int(hazard), region, int(omitted), bound)
        draws[draw.span, draw.ordinal] = draw
    if not draws:
        return draws, {}, []

    sources = {}
    spans, deps = SPAN.findall(line), DEP.findall(line)
    if ' truncated=false ' in line and len(spans) == len(deps):
        for span, ordinal, producer, hazard in (map(int, row) for row in SOURCE.findall(line)):
            draw = draws.get((span, ordinal))
            if (draw and producer < span < len(spans) and hazard in draw.bound
                    and int(deps[producer][0]) == hazard
                    and int(deps[span][0]) == draw.hazard
                    and XR10.match(spans[producer][0])):
                sources[span, ordinal] = hazard

    descriptors = {}
    for span, draw, site, descriptor_set, binding, first, last in (
            map(int, row) for row in DESCRIPTOR.findall(line)):
        if descriptor_set in (1, 2) and binding == 0 and 0 < first == last:
            descriptors[span, draw, site] = descriptor_set

    textures = {}
    for span, draw, site, hazard, width, height in (
            map(int, row) for row in TEXTURE.findall(line)):
        key = span, draw, site
        owner = draws.get((span, draw))
        if key in descriptors and owner and hazard in owner.bound and width and height:
            textures[key] = hazard, width, height

    samples = []
    for span, ordinal, hazard, pipeline, site, operation, operands, *bounds in (
            COORDINATES.findall(line)):
        key = int(span), int(ordinal)
        draw = draws.get(key)
        if draw is None or draw.hazard != int(hazard):
            continue
        try:
            coordinates = tuple(map(float, bounds))
        except ValueError:
            continue
        u0, u1, v0, v1 = coordinates
        if not (all(map(math.isfinite, coordinates)) and u0 <= u1 and v0 <= v1):
            continue
        site_key = (*key, int(site))
        texture = textures.get(site_key)
        plane = None
        if texture is not None:
            plane = 'alpha' if descriptors[site_key] == 2 else 'color'
        xr10_source = texture is not None and texture[0] == sources.get(key)
        samples.append(Sample(draw, int(pipeline), int(site), int(operation), operands,
                              coordinates, texture, plane, xr10_source))
    return draws, sources, samples


def summarize(path, limit=24):
    counts = Counter()
    draws_by_region = Counter()
    sites = defaultdict(list)
    with path.open(errors='replace') as log:
        for line in log:
            draws, sources, samples = read_row(line)
            counts['draws'] += len(draws)
            counts['omitted-sites'] += sum(draw.omitted for draw in draws.values())
            counts['xr10-candidate-draws'] += len(sources)
            for sample in samples:
                if sample.xr10_source:
                    kind = 'verified-xr10-source'
                elif sample.texture:
                    kind = 'bound-texture'
                else:
                    kind = 'unattributed'
                counts[kind] += 1
                extent = f'{sample.texture[1]}x{sample.texture[2]}' if sample.texture else '?'
                key = (kind, sample.plane or '?', sample.pipeline, sample.site,
                       sample.operation, sample.operands,
                       extent, sample.draw.ordinal)
                sites[key].append(sample)
            draws_by_region.update(draw.region for draw in draws.values())

    print(path, dict(counts))
    for region, count in draws_by_region.most_common(6):
        print(f'  output-scissor-box={region} draws={count}')
    ordered = sorted(sites.items(), key=lambda item: (item[0][0] != 'verified-xr10-source',
                                                     -len(item[1]), item[0]))
    for (kind, plane, pipeline, site, operation, operands, extent, draw), samples in ordered[:limit]:
        u0, u1, v0, v1 = zip(*(sample.coordinates for sample in samples))
        x0, x1, y0, y1 = zip(*(sample.draw.region for sample in samples))
        region = min(x0), max(x1), min(y0), max(y1)
        textures = {sample.texture[0] for sample in samples if sample.texture}
        print(f'  {kind} plane={plane} extent={extent} draw={draw} pipeline={pipeline} site={site} '
              f'{OPS.get(operation, operation)} operands={operands} samples={len(samples)} '
              f'U=[{min(u0):.7g},{max(u1):.7g}] V=[{min(v0):.7g},{max(v1):.7g}] '
              f'output-scissor-box={region} textures={len(textures)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', nargs='+', type=Path)
    parser.add_argument('--limit', type=int, default=24, help='maximum sample site rows per log')
    args = parser.parse_args()
    if args.limit < 0:
        parser.error('--limit must be nonnegative')
    for path in args.logs:
        summarize(path, args.limit)


if __name__ == '__main__':
    main()
