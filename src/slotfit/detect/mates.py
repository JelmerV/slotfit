"""Mates (SPEC §5.7): links between features of one group on different parts, recorded only when unambiguous."""

from __future__ import annotations

import bisect
import itertools
from collections import defaultdict
from collections.abc import Callable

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


def _pattern_class(pattern: list[bool]) -> tuple[bool, ...]:
    """A finger pattern up to reading direction."""
    return min(tuple(pattern), tuple(reversed(pattern)))


class _Cands:
    """Candidate partners per feature. Only whether a feature has exactly one candidate matters, so a pair of
    features that both already have two is never tested again (it cannot change any link): identical copies of a part
    stay linear in their number instead of quadratic."""

    def __init__(self) -> None:
        self.of: dict[int, set[int]] = defaultdict(set)

    def full(self, i: int) -> bool:
        return len(self.of.get(i, ())) >= 2

    def add(self, i: int, j: int) -> None:
        self.of[i].add(j)
        self.of[j].add(i)

    def unique_pairs(self) -> list[tuple[int, int]]:
        out = []
        for i, js in self.of.items():
            if len(js) == 1:
                (j,) = js
                if self.of.get(j) == {i} and i < j:
                    out.append((i, j))
        return out


def _match_pairs(
    items: list[tuple[float, int, int]], tol: float, cands: _Cands, test: Callable[[int, int], bool], bipartite: bool
) -> None:
    """Record every candidate pair (a, b) whose sort values differ by at most tol and that passes ``test``.

    Items are (value, side, id); with ``bipartite`` only items of different sides pair. A pair whose two features
    already have two candidates each is not tested; once an item is settled, only unsettled partners in its window are
    visited, so n identical copies cost O(n), not O(n²).
    """
    items = sorted(items)
    unsettled: list[int] = []  # positions of items with fewer than two candidates, ascending
    lo = 0
    for k, (value, side, b) in enumerate(items):
        while value - items[lo][0] > tol:
            lo += 1
        m = k - 1
        while m >= lo and not cands.full(b):
            _, side_a, a = items[m]
            if (not bipartite or side_a != side) and test(a, b):
                cands.add(a, b)
            m -= 1
        if m >= lo:
            first = bisect.bisect_left(unsettled, lo)
            last = bisect.bisect_right(unsettled, m)
            keep = []
            for pos in unsettled[first:last]:
                _, side_a, a = items[pos]
                if not cands.full(a) and (not bipartite or side_a != side) and test(a, b):
                    cands.add(a, b)
                if not cands.full(a):
                    keep.append(pos)
            unsettled[first:last] = keep
        if not cands.full(b):
            unsettled.append(k)


