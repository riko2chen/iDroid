# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsify same-coordinate reuse per draw, never authorize it from sampled extrema."""
from collections import Counter

import duo_dependencies
import duo_uv


def observe(lines, canvas):
    edges = Counter()
    counts = Counter()
    examples = {}
    for line in lines:
        if ' dep=' not in line:
            continue
        edges.update(kind for kind, _ in duo_dependencies.reloads(line, canvas))
        draws, sources, samples = duo_uv.read_row(line)
        counts['omitted_sites'] += sum(draw.omitted for draw in draws.values())
        counts['bound_source_draws'] += len(sources)
        for site in samples:
            if not site.xr10_source:
                continue
            counts[site.plane] += 1
            x0, x1, y0, y1 = site.draw.region
            u0, u1, v0, v1 = site.coordinates
            # Integer texel reads can falsify identity without guessing a sampler's
            # addressing mode. Normalized samples outside [0,1] require the mode.
            if site.operation == 95:
                if x0 <= u0 <= u1 < x1 and y0 <= v0 <= v1 < y1:
                    continue
                reason = 'fetch_outside_output_box'
            elif site.operation in (87, 88) and (min(u0, v0) < 0 or max(u1, v1) > 1):
                reason = 'addressing_required'
            else:
                continue
            counts[reason] += 1
            examples.setdefault(reason, dict(box=site.draw.region, source=site.texture[1:],
                                             coordinates=site.coordinates, plane=site.plane,
                                             pipeline=site.pipeline, site=site.site))
    if edges or counts:
        return dict(reload_edges=dict(edges), sites=dict(counts), examples=examples)
