# SPDX-License-Identifier: GPL-3.0-or-later
"""Falsify same-coordinate reuse per draw, never authorize it from sampled extrema."""
from collections import Counter
import re

import duo_dependencies
import duo_uv


def split_points(line, canvas):
    """Look for XR10 splits caused by a single source-free producer.

    This is a diagnostic upper bound on a narrow reordering hypothesis.
    Texture bindings alone cannot exclude indirect resources, buffer writes,
    visibility queries, sampler aliases or barriers between these encoders.
    """
    if 'm2v-passes ' not in line or ' truncated=false ' not in line:
        return
    spans = duo_dependencies.SPAN.findall(line)
    deps = duo_dependencies.DEP.findall(line)
    if len(deps) != len(spans):
        return
    xr = 'R' + canvas + '/0#'
    for i in range(1, len(spans)-1):
        left, aux, right = spans[i-1:i+2]
        if not (left[0].startswith(xr) and ',RGB10A82PXR10,' in left[0]
                and right[0].startswith(xr) and ',RGB10A82PXR10,' in right[0]
                and ',Load+Store>' in right[0]):
            continue
        a, mid, b = deps[i-1:i+2]
        if any(s[1] != '0' or '/' in s[0].split('/', 1)[-1] for s in (left, aux, right)):
            continue
        if any(d[3] != '0' or int(d[1]) == 0 for d in (a, mid, b)):
            continue
        # Same target and attachment description before and after. Require
        # ordinary loads/stores and a fresh private scratch render in between.
        if (a[0] != b[0] or mid[0] == a[0] or
                left[0].rsplit(',', 1)[0] != right[0].rsplit(',', 1)[0]):
            continue
        if not (left[0].endswith((',Clear+Store>1+0', ',Load+Store>0+0'))
                and right[0].endswith('Load+Store>0+0')
                and re.fullmatch(r'R\d+x\d+/0#\d+,\w+,Private,Clear\+Store>1\+0', aux[0])):
            continue
        if mid[2:] != ('0', '0', ''):
            continue
        uses = duo_dependencies.USE.findall
        if any(t == mid[0] or k != 'r' for k, t, _ in uses(a[4])):
            continue
        later = uses(b[4])
        if any(k != 'r' for k, _, _ in later):
            continue
        reads = [int(n) for _, t, n in later if t == mid[0]]
        if len(reads) == 1 and 0 < reads[0] <= int(b[1]):
            yield aux[0].split('/')[0], reads[0]


def observe(lines, canvas):
    edges = Counter()
    splits = Counter()
    first_draws = 0
    counts = Counter()
    examples = {}
    for line in lines:
        if ' dep=' not in line:
            continue
        edges.update(kind for kind, _ in duo_dependencies.reloads(line, canvas))
        for shape, ordinal in split_points(line, canvas):
            splits[shape] += 1
            first_draws += ordinal == 1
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
        return dict(reload_edges=dict(edges), isolated_producer_shapes=dict(splits.most_common(8)),
                    isolated_producers=splits.total(), consumed_at_first_draw=first_draws,
                    sites=dict(counts), examples=examples)
