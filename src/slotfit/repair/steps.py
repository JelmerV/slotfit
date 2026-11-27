"""The repair steps of SPEC §4.2, in their fixed order."""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Protocol

from slotfit.geom import (
    Arc,
    Line,
    Pt,
    Segment,
    angle_of,
    closest_point,
    dist,
    dot,
    lerp,
    line_intersection,
    point_line_distance,
    rotate,
    same_point,
    sub,
    unit,
)
from slotfit.model import Offer, RepairRecord
from slotfit.repair.fit import fit_circle, fit_line, project, turning
from slotfit.repair.graph import BoxGrid, PointGrid, build_graph, open_chains
from slotfit.settings import RepairSettings, ResolvedTolerances

LOCATIONS_KEPT = 50  # locations kept per repair record
ARC_MIN_SEGMENTS = 6  # runs of at least this many segments may become an arc
SHORT_RUN_FACTOR = 3.0  # a run shorter than 3 × straighten_tolerance is not split further
HARD_CORNER_FACTOR = 4.0  # a point this far (× tolerance) from its neighbours' chord always ends a straightened run
JUNCTION_FACTOR = 10.0  # two straightened lines meet at their intersection when it is this close (× tolerance)
PARALLEL_SIN = 1e-3  # lines whose directions differ less than this (sine) are treated as parallel when joining
EXACT_ANGLE = 1e-12  # [rad] a line this close to its target direction is left untouched
DEDUPE_CELL = 5.0  # [mm] grid cell of the dedupe index
MAX_ARC_SWEEP = math.pi + 1e-9  # arcs are merged only up to a half circle


@dataclass
class Item:
    seg: Segment
    layer: str = ""
    curve: bool = False
    made: bool = False  # a line made by straightening several segments


@dataclass
class Context:
    tol: ResolvedTolerances
    settings: RepairSettings
    records: dict[str, RepairRecord] = field(default_factory=dict)
    offers: list[Offer] = field(default_factory=list)
    offered_gaps: list[tuple[float, Pt]] = field(default_factory=list)

    def record(self, kind: str, count: int, distance: float = 0.0, locations: list[Pt] | None = None) -> None:
        if count <= 0:
            return
        r = self.records.get(kind)
        if r is None:
            r = RepairRecord(kind=kind)
            self.records[kind] = r
        r.count += count
        r.max_distance = max(r.max_distance, distance)
        for p in locations or []:
            if len(r.locations) < LOCATIONS_KEPT:
                r.locations.append((round(p[0], 4), round(p[1], 4)))


class RepairStep(Protocol):
    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...

    def run(self, items: list[Item], ctx: Context) -> list[Item]: ...


# --------------------------------------------------------------------------------------------------------------------


class DropDegenerate:
    key = "drop_degenerate"
    label = "Drop degenerate segments"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        m = ctx.tol.min_segment
        keep = [it for it in items if it.seg.length >= m and not (isinstance(it.seg, Arc) and it.seg.radius < m)]
        dropped = [it for it in items if it not in keep] if len(keep) != len(items) else []
        ctx.record(self.key, len(items) - len(keep), 0.0, [it.seg.a for it in dropped])
        return keep