def find_mates(drawing: Drawing, features: list[Feature]) -> None:
    parts = {p.label: p for p in drawing.parts}
    links: dict[int, set[int]] = defaultdict(set)
    # cross-laps: equal widths, depths adding up to the other part's height along the slot axis
    slot_ids = [i for i, f in enumerate(features) if f.kind == "slot"]
    extent = {i: _extent_along(parts[features[i].part], features[i].axis.direction) for i in slot_ids}
    sc = _Cands()
    by_group: dict[str, list[tuple[float, int, int]]] = defaultdict(list)
    for i in slot_ids:
        by_group[features[i].group].append((features[i].measured.value, 0, i))

    def cross_lap(i: int, j: int) -> bool:
        a, b = features[i], features[j]
        total = a.measured.length + b.measured.length
        return a.part != b.part and abs(total - extent[j]) <= SLOT_DEPTH_TOL and abs(total - extent[i]) <= SLOT_DEPTH_TOL

    for items in by_group.values():
        _match_pairs(items, SLOT_WIDTH_TOL, sc, cross_lap, bipartite=False)
    for i, j in sc.unique_pairs():
        links[i].add(j)
        links[j].add(i)
    # tabs and rows of mortises or housings: row r is item id len(features) + r
    rows: dict[tuple[str, str], list[Feature]] = defaultdict(list)
    for f in features:
        if f.kind in ("mortise", "housing"):
            rows[(f.part, f.group)].append(f)
    row_keys = sorted(rows)
    row_sig = [_row(parts, rows[key]) for key in row_keys]
    tab_sig: dict[int, tuple[list[float], list[float]]] = {}
    tc = _Cands()
    buckets_t: dict[tuple[str, int], list[tuple[float, int, int]]] = defaultdict(list)
    for ti, f in enumerate(features):
        if f.kind == "tab" and f.roles.outer:
            tab_sig[ti] = _tab_pattern(parts[f.part], f)
            centres, widths = tab_sig[ti]
            buckets_t[(f.group, len(centres))].append((sum(widths), 0, ti))
    base = len(features)
    for r, key in enumerate(row_keys):
        rc, rl = row_sig[r]
        buckets_t[(key[1], len(rc))].append((sum(rl), 1, base + r))

    def tab_row(i: int, j: int) -> bool:
        ti, r = (i, j - base) if i < base else (j, i - base)
        if features[ti].part == row_keys[r][0]:
            return False
        centres, widths = tab_sig[ti]
        rc, rl = row_sig[r]
        if any(abs(w - length) > TAB_TOL for w, length in zip(widths, rl, strict=True)):
            return False
        return all(abs(x - y) <= TAB_TOL for x, y in zip(_spacing(centres), _spacing(rc), strict=True))

    for (_, count), items in buckets_t.items():
        _match_pairs(items, TAB_TOL * count, tc, tab_row, bipartite=True)
    index = {id(f): i for i, f in enumerate(features)}
    for i, j in tc.unique_pairs():
        ti, r = (i, j - base) if i < base else (j, i - base)
        for m in rows[row_keys[r]]:
            mi = index[id(m)]
            links[ti].add(mi)
            links[mi].add(ti)
    # finger edges with equal length, coinciding boundaries and inverse patterns
    finger_ids = [i for i, f in enumerate(features) if f.kind == "finger_edge"]
    sigs = {i: _finger_signature(parts[features[i].part], features[i]) for i in finger_ids}
    fc = _Cands()
    # a partner's pattern is the inverse (or the reversed inverse): bucket by the unordered pair of pattern classes,
    # one side per class, so copies of one edge are never compared with each other
    buckets: dict[tuple[str, int, tuple[bool, ...], tuple[bool, ...]], list[tuple[float, int, int]]] = defaultdict(list)
    self_inverse: set[tuple[str, int, tuple[bool, ...], tuple[bool, ...]]] = set()
    for i in finger_ids:
        sig = sigs[i]
        own = _pattern_class(sig[2])
        other = _pattern_class([not x for x in sig[2]])
        fkey = (features[i].group, len(sig[1]), min(own, other), max(own, other))
        if own == other:
            self_inverse.add(fkey)
        buckets[fkey].append((sig[0], 0 if own <= other else 1, i))

    def finger_pair(i: int, j: int) -> bool:
        if features[i].part == features[j].part:
            return False
        sa, sb = sigs[i], sigs[j]
        same = all(abs(x - y) <= FINGER_TOL for x, y in zip(sa[1], sb[1], strict=True))
        rev = all(abs(x - (sb[1][-1] - y)) <= FINGER_TOL for x, y in zip(sa[1], reversed(sb[1]), strict=True))
        inverse = all(x != y for x, y in zip(sa[2], sb[2], strict=True))
        inverse_rev = all(x != y for x, y in zip(sa[2], reversed(sb[2]), strict=True))
        return (same and inverse) or (rev and inverse_rev)

    for fkey, items in buckets.items():
        _match_pairs(items, FINGER_TOL, fc, finger_pair, bipartite=fkey not in self_inverse)
    for i, j in fc.unique_pairs():
        links[i].add(j)
        links[j].add(i)
    for i, js in links.items():
        features[i].mates = sorted({features[j].id for j in js} | set(features[i].mates))
