"""Repair (SPEC §4.2) and part building (§4.3): a classified RawDrawing becomes a Drawing of closed parts.

Each class of geometry (through cuts, and pockets of each depth) is repaired on its own by the registered steps in
their fixed order. Closed contours are then the bounded faces of the planar graph of the repaired segments, which
also splits an edge shared by two parts into one copy per part (``split_shared``); what is not closed stays loose.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass, field

from slotfit.geom import Arc, Contour, Line, Segment, angle_of, circle_arcs, dist, merge_collinear_lines
from slotfit.importers.base import RawDrawing
from slotfit.importers.layers import Classified, classify
from slotfit.model import Drawing, LooseChain, Offer, PassThrough, Problem, RepairRecord
from slotfit.parts import build_parts
from slotfit.registry import Registry
from slotfit.repair.graph import Graph, build_graph, cycle_area, faces, half_segment, open_chains, prune_dangling
from slotfit.repair.steps import STEPS, Context, Item, RepairStep, components, dominant_direction
from slotfit.settings import Project, ResolvedTolerances, fmt_g

HAND_DRAWN_ANGLE = 5.0  # [°] lines within this of the dominant directions but not within angle_snap look hand-drawn
HAND_DRAWN_SHARE = 0.20
HAND_DRAWN_GAP = 0.1  # [mm] median gap at the open ends
AREA_EPS = 1e-9  # [mm²] faces smaller than this are not contours
EXACT_MERGE = 1e-9
CIRCLE_SAME = 1e-7  # relative: arcs of one circle when centres and radii agree this closely


class SplitShared:
    key = "split_shared"
    label = "Split shared edges"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:  # the work happens while building contours
        return items


class Orient:
    key = "orient"
    label = "Orient contours"

    def run(self, items: list[Item], ctx: Context) -> list[Item]:  # the work happens while building parts
        return items


REPAIRS: Registry[RepairStep] = Registry("repair step", "slotfit.repairs")
for _step in (*STEPS, SplitShared(), Orient()):
    REPAIRS.add(_step.key, _step)
STEP_ORDER: tuple[str, ...] = tuple(s.key for s in (*STEPS, SplitShared(), Orient()))


MESSAGES: dict[str, str] = {
    "drop_degenerate": "{n} degenerate segments dropped",
    "dedupe": "{n} duplicate lines removed",
    "straighten": "{n} wobbly lines straightened, moved ≤ {d} mm",
    "refit_arcs": "{n} arcs re-fitted from short lines",
    "merge_collinear": "{n} collinear lines merged",
    "snap_angles": "{n} lines squared to their part's directions, moved ≤ {d} mm",
    "join": "{n} gaps closed, largest {d} mm",
    "close_offered_gaps": "{n} larger gaps closed on request, largest {d} mm",
    "split_shared": "{n} shared edges split into one copy per part",
    "ignored": "{n} segments on ignored layers dropped",
}


def message(r: RepairRecord) -> str:
    template = MESSAGES.get(r.kind, r.kind.replace("_", " ") + ": {n}")
    return template.format(n=r.count, d=fmt_g(round(r.max_distance, 3)))


@dataclass
class RepairResult:
    drawing: Drawing
    records: list[RepairRecord] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    fallthrough_layers: list[str] = field(default_factory=list)
    hand_drawn_share: float = 0.0
    median_gap: float = 0.0
    pocket_layers_without_depth: list[str] = field(default_factory=list)


def repair(raw: RawDrawing, project: Project) -> RepairResult:
    """Classify, repair and build parts."""
    tol = project.tolerances.resolved()
    ctx = Context(tol=tol, settings=project.repair)
    groups: dict[tuple[str, float], list[Item]] = defaultdict(list)
    engrave: dict[str, list[Segment]] = defaultdict(list)
    fallthrough: set[str] = set()
    no_depth: set[str] = set()
    ignored = 0
    cache: dict[tuple[str, str, int, str, float], Classified] = {}
    for rs in raw.segments:
        ckey = (rs.layer, rs.colour, rs.aci, rs.kind_hint, rs.depth_hint)
        cls = cache.get(ckey)
        if cls is None:
            cls = classify(rs, project.layers)
            cache[ckey] = cls
        if cls.rule == "fallthrough":
            fallthrough.add(rs.layer)
        if cls.as_ == "ignore":
            ignored += 1
        elif cls.as_ == "engrave":
            engrave[rs.layer].append(rs.seg)
        else:
            if cls.as_ in ("pocket", "pocket_back") and cls.depth <= 0:
                no_depth.add(rs.layer)
            groups[(cls.as_, cls.depth)].append(Item(rs.seg, rs.layer, rs.curve))
    ctx.record("ignored", ignored)

    through: list[Contour] = []
    pockets: list[Contour] = []
    loose: list[LooseChain] = []
    shared_total = 0
    hand_share, median_gap = 0.0, 0.0
    for (kind, depth), items in sorted(groups.items(), key=lambda kv: (kv[0][0] != "cut", kv[0][0], kv[0][1])):
        for step in STEP_ORDER:
            if getattr(project.repair, step, True):
                items = REPAIRS.get(step).run(items, ctx)
        contours, chains, shared = build_contours(items, project.repair.split_shared)
        shared_total += shared
        layer = _main_layer(items)
        if kind == "cut":
            through.extend(Contour(segs, "through", 0.0, layer) for segs in contours)
            if tol.quality in ("precise", "normal"):
                hand_share, median_gap = hand_drawn_measure([it.seg for it in items], chains, tol)
        else:
            pockets.extend(Contour(segs, kind, depth, layer) for segs in contours)  # type: ignore[arg-type]
        loose.extend(LooseChain(c, layer) for c in chains)
    ctx.record("split_shared", shared_total)

    passthrough = [PassThrough(kind="engrave", layer=layer, segs=segs) for layer, segs in sorted(engrave.items())]
    passthrough.extend(raw.passthrough)
    parts, problems, stray = build_parts(through, pockets)
    loose.extend(LooseChain(c.segs, c.layer) for c in stray)
    drawing = Drawing(parts=parts, loose=loose, passthrough=passthrough, units=raw.units, format=raw.format)

    offers: list[Offer] = []
    if ctx.offered_gaps:
        largest = max(c for c, _ in ctx.offered_gaps)
        n_gaps, size = len(ctx.offered_gaps), fmt_g(round(largest, 3))
        text = f"{n_gaps} gaps up to {size} mm are larger than the join tolerance: close them?"
        offers.append(Offer(kind="gaps", message=text, value=largest))
    if tol.quality in ("precise", "normal") and (hand_share > HAND_DRAWN_SHARE or median_gap > HAND_DRAWN_GAP):
        offers.append(
            Offer(
                kind="hand_drawn",
                message="This drawing looks traced or hand-drawn: straighten it? (Drawing quality: rough / hand-drawn)",
                choices=["rough", "hand_drawn"],
                value=hand_share,
            )
        )
    for layer in sorted(no_depth):
        offers.append(
            Offer(
                kind="pocket_depth",
                message=f"Layer {layer!r} is a pocket layer without a depth: type its depth [mm]",
                choices=[layer],
            )
        )
    records = [ctx.records[k] for k in (*STEP_ORDER, "close_offered_gaps", "ignored") if k in ctx.records]
    for rec in records:
        rec.message = message(rec)
    return RepairResult(
        drawing=drawing,
        records=records,
        offers=offers,
        problems=problems,
        fallthrough_layers=sorted(fallthrough),
        hand_drawn_share=hand_share,
        median_gap=median_gap,
        pocket_layers_without_depth=sorted(no_depth),
    )


def _main_layer(items: list[Item]) -> str:
    counts: dict[str, int] = defaultdict(int)
    for it in items:
        counts[it.layer] += 1
    return max(sorted(counts), key=lambda k: counts[k]) if counts else ""


def build_contours(items: list[Item], split_shared: bool) -> tuple[list[list[Segment]], list[list[Segment]], int]:
    """Closed contours (counter-clockwise faces), loose chains, and the number of edges shared by two contours."""
    segs = [it.seg for it in items]
    g = build_graph(segs)
    active = set(range(len(segs)))
    dangling = prune_dangling(g, active)
    simple: list[list[Segment]] = []
    for loop in simple_loops(g, active):  # closed chains through nodes of degree 2: contours as they are
        active -= set(loop)
        chain = _loop_segments(g, loop)
        c = Contour(chain)
        simple.append(chain if c.signed_area() >= 0 else c.reversed().segs)
    while True:
        cycles = faces(g, active)
        owner: dict[int, int] = {}
        for k, cycle in enumerate(cycles):
            for h in cycle:
                owner[h] = k
        bridges = {i for i in active if owner.get(2 * i) is not None and owner.get(2 * i) == owner.get(2 * i + 1)}
        if not bridges:
            break
        active -= bridges
        dangling |= bridges
        dangling |= prune_dangling(g, active)
    bounded = [cyc for cyc in cycles if cycle_area(g, cyc) > AREA_EPS]
    use: dict[int, int] = defaultdict(int)
    for cyc in bounded:
        for h in cyc:
            use[h // 2] += 1
    shared = sum(1 for n in use.values() if n >= 2)
    contours: list[list[Segment]] = [_canonical_circle(merge_collinear_lines(s, None, EXACT_MERGE)[0]) for s in simple]
    taken: set[int] = set()
    for cyc in bounded:
        if not split_shared and any(h // 2 in taken for h in cyc):
            dangling |= {h // 2 for h in cyc if h // 2 not in taken}
            continue
        taken.update(h // 2 for h in cyc)
        segs_c = [half_segment(g, h) for h in cyc]
        merged, _ = merge_collinear_lines(segs_c, None, EXACT_MERGE)
        contours.append(_canonical_circle(merged))
    chains = open_chains(g, dangling) if dangling else []
    return contours, chains, shared if split_shared else 0


def _canonical_circle(segs: list[Segment]) -> list[Segment]:
    """A closed contour made only of arcs of one circle becomes two half arcs split at the leftmost point."""
    if not segs or not all(isinstance(s, Arc) for s in segs):
        return segs
    first = segs[0]
    assert isinstance(first, Arc)
    r0 = first.radius
    for s in segs:
        assert isinstance(s, Arc)
        if (
            dist(s.c, first.c) > CIRCLE_SAME * max(1.0, r0)
            or abs(s.radius - r0) > CIRCLE_SAME * max(1.0, r0)
            or s.ccw != first.ccw
        ):
            return segs
    if abs(sum(abs(s.sweep) for s in segs if isinstance(s, Arc)) - 2 * math.pi) > 1e-6:
        return segs
    return circle_arcs(first.c, r0, first.ccw)


def simple_loops(g: Graph, active: set[int]) -> list[list[int]]:
    """Connected components of the active segments in which every node has degree 2 (closed chains)."""
    node_segs: dict[int, list[int]] = defaultdict(list)
    for i in active:
        a, b = g.ends[i]
        node_segs[a].append(i)
        node_segs[b].append(i)
    seen: set[int] = set()
    loops: list[list[int]] = []
    for start in sorted(active):
        if start in seen:
            continue
        comp: list[int] = []
        stack = [start]
        ok = True
        while stack:
            i = stack.pop()
            if i in seen:
                continue
            seen.add(i)
            comp.append(i)
            for n in g.ends[i]:
                if len(node_segs[n]) != 2:
                    ok = False
                stack.extend(j for j in node_segs[n] if j not in seen)
        if ok:
            loops.append(sorted(comp))
    return loops


def _loop_segments(g: Graph, loop: list[int]) -> list[Segment]:
    """The segments of a closed chain, walked end to end from its first segment."""
    node_segs: dict[int, list[int]] = defaultdict(list)
    for i in loop:
        a, b = g.ends[i]
        node_segs[a].append(i)
        node_segs[b].append(i)
    first = loop[0]
    out = [g.segs[first]]
    node = g.ends[first][1]
    prev = first
    while True:
        nxt = [j for j in node_segs[node] if j != prev]
        if not nxt or nxt[0] == first:
            break
        j = nxt[0]
        a, b = g.ends[j]
        if a == node:
            out.append(g.segs[j])
            node = b
        else:
            out.append(g.segs[j].reversed())
            node = a
        prev = j
        if len(out) > len(loop):
            break
    return out


def hand_drawn_measure(segs: list[Segment], chains: list[list[Segment]], tol: ResolvedTolerances) -> tuple[float, float]:
    """(share of line length within 5° of its part's directions but not within angle_snap, median open-end gap)."""
    snap = math.radians(tol.angle_snap)
    window = math.radians(HAND_DRAWN_ANGLE)
    total = 0.0
    wobbly = 0.0
    for group in components(segs, max(tol.join_tolerance, tol.max_gap)):
        lines = [segs[i] for i in group if isinstance(segs[i], Line)]
        d = dominant_direction(lines, window)  # type: ignore[arg-type]
        if d is None:
            continue
        for s in lines:
            assert isinstance(s, Line)
            a = (angle_of(s.direction) - d) % (math.pi / 2)
            off = min(a, math.pi / 2 - a)
            total += s.length
            if snap < off <= window:
                wobbly += s.length
    share = wobbly / total if total > 0 else 0.0
    ends = [c[0].a for c in chains] + [c[-1].b for c in chains]
    gaps = []
    for i, p in enumerate(ends):
        others = [dist(p, q) for j, q in enumerate(ends) if j != i]
        if others:
            gaps.append(min(others))
    return share, statistics.median(gaps) if gaps else 0.0