class Dedupe:
    key = "dedupe"
    label = "Remove double lines"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        dd = ctx.tol.dedupe_distance
        lines = [it for it in items if isinstance(it.seg, Line)]
        arcs = [it for it in items if isinstance(it.seg, Arc)]
        lines.sort(key=lambda it: (-it.seg.length, _seg_sort_key(it.seg)))
        index = BoxGrid(DEDUPE_CELL)
        accepted: list[Item] = []
        out: list[Item] = []
        removed = 0
        where: list[Pt] = []
        for it in lines:
            s = it.seg
            assert isinstance(s, Line)
            pieces = [(0.0, s.length)]
            d = s.direction
            x0, y0, x1, y1 = s.bbox()
            for j in sorted(index.query((x0 - dd, y0 - dd, x1 + dd, y1 + dd))):
                other = accepted[j].seg
                assert isinstance(other, Line)
                if point_line_distance(s.a, other.a, other.b) > dd or point_line_distance(s.b, other.a, other.b) > dd:
                    continue
                ta = dot(sub(other.a, s.a), d)
                tb = dot(sub(other.b, s.a), d)
                lo, hi = min(ta, tb), max(ta, tb)
                if min(hi, s.length) - max(lo, 0.0) <= dd:
                    continue
                pieces = _subtract(pieces, lo, hi)
            if pieces == [(0.0, s.length)]:
                index.add(len(accepted), s.bbox())
                accepted.append(it)
                out.append(it)
                continue
            removed += 1
            where.append(s.midpoint())
            for lo, hi in pieces:
                if hi - lo <= dd:
                    continue
                piece = Line(_at(s, lo), _at(s, hi))
                new = replace(it, seg=piece)
                index.add(len(accepted), piece.bbox())
                accepted.append(new)
                out.append(new)
        kept_arcs: list[Item] = []
        for it in sorted(arcs, key=lambda it: (-it.seg.length, _seg_sort_key(it.seg))):
            if any(_arc_covers(k.seg, it.seg, dd) for k in kept_arcs):  # type: ignore[arg-type]
                removed += 1
                where.append(it.seg.midpoint())
                continue
            kept_arcs.append(it)
        ctx.record(self.key, removed, 0.0, where)
        order = {id(it): i for i, it in enumerate(items)}
        result = out + kept_arcs
        result.sort(key=lambda it: order.get(id(it), len(items)))
        return result


def _at(s: Line, t: float) -> Pt:
    if t <= 0:
        return s.a
    if t >= s.length:
        return s.b
    return lerp(s.a, s.b, t / s.length)


def _subtract(pieces: list[tuple[float, float]], lo: float, hi: float) -> list[tuple[float, float]]:
    out = []
    for a, b in pieces:
        if hi <= a or lo >= b:
            out.append((a, b))
            continue
        if lo > a:
            out.append((a, lo))
        if hi < b:
            out.append((hi, b))
    return out


def _arc_covers(big: Arc, small: Arc, tol: float) -> bool:
    if dist(big.c, small.c) > tol or abs(big.radius - small.radius) > tol:
        return False
    for p in (small.a, small.b, small.midpoint()):
        if not big.contains_angle(angle_of(sub(p, big.c))) and not (same_point(p, big.a, tol) or same_point(p, big.b, tol)):
            return False
    return True


def _seg_sort_key(s: Segment) -> tuple[float, ...]:
    return (round(s.a[0], 9), round(s.a[1], 9), round(s.b[0], 9), round(s.b[1], 9))


# --------------------------------------------------------------------------------------------------------------------


def _line_chains(items: list[Item], lines_only: bool = True) -> tuple[list[list[int]], list[bool]]:
    """Chains of item indices through nodes where exactly two (line) items meet, oriented end to end."""
    chosen = [i for i, it in enumerate(items) if isinstance(it.seg, Line) or not lines_only]
    segs = [items[i].seg for i in chosen]
    g = build_graph(segs)
    chains = open_chains(g, set(range(len(segs))))
    # map chain segments back to item indices, keeping orientation
    by_key: dict[tuple[float, float, float, float], list[int]] = defaultdict(list)
    for k, i in enumerate(chosen):
        s = segs[k]
        by_key[(s.a[0], s.a[1], s.b[0], s.b[1])].append(i)
        by_key[(s.b[0], s.b[1], s.a[0], s.a[1])].append(i)
    out: list[list[int]] = []
    closed: list[bool] = []
    used: set[int] = set()
    for chain in chains:
        ids = []
        for s in chain:
            cands = [i for i in by_key[(s.a[0], s.a[1], s.b[0], s.b[1])] if i not in used]
            i = cands[0]
            used.add(i)
            if items[i].seg.a != s.a:
                items[i] = replace(items[i], seg=items[i].seg.reversed())
            ids.append(i)
        out.append(ids)
        closed.append(len(chain) > 1 and same_point(chain[0].a, chain[-1].b, 1e-6))
    return out, closed


