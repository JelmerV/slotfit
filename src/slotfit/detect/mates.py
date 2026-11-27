"""Mates (SPEC §5.7): links between features of one group on different parts, recorded only when unambiguous."""

from __future__ import annotations

import itertools
from collections import defaultdict

from slotfit.detect.shape import Ring
from slotfit.geom import dot, sub
from slotfit.model import Drawing, Feature, Part

SLOT_WIDTH_TOL = 0.05  # [mm]
SLOT_DEPTH_TOL = 0.5  # [mm]
TAB_TOL = 0.2  # [mm]
FINGER_TOL = 0.2  # [mm]


def _extent_along(part: Part, d: tuple[float, float]) -> float:
    pts = [p for s in part.outer.segs for p in s.points(0.05)]
    vals = [dot(p, d) for p in pts]
    return max(vals) - min(vals)


def _tab_pattern(part: Part, f: Feature) -> tuple[list[float], list[float]]:
    ring = Ring(part.contours[f.contour])
    d = ring.d(f.roles.outer[0])
    centres = sorted(dot(ring.seg(k).midpoint(), d) for k in f.roles.outer)
    widths = sorted(ring.seg(k).length for k in f.roles.outer)
    return centres, widths


def _row(parts: dict[str, Part], ms: list[Feature]) -> tuple[list[float], list[float]]:
    p = parts[ms[0].part]
    c0 = p.contours[ms[0].contour]
    w = c0.segs[ms[0].roles.walls[0]]
    d = sub(w.b, w.a)
    n = (d[0] ** 2 + d[1] ** 2) ** 0.5
    d = (d[0] / n, d[1] / n)
    if d[0] < -1e-9 or (abs(d[0]) <= 1e-9 and d[1] < 0):
        d = (-d[0], -d[1])
    centres = []
    for m in ms:
        x0, y0, x1, y1 = parts[m.part].contours[m.contour].bbox()
        centres.append(dot(((x0 + x1) / 2, (y0 + y1) / 2), d))
    return sorted(centres), sorted(m.measured.length for m in ms)


def _spacing(xs: list[float]) -> list[float]:
    return [b - a for a, b in itertools.pairwise(xs)]


def _finger_signature(part: Part, f: Feature) -> tuple[float, list[float], list[bool]]:
    """(edge length, piece boundaries from one end, which pieces are fingers) of a finger edge."""
    ring = Ring(part.contours[f.contour])
    pieces = sorted(f.roles.outer + f.roles.inner, key=lambda k: dot(ring.seg(k).midpoint(), ring.d(f.roles.outer[0])))
    d = ring.d(f.roles.outer[0])
    ts = [dot(ring.seg(k).a, d) for k in pieces] + [dot(ring.seg(k).b, d) for k in pieces]
    t0 = min(ts)
    bounds = sorted(
        {round(dot(ring.seg(k).b, d) - t0, 3) for k in pieces} | {round(dot(ring.seg(k).a, d) - t0, 3) for k in pieces}
    )
    fingers = [k in f.roles.outer for k in pieces]
    return f.measured.length, bounds, fingers


def find_mates(drawing: Drawing, features: list[Feature]) -> None:
    parts = {p.label: p for p in drawing.parts}
    cands: dict[int, set[int]] = defaultdict(set)
    idx = {id(f): i for i, f in enumerate(features)}
    slots = [f for f in features if f.kind == "slot"]
    for i, a in enumerate(slots):
        for b in slots[i + 1 :]:
            if a.part == b.part or a.group != b.group or abs(a.measured.value - b.measured.value) > SLOT_WIDTH_TOL:
                continue
            total = a.measured.length + b.measured.length
            ha = _extent_along(parts[a.part], a.axis.direction)
            hb = _extent_along(parts[b.part], b.axis.direction)
            if abs(total - hb) <= SLOT_DEPTH_TOL and abs(total - ha) <= SLOT_DEPTH_TOL:
                cands[idx[id(a)]].add(idx[id(b)])
                cands[idx[id(b)]].add(idx[id(a)])
    links: dict[int, set[int]] = defaultdict(set)
    for i, js in cands.items():
        if len(js) == 1:
            (j,) = js
            if cands.get(j) == {i}:
                links[i].add(j)
    # tabs and rows of mortises or housings
    rows: dict[tuple[str, str], list[Feature]] = defaultdict(list)
    for f in features:
        if f.kind in ("mortise", "housing"):
            rows[(f.part, f.group)].append(f)
    tab_rows: dict[int, list[tuple[str, str]]] = defaultdict(list)
    row_tabs: dict[tuple[str, str], list[int]] = defaultdict(list)
    for f in features:
        if f.kind != "tab" or not f.roles.outer:
            continue
        centres, widths = _tab_pattern(parts[f.part], f)
        for key, ms in rows.items():
            if key[0] == f.part or key[1] != f.group or len(ms) != len(centres):
                continue
            rc, rl = _row(parts, ms)
            if any(abs(w - length) > TAB_TOL for w, length in zip(widths, rl, strict=True)):
                continue
            if any(abs(x - y) > TAB_TOL for x, y in zip(_spacing(centres), _spacing(rc), strict=True)):
                continue
            tab_rows[idx[id(f)]].append(key)
            row_tabs[key].append(idx[id(f)])
    for ti, keys in tab_rows.items():
        if len(keys) == 1 and row_tabs[keys[0]] == [ti]:
            for m in rows[keys[0]]:
                links[ti].add(idx[id(m)])
                links[idx[id(m)]].add(ti)
    # finger edges with equal length, coinciding boundaries and inverse patterns
    fingers = [f for f in features if f.kind == "finger_edge"]
    sigs = {idx[id(f)]: _finger_signature(parts[f.part], f) for f in fingers}
    fc: dict[int, set[int]] = defaultdict(set)
    for i, a in enumerate(fingers):
        sa = sigs[idx[id(a)]]
        for b in fingers[i + 1 :]:
            if a.part == b.part or a.group != b.group:
                continue
            sb = sigs[idx[id(b)]]
            if abs(sa[0] - sb[0]) > FINGER_TOL or len(sa[1]) != len(sb[1]) or len(sa[2]) != len(sb[2]):
                continue
            same = all(abs(x - y) <= FINGER_TOL for x, y in zip(sa[1], sb[1], strict=True))
            rev = all(abs(x - (sb[1][-1] - y)) <= FINGER_TOL for x, y in zip(sa[1], reversed(sb[1]), strict=True))
            inverse = all(x != y for x, y in zip(sa[2], sb[2], strict=True))
            inverse_rev = all(x != y for x, y in zip(sa[2], reversed(sb[2]), strict=True))
            if (same and inverse) or (rev and inverse_rev):
                fc[idx[id(a)]].add(idx[id(b)])
                fc[idx[id(b)]].add(idx[id(a)])
    for i, js in fc.items():
        if len(js) == 1:
            (j,) = js
            if fc.get(j) == {i}:
                links[i].add(j)
    for i, js in links.items():
        features[i].mates = sorted({features[j].id for j in js} | set(features[i].mates))