def _rotate_closed(points: list[Pt], ids: list[int]) -> tuple[list[Pt], list[int]]:
    """Start a closed chain at its sharpest corner."""
    n = len(ids)
    best, best_turn = 0, -1.0
    for k in range(n):
        a, b, c = points[k - 1], points[k], points[k + 1]
        u, v = unit(sub(b, a)), unit(sub(c, b))
        turn = abs(math.atan2(u[0] * v[1] - u[1] * v[0], dot(u, v)))
        if turn > best_turn + 1e-12:
            best, best_turn = k, turn
    ids = ids[best:] + ids[:best]
    pts = points[best:-1] + points[:best] + [points[best]]
    return pts, ids


class Straighten:
    key = "straighten"
    label = "Straighten wobbly lines"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        tol = ctx.tol.straighten_tolerance
        items = list(items)
        chains, closed = _line_chains(items)
        replaced: dict[int, list[Item]] = {}
        count = 0
        moved = 0.0
        where: list[Pt] = []
        for ids, is_closed in zip(chains, closed, strict=True):
            if len(ids) < 2:
                continue
            pts = [items[i].seg.a for i in ids] + [items[ids[-1]].seg.b]
            if is_closed:
                pts, ids = _rotate_closed(pts, ids)
            pieces: list[tuple[int, int, Pt, Pt, float] | tuple[int, int]] = []
            cuts = _hard_corners(pts, is_closed, tol)
            for lo, hi in itertools.pairwise(cuts):
                self._split(pts, lo, hi, tol, pieces)
            if all(len(p) == 2 or p[1] - p[0] == 1 for p in pieces):
                continue
            new_segs = self._assemble(pts, pieces, is_closed, tol)
            first = ids[0]
            for p in pieces:
                if len(p) == 5 and p[1] - p[0] > 1:
                    count += 1
                    moved = max(moved, p[4])
                    where.append(pts[(p[0] + p[1]) // 2])
            replaced[first] = [replace(items[first], seg=s, made=made) for s, made in new_segs]
            for i in ids[1:]:
                replaced[i] = []
        out: list[Item] = []
        for i, it in enumerate(items):
            if i in replaced:
                out.extend(replaced[i])
            else:
                out.append(it)
        ctx.record(self.key, count, moved, where)
        return out

    def _split(
        self, pts: list[Pt], lo: int, hi: int, tol: float, out: list[tuple[int, int, Pt, Pt, float] | tuple[int, int]]
    ) -> None:
        if hi - lo == 1:
            out.append((lo, hi))
            return
        origin, d, dev = fit_line(pts[lo : hi + 1])
        if dev <= tol:
            out.append((lo, hi, origin, d, dev))
            return
        if dist(pts[lo], pts[hi]) < SHORT_RUN_FACTOR * tol and _path_length(pts, lo, hi) < SHORT_RUN_FACTOR * tol:
            out.extend((k, k + 1) for k in range(lo, hi))
            return
        k = max(range(lo + 1, hi), key=lambda m: abs((pts[m][0] - origin[0]) * d[1] - (pts[m][1] - origin[1]) * d[0]))
        self._split(pts, lo, k, tol, out)
        self._split(pts, k, hi, tol, out)

    @staticmethod
    def _assemble(
        pts: list[Pt], pieces: list[tuple[int, int, Pt, Pt, float] | tuple[int, int]], closed: bool, tol: float
    ) -> list[tuple[Segment, bool]]:
        # junction points between consecutive pieces
        n = len(pieces)
        starts: list[Pt] = []
        ends: list[Pt] = []
        for p in pieces:
            if len(p) == 5:
                starts.append(project(pts[p[0]], p[2], p[3]))
                ends.append(project(pts[p[1]], p[2], p[3]))
            else:
                starts.append(pts[p[0]])
                ends.append(pts[p[1]])
        junctions = list(range(n - 1)) + ([n - 1] if closed else [])
        for k in junctions:
            a, b = pieces[k], pieces[(k + 1) % n]
            shared = pts[a[1]]
            if len(a) == 5 and len(b) == 5:
                x = line_intersection(a[2], a[3], b[2], b[3])
                if x is not None and dist(x, shared) <= JUNCTION_FACTOR * tol:
                    point = x
                else:
                    point = lerp(ends[k], starts[(k + 1) % n], 0.5)
            elif len(a) == 5:
                point = ends[k]
            elif len(b) == 5:
                point = starts[(k + 1) % n]
            else:
                point = shared
            ends[k] = point
            starts[(k + 1) % n] = point
        out: list[tuple[Segment, bool]] = []
        for k, p in enumerate(pieces):
            if len(p) == 5:
                out.append((Line(starts[k], ends[k]), p[1] - p[0] > 1))
            else:
                out.append((Line(starts[k], ends[k]), False))
        return out


def _hard_corners(pts: list[Pt], closed: bool, tol: float) -> list[int]:
    """Indices that split a chain before fitting: the ends and every point far (4 × tol) from the chord of its
    neighbours, which no line within tol of all three points can pass (so no straightened run contains it inside)."""
    n = len(pts)
    cuts = [0]
    limit = HARD_CORNER_FACTOR * tol
    for k in range(1, n - 1):
        a, b, c = pts[k - 1], pts[k], pts[k + 1]
        dx, dy = c[0] - a[0], c[1] - a[1]
        length = math.hypot(dx, dy)
        if length <= limit:
            continue
        if abs((b[0] - a[0]) * dy - (b[1] - a[1]) * dx) / length > limit:
            cuts.append(k)
    cuts.append(n - 1)
    _ = closed
    return cuts


def _path_length(pts: list[Pt], lo: int, hi: int) -> float:
    return sum(dist(pts[k], pts[k + 1]) for k in range(lo, hi))


# --------------------------------------------------------------------------------------------------------------------


class RefitArcs:
    key = "refit_arcs"
    label = "Re-fit arcs"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        tol = ctx.tol.arc_fit_tolerance
        items = list(items)
        chains, closed = _line_chains(items)
        replaced: dict[int, list[Item]] = {}
        count = 0
        where: list[Pt] = []
        for ids, is_closed in zip(chains, closed, strict=True):
            if len(ids) < ARC_MIN_SEGMENTS:
                continue
            pts = [items[i].seg.a for i in ids] + [items[ids[-1]].seg.b]
            if is_closed:
                whole = self._closed_circle(pts, tol)
                if whole is not None and not any(items[i].made for i in ids):
                    replaced[ids[0]] = [replace(items[ids[0]], seg=s) for s in whole]
                    for i in ids[1:]:
                        replaced[i] = []
                    count += 1
                    where.append(pts[0])
                    continue
                pts, ids = _rotate_closed(pts, ids)
            segs: list[Segment] = [items[i].seg for i in ids]
            made = [items[i].made for i in ids]
            new: list[Segment] = []
            i = 0
            n = len(segs)
            changed = False
            while i < n:
                j = self._longest_run(pts, made, i, n, tol)
                if j is None:
                    new.append(segs[i])
                    i += 1
                    continue
                fit = fit_circle(pts[i : j + 1])
                assert fit is not None
                c, r, _ = fit
                a = _on_circle(pts[i], c, r)
                b = _on_circle(pts[j], c, r)
                ccw = turning(pts[i : j + 1]) > 0
                if new and isinstance(new[-1], Line):
                    new[-1] = Line(new[-1].a, a)
                new.append(Arc(a, b, c, ccw))
                pts[j] = b
                if j < n and isinstance(segs[j], Line):
                    segs[j] = Line(b, segs[j].b)
                count += 1
                where.append(lerp(a, b, 0.5))
                changed = True
                i = j
            if changed:
                if is_closed and new and isinstance(new[-1], Line) and isinstance(new[0], Arc):
                    new[-1] = Line(new[-1].a, new[0].a)
                replaced[ids[0]] = [replace(items[ids[0]], seg=s) for s in new]
                for k in ids[1:]:
                    replaced[k] = []
        out: list[Item] = []
        for k, it in enumerate(items):
            out.extend(replaced.get(k, [it]))
        ctx.record(self.key, count, tol, where)
        return out

    @staticmethod
    def _fits(pts: list[Pt], i: int, j: int, tol: float) -> bool:
        window = pts[i : j + 1]
        signs = set()  # checked first: it is cheap and rejects most windows (corners that turn both ways)
        for k in range(1, len(window) - 1):
            ax, ay = window[k][0] - window[k - 1][0], window[k][1] - window[k - 1][1]
            bx, by = window[k + 1][0] - window[k][0], window[k + 1][1] - window[k][1]
            cr = ax * by - ay * bx
            if abs(cr) > 1e-15:
                signs.add(cr > 0)
                if len(signs) > 1:
                    return False
        if len(signs) != 1:
            return False
        fit = fit_circle(window)
        if fit is None:
            return False
        c, _r, dev = fit
        if dev > tol:
            return False
        total = 0.0
        for k in range(len(window) - 1):
            d = angle_of(sub(window[k + 1], c)) - angle_of(sub(window[k], c))
            total += (d + math.pi) % (2 * math.pi) - math.pi
        return abs(total) < 2 * math.pi - 1e-6

    def _longest_run(self, pts: list[Pt], made: list[bool], i: int, n: int, tol: float) -> int | None:
        """The largest j ≥ i + 6 such that segments i..j-1 are unstraightened and their points fit a circle."""
        limit = i
        while limit < n and not made[limit]:
            limit += 1
        if limit - i < ARC_MIN_SEGMENTS or not self._fits(pts, i, i + ARC_MIN_SEGMENTS, tol):
            return None
        good, step = i + ARC_MIN_SEGMENTS, ARC_MIN_SEGMENTS
        bad = None
        while True:
            nxt = min(good + step, limit)
            if nxt == good:
                break
            if self._fits(pts, i, nxt, tol):
                good = nxt
                step *= 2
            else:
                bad = nxt
                break
        if bad is not None:
            lo, hi = good, bad
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if self._fits(pts, i, mid, tol):
                    lo = mid
                else:
                    hi = mid
            good = lo
        return good

    @staticmethod
    def _closed_circle(pts: list[Pt], tol: float) -> list[Segment] | None:
        ring = pts[:-1]
        if len(ring) < ARC_MIN_SEGMENTS:
            return None
        fit = fit_circle(ring)
        if fit is None:
            return None
        c, r, dev = fit
        if dev > tol:
            return None
        ccw = turning([*ring, ring[0], ring[1]]) > 0
        left = (c[0] - r, c[1])
        right = (c[0] + r, c[1])
        return [Arc(left, right, c, ccw), Arc(right, left, c, ccw)]


def _on_circle(p: Pt, c: Pt, r: float) -> Pt:
    u = unit(sub(p, c))
    return (c[0] + u[0] * r, c[1] + u[1] * r)


# --------------------------------------------------------------------------------------------------------------------


class MergeCollinear:
    key = "merge_collinear"
    label = "Merge collinear lines"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        tol = ctx.tol.straighten_tolerance
        snap = math.radians(ctx.tol.angle_snap)
        items = list(items)
        chains, closed = _line_chains(items, lines_only=False)
        replaced: dict[int, list[Item]] = {}
        count = 0
        where: list[Pt] = []
        for ids, is_closed in zip(chains, closed, strict=True):
            if len(ids) < 2:
                continue
            segs = [items[i].seg for i in ids]
            merged: list[Segment] = [segs[0]]
            for s in segs[1:]:
                m = merge_pair(merged[-1], s, tol, snap)
                if m is None:
                    merged.append(s)
                else:
                    merged[-1] = m
                    count += 1
                    where.append(s.a)
            if is_closed and len(merged) > 2:
                m = merge_pair(merged[-1], merged[0], tol, snap)
                if m is not None:
                    merged[0] = m
                    merged.pop()
                    count += 1
            if len(merged) != len(segs):
                replaced[ids[0]] = [replace(items[ids[0]], seg=s) for s in merged]
                for k in ids[1:]:
                    replaced[k] = []
        out: list[Item] = []
        for k, it in enumerate(items):
            out.extend(replaced.get(k, [it]))
        ctx.record(self.key, count, 0.0, where)
        return out


def merge_pair(p: Segment, s: Segment, tol: float, snap: float) -> Segment | None:
    """One segment for two consecutive ones (p.b == s.a), or None."""
    if isinstance(p, Line) and isinstance(s, Line):
        if p.length == 0 or s.length == 0:
            return Line(p.a, s.b)
        cosang = dot(p.direction, s.direction)
        if cosang <= 0 or math.acos(min(1.0, cosang)) > max(snap, 1e-12):
            return None
        if point_line_distance(p.b, p.a, s.b) > tol:
            return None
        return Line(p.a, s.b)
    if isinstance(p, Arc) and isinstance(s, Arc):
        if p.ccw != s.ccw or dist(p.c, s.c) > tol or abs(p.radius - s.radius) > tol:
            return None
        if abs(p.sweep) + abs(s.sweep) > MAX_ARC_SWEEP:
            return None
        return Arc(p.a, _on_circle(s.b, p.c, p.radius), p.c, p.ccw)
    return None


# --------------------------------------------------------------------------------------------------------------------


def components(segs: list[Segment], radius: float) -> list[list[int]]:
    """Groups of segments whose end points lie within ``radius`` of each other (union-find over a grid hash)."""
    grid = PointGrid(max(radius, 1e-6))
    owner: list[int] = []
    parent = list(range(len(segs)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        a, b = find(x), find(y)
        if a != b:
            parent[max(a, b)] = min(a, b)

    first: dict[Pt, int] = {}  # identical end points are joined directly; only distinct points go through the grid
    for i, s in enumerate(segs):
        for p in (s.a, s.b):
            seen = first.get(p)
            if seen is None:
                first[p] = i
                grid.add(p)
                owner.append(i)
            else:
                union(seen, i)
    for k, p in enumerate(grid.points):
        for j in grid.near(p, radius):
            if j > k:
                union(owner[k], owner[j])
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(segs)):
        groups[find(i)].append(i)
    return [groups[k] for k in sorted(groups)]


def dominant_direction(lines: list[Line], window: float) -> float | None:
    """The strongest direction d in [0, π/2) of lines folded modulo 90°, weighted by length (SPEC §4.2)."""
    quarter = math.pi / 2
    folded = sorted(((angle_of(s.direction) % quarter, s.length) for s in lines if s.length > 0), key=lambda t: t[0])
    if not folded:
        return None
    n = len(folded)
    ext = folded + [(a + quarter, w) for a, w in folded]
    best_w, best = -1.0, (0, 0)
    j = 0
    total = 0.0
    for i in range(n):
        if j < i:
            j, total = i, 0.0
        while j < i + n and ext[j][0] - ext[i][0] <= 2 * window:
            total += ext[j][1]
            j += 1
        if total > best_w + 1e-12:
            best_w, best = total, (i, j)
        total -= ext[i][1]
    i, j = best
    sx = sy = 0.0
    for a, w in ext[i:j]:
        sx += w * math.cos(4 * a)
        sy += w * math.sin(4 * a)
    d = (math.atan2(sy, sx) / 4) % quarter
    if d < EXACT_ANGLE or quarter - d < EXACT_ANGLE:
        d = 0.0
    return d


def angle_to_dominant(line: Line, d: float) -> tuple[float, float]:
    """(signed rotation that puts the line on the nearest of d + k·90°, its size)."""
    quarter = math.pi / 2
    a = angle_of(line.direction)
    k = round((a - d) / quarter)
    target = d + k * quarter
    delta = target - a
    return delta, abs(delta)


class SnapAngles:
    key = "snap_angles"
    label = "Square lines to each part's directions"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        snap = math.radians(ctx.tol.angle_snap)
        radius = max(ctx.tol.join_tolerance, ctx.tol.max_gap)
        items = list(items)
        segs = [it.seg for it in items]
        rotated: set[int] = set()
        moved = 0.0
        where: list[Pt] = []
        for group in components(segs, radius):
            lines = [i for i in group if isinstance(items[i].seg, Line)]
            d = dominant_direction([items[i].seg for i in lines], snap)  # type: ignore[misc]
            if d is None:
                continue
            for i in lines:
                s = items[i].seg
                assert isinstance(s, Line)
                delta, size = angle_to_dominant(s, d)
                if size <= EXACT_ANGLE or size > snap:
                    continue
                m = s.midpoint()
                new = Line(rotate(s.a, delta, m), rotate(s.b, delta, m))
                moved = max(moved, dist(new.a, s.a))
                items[i] = replace(items[i], seg=new)
                rotated.add(i)
                where.append(m)
        if rotated:
            _reconnect(items, rotated, segs)
        ctx.record(self.key, len(rotated), moved, where)
        return items


def _reconnect(items: list[Item], rotated: set[int], before: list[Segment]) -> None:
    """Recompute vertices shared by two lines (at least one rotated) as their intersection."""
    g = build_graph(before)
    for node, hs in g.incident.items():
        if len(hs) != 2:
            continue
        i, j = hs[0] // 2, hs[1] // 2
        if i == j or (i not in rotated and j not in rotated):
            continue
        si, sj = items[i].seg, items[j].seg
        if not (isinstance(si, Line) and isinstance(sj, Line)):
            continue
        x = line_intersection(si.a, sub(si.b, si.a), sj.a, sub(sj.b, sj.a))
        old = g.nodes.points[node]
        if x is None or dist(x, old) > max(si.length, sj.length):
            ei = si.a if hs[0] % 2 == 0 else si.b
            ej = sj.a if hs[1] % 2 == 0 else sj.b
            x = lerp(ei, ej, 0.5)
        items[i] = replace(items[i], seg=_move_end(si, hs[0] % 2 == 0, x))
        items[j] = replace(items[j], seg=_move_end(sj, hs[1] % 2 == 0, x))


def _move_end(s: Line, start: bool, p: Pt) -> Line:
    return Line(p, s.b) if start else Line(s.a, p)


# --------------------------------------------------------------------------------------------------------------------


@dataclass
class _End:
    item: int
    start: bool
    point: Pt


class Join:
    key = "join"
    label = "Join corners and gaps"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:
        tol = ctx.tol
        items = list(items)
        auto_n = 0
        auto_max = 0.0
        auto_where: list[Pt] = []
        offered: list[tuple[float, Pt]] = []
        closed_offered = 0
        closed_offered_max = 0.0
        ends = self._free_ends(items)
        reach = max(tol.join_tolerance, tol.max_gap)
        grid = PointGrid(max(reach, 1e-6))
        for e in ends:
            grid.add(e.point)
        pairs: list[tuple[float, int, int, Pt | None]] = []
        for a, ea in enumerate(ends):
            for b in grid.near(ea.point, 2.0 * reach):
                if b <= a or ends[b].item == ea.item:
                    continue
                cost, target = self._pair(items, ea, ends[b], tol.min_segment)
                if cost <= reach:
                    pairs.append((cost, a, b, target))
        pairs.sort(key=lambda p: (round(p[0], 12), p[1], p[2]))
        used: set[int] = set()
        for cost, a, b, target in pairs:
            if a in used or b in used:
                continue
            ea, eb = ends[a], ends[b]
            point = target if target is not None else lerp(ea.point, eb.point, 0.5)
            if cost > tol.join_tolerance:
                if not ctx.settings.close_offered_gaps:
                    offered.append((cost, point))
                    used.update((a, b))
                    continue
                closed_offered += 1
                closed_offered_max = max(closed_offered_max, cost)
            else:
                auto_n += 1
                auto_max = max(auto_max, dist(ea.point, point), dist(eb.point, point))
            auto_where.append(point)
            self._move(items, ea, point)
            self._move(items, eb, point)
            used.update((a, b))
        # endpoint onto a segment (splits it)
        t_count, t_max, items = self._t_junctions(items, tol.join_tolerance, tol.min_segment)
        ctx.record(self.key, auto_n + t_count, max(auto_max, t_max), auto_where)
        if closed_offered:
            ctx.record("close_offered_gaps", closed_offered, closed_offered_max)
        ctx.offered_gaps.extend(offered)
        return items

    @staticmethod
    def _free_ends(items: list[Item]) -> list[_End]:
        g = build_graph([it.seg for it in items])
        out = []
        for node, hs in sorted(g.incident.items()):
            if len(hs) == 1:
                h = hs[0]
                out.append(_End(h // 2, h % 2 == 0, g.nodes.points[node]))
        return out

    @staticmethod
    def _pair(items: list[Item], ea: _End, eb: _End, min_seg: float) -> tuple[float, Pt | None]:
        """Cost and meeting point of two free ends: lines meet at their intersection, when both ends lie within the
        cost of it (SPEC §4.2 ``join``); parallel lines and arcs meet end to end."""
        sa, sb = items[ea.item].seg, items[eb.item].seg
        if isinstance(sa, Line) and isinstance(sb, Line):
            da, db = sa.direction, sb.direction
            if abs(da[0] * db[1] - da[1] * db[0]) > PARALLEL_SIN:
                x = line_intersection(sa.a, da, sb.a, db)
                if x is not None and _keeps(sa, ea.start, x, min_seg) and _keeps(sb, eb.start, x, min_seg):
                    return max(dist(ea.point, x), dist(eb.point, x)), x
                return math.inf, None
            return dist(ea.point, eb.point), None
        if isinstance(sa, Arc) and isinstance(sb, Line):
            return dist(ea.point, eb.point), ea.point
        if isinstance(sb, Arc) and isinstance(sa, Line):
            return dist(ea.point, eb.point), eb.point
        return dist(ea.point, eb.point), None

    @staticmethod
    def _move(items: list[Item], e: _End, p: Pt) -> None:
        s = items[e.item].seg
        if isinstance(s, Line):
            items[e.item] = replace(items[e.item], seg=Line(p, s.b) if e.start else Line(s.a, p))
        else:
            items[e.item] = replace(items[e.item], seg=Arc(p, s.b, s.c, s.ccw) if e.start else Arc(s.a, p, s.c, s.ccw))

    @staticmethod
    def _t_junctions(items: list[Item], tol: float, min_seg: float) -> tuple[int, float, list[Item]]:
        ends = Join._free_ends(items)
        if not ends:
            return 0, 0.0, items
        index = BoxGrid(max(tol * 20, 1.0))
        for i, it in enumerate(items):
            index.add(i, it.seg.bbox())
        splits: dict[int, list[Pt]] = defaultdict(list)
        count = 0
        largest = 0.0
        for e in ends:
            p = e.point
            best: tuple[float, int, Pt] | None = None
            for i in sorted(index.query((p[0] - tol, p[1] - tol, p[0] + tol, p[1] + tol))):
                if i == e.item:
                    continue
                s = items[i].seg
                q = closest_point(p, s)
                d = dist(p, q)
                if d > tol or dist(q, s.a) <= min_seg or dist(q, s.b) <= min_seg:
                    continue
                if best is None or d < best[0]:
                    best = (d, i, q)
            if best is None:
                continue
            d, i, q = best
            Join._move(items, e, q)
            splits[i].append(q)
            count += 1
            largest = max(largest, d)
        if not splits:
            return 0, 0.0, items
        out: list[Item] = []
        for i, it in enumerate(items):
            if i not in splits:
                out.append(it)
                continue
            out.extend(replace(it, seg=s) for s in split_segment(it.seg, splits[i]))
        return count, largest, out


def _keeps(s: Line, start: bool, x: Pt, min_seg: float) -> bool:
    """Moving one end of a line to x must not reverse it or make it shorter than min_seg."""
    new = Line(x, s.b) if start else Line(s.a, x)
    return new.length >= min_seg and dot(sub(new.b, new.a), sub(s.b, s.a)) > 0


def split_segment(s: Segment, points: list[Pt]) -> list[Segment]:
    """Split a segment at points lying on it, in order along it."""
    if isinstance(s, Line):
        d = sub(s.b, s.a)
        ordered = sorted(points, key=lambda p: dot(sub(p, s.a), d))
        verts = [s.a, *ordered, s.b]
        return [Line(verts[k], verts[k + 1]) for k in range(len(verts) - 1) if not same_point(verts[k], verts[k + 1], 1e-12)]
    a0 = s.start_angle
    sweep = s.sweep

    def frac(p: Pt) -> float:
        rel = (angle_of(sub(p, s.c)) - a0) % (2 * math.pi)
        return rel / sweep if sweep > 0 else ((2 * math.pi - rel) % (2 * math.pi)) / -sweep

    ordered = sorted(points, key=frac)
    verts = [s.a, *ordered, s.b]
    return [
        Arc(verts[k], verts[k + 1], s.c, s.ccw) for k in range(len(verts) - 1) if not same_point(verts[k], verts[k + 1], 1e-12)
    ]


STEPS: tuple[RepairStep, ...] = (DropDegenerate(), Dedupe(), Straighten(), RefitArcs(), MergeCollinear(), SnapAngles(), Join())
