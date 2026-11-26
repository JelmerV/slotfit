"""Shared construction for the templates: a rectilinear panel tracer with role tags, layout and feature records.

A panel is a rectangle whose four edges (bottom, right, top, left, walked counter-clockwise) each carry a *profile*:
pieces of the edge that sit at an inward depth (positive: a notch or slot, negative: a tab standing out). The tracer
walks the edges, steps between pieces, meets the neighbouring edge at each corner, then merges collinear lines. Every
segment keeps the tags of the pieces it came from, which become the feature roles.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

from slotfit.geom import Contour, Line, Pt, Segment, add, merge_collinear_lines, mul, rot90
from slotfit.model import Drawing, Feature, Part, PassThrough, PositionLink, Roles

EDGE_NAMES: tuple[str, ...] = ("bottom", "right", "top", "left")
SCREW_TIP_CLEARANCE = 1.0  # [mm] the T-slot of a captive nut runs this far beyond the screw tip
NUT_PLAY = 0.2  # [mm] added to the nut's across-flats and thickness for its cross-cut (SPEC §4.6)
LABEL_HEIGHT = 5.0  # [mm] engraved part names
PIECE_EPS = 1e-9


@dataclass
class Piece:
    lo: float  # along the edge's axis (x for bottom/top, y for left/right), in panel coordinates
    hi: float
    depth: float  # inward [mm]; negative stands out
    tag: str  # role tag of the line at this depth


@dataclass
class EdgeSpec:
    """Pieces of one edge in axis coordinates; uncovered stretches are at depth 0 with ``base_tag``."""

    pieces: list[Piece] = field(default_factory=list)
    base_tag: str = ""


def finger_count(length: float, finger_width: float, fixed: int) -> int:
    """n odd and ≥ 3: ``fixed`` when given, else the odd number nearest to E / fw (SPEC §4.6)."""
    if fixed:
        n = fixed if fixed % 2 == 1 else fixed + 1
        return max(3, n)
    x = length / finger_width
    n = 2 * math.floor((x - 1.0) / 2.0 + 0.5) + 1
    return max(3, n)


def finger_bounds(length: float, n: int, a: float, b: float, inside: bool) -> list[float]:
    """Segment boundaries 0 = b_0 < … < b_n = E (SPEC §4.6)."""
    if inside:
        inner = [a + j * (length - a - b) / n for j in range(1, n)]
    else:
        inner = [j * length / n for j in range(1, n)]
    return [0.0, *inner, length]


def notch_pieces(bounds: list[float], notched: set[int], depth: float, tag_inner: str) -> list[Piece]:
    return [Piece(bounds[j], bounds[j + 1], depth, tag_inner) for j in range(len(bounds) - 1) if j in notched]


def _profile(edge_len: float, spec: EdgeSpec, reverse: bool) -> list[tuple[float, float, float, str]]:
    """Split the edge [0, E] into pieces with one depth each, in walking order (s from the edge's start corner)."""
    cuts = {0.0, edge_len}
    for p in spec.pieces:
        cuts.add(min(max(p.lo, 0.0), edge_len))
        cuts.add(min(max(p.hi, 0.0), edge_len))
    xs = sorted(cuts)
    out: list[tuple[float, float, float, str]] = []
    for lo, hi in itertools.pairwise(xs):
        if hi - lo <= PIECE_EPS:
            continue
        mid = (lo + hi) / 2
        covering = [p for p in spec.pieces if p.lo - PIECE_EPS <= mid <= p.hi + PIECE_EPS]
        if covering:
            best = max(covering, key=lambda p: abs(p.depth))
            depth, tag = best.depth, best.tag
        else:
            depth, tag = 0.0, spec.base_tag
        if out and abs(out[-1][2] - depth) <= PIECE_EPS and out[-1][3] == tag:
            out[-1] = (out[-1][0], hi, depth, tag)
        else:
            out.append((lo, hi, depth, tag))
    if reverse:
        out = [(edge_len - hi, edge_len - lo, d, t) for lo, hi, d, t in reversed(out)]
    return out


def trace_panel(width: float, height: float, edges: dict[str, EdgeSpec]) -> Contour:
    """Trace a panel [0, W] × [0, H] counter-clockwise with the given edge profiles; returns a tagged contour.

    A step between two pieces gets the tags ``<tag>:step`` of both pieces it joins.
    """
    corners: list[Pt] = [(0.0, 0.0), (width, 0.0), (width, height), (0.0, height)]
    dirs: list[Pt] = [(1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)]
    lengths = [width, height, width, height]
    reverse = [False, False, True, True]
    profiles = [_profile(lengths[i], edges.get(EDGE_NAMES[i], EdgeSpec()), reverse[i]) for i in range(4)]

    points: list[Pt] = []
    tags: list[frozenset[str]] = []  # tag of the segment that starts at points[i]
    for i in range(4):
        u = dirs[i]
        v = rot90(u)  # inward normal of a counter-clockwise outline
        prev = profiles[i - 1]
        prof = profiles[i]
        up = dirs[i - 1]
        corner = corners[i]
        d_prev = prev[-1][2]
        d_this = prof[0][2]
        start = add(add(corner, mul(up, -d_this)), mul(u, d_prev))
        points.append(start)
        tags.append(frozenset({prof[0][3]}))
        for k in range(len(prof) - 1):
            s = prof[k][1]
            p1 = add(add(corner, mul(u, s)), mul(v, prof[k][2]))
            p2 = add(add(corner, mul(u, s)), mul(v, prof[k + 1][2]))
            points.append(p1)
            tags.append(frozenset({f"{prof[k][3]}:step", f"{prof[k + 1][3]}:step"}))
            points.append(p2)
            tags.append(frozenset({prof[k + 1][3]}))
    segs: list[Segment] = []
    seg_tags: list[frozenset[str]] = []
    n = len(points)
    for i in range(n):
        a, b = points[i], points[(i + 1) % n]
        segs.append(Line(a, b))
        seg_tags.append(tags[i])
    merged, merged_tags = merge_collinear_lines(segs, seg_tags)
    return Contour(merged, tags=merged_tags)


def rect_hole(x0: float, y0: float, x1: float, y1: float, tags: tuple[str, str, str, str]) -> Contour:
    """A rectangular hole, clockwise, with tags for its bottom, right, top and left sides."""
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % 4]) for i in range(4)]
    c = Contour(segs, tags=[frozenset({t}) for t in tags])
    return c.reversed()


# --------------------------------------------------------------------------------------------------------------------
# Template parts and features before numbering


@dataclass
class TPart:
    """A template part in its own coordinates (lower-left of its extent at the origin)."""

    name: str
    outer: Contour
    holes: list[Contour] = field(default_factory=list)
    engrave: list[Segment] = field(default_factory=list)


@dataclass
class TFeature:
    """A template feature described by role tags on one contour of a named part."""

    name: str  # unique within the template
    kind: str
    part: str
    contour: int  # 0 = outline, i = holes[i - 1]
    roles: dict[str, list[str]]  # role -> tags
    measured: float
    length: float = 0.0
    count: int = 0
    mates: list[str] = field(default_factory=list)
    position: tuple[str, str, float] | None = None  # (edge tag on the outline, reference, k)
    screw: str = ""
    hole: str = ""  # captive nut: the mated hole feature's name
    direction: Pt = (0.0, 1.0)


@dataclass
class TemplateResult:
    drawing: Drawing
    features: list[Feature]
    names: dict[str, str]  # part label -> template part name
    thickness: float


def layout(parts: list[TPart], spacing: float) -> list[tuple[TPart, Pt]]:
    """Left to right in one row, ``spacing`` apart, bottoms at y = 0 (SPEC §4.5)."""
    out: list[tuple[TPart, Pt]] = []
    x = 0.0
    for p in parts:
        x0, y0, x1, _ = p.outer.bbox()
        out.append((p, (x - x0, -y0)))
        x += (x1 - x0) + spacing
    return out


def assemble(parts: list[TPart], features: list[TFeature], spacing: float, thickness: float, group_name: str) -> TemplateResult:
    """Lay the parts out, number them (SPEC §4.3), make contours canonical and turn tags into feature roles."""
    from slotfit.detect.ids import assign_ids
    from slotfit.parts import number_parts, order_contours

    placed = layout(parts, spacing)
    built: list[tuple[Part, TPart, list[Contour], list[int]]] = []
    passthrough: list[PassThrough] = []
    for tp, offset in placed:
        outer = tp.outer.translated(offset).canonical(ccw=True)
        holes = [h.translated(offset).canonical(ccw=False) for h in tp.holes]
        order = order_contours(holes)
        contours = [outer, *[holes[i] for i in order]]
        part = Part(label=tp.name, contours=contours)
        # hole index in the template (1-based, as in TFeature.contour) -> contour index in the part
        index = [0] + [order.index(i) + 1 for i in range(len(holes))]
        built.append((part, tp, contours, index))
        if tp.engrave:
            passthrough.append(PassThrough(kind="engrave", layer="ENGRAVE", segs=[s.translated(offset) for s in tp.engrave]))
    labels = number_parts([b[0] for b in built])
    names: dict[str, str] = {}
    by_name: dict[str, tuple[Part, list[int]]] = {}
    for (part, tp, _, index), label in zip(built, labels, strict=True):
        names[label] = tp.name
        part.label = label
        by_name[tp.name] = (part, index)
    drawing = Drawing(parts=sorted((b[0] for b in built), key=lambda p: int(p.label[1:])), passthrough=passthrough)

    feats: list[Feature] = []
    tf_by_name = {tf.name: tf for tf in features}
    made: dict[str, Feature] = {}
    for tf in features:
        part, index = by_name[tf.part]
        ci = index[tf.contour]
        contour = part.contours[ci]
        roles = Roles(**{role: _indices(contour, tags) for role, tags in tf.roles.items()})
        position = None
        if tf.position is not None:
            edge_tag, ref, k = tf.position
            edge = _indices(part.contours[0], [edge_tag])
            if len(edge) != 1:
                raise AssertionError(f"{tf.name}: position edge {edge_tag!r} matches {len(edge)} segments")
            position = PositionLink(edge=edge[0], reference=ref, k=k, on=True, confidence=1.0, source="template")
        f = Feature(
            kind=tf.kind,
            source="template",
            part=part.label,
            contour=ci,
            depth=contour.depth,
            group=group_name,
            roles=roles,
            position=position,
            confidence=1.0,
        )
        f.measured.value = tf.measured
        f.measured.length = tf.length
        f.measured.count = tf.count
        f.measured.screw = tf.screw
        f.axis.direction = tf.direction
        made[tf.name] = f
        feats.append(f)
    assign_ids(drawing, feats)
    for tf in features:
        f = made[tf.name]
        f.mates = sorted(made[m].id for m in tf.mates)
        if tf.hole:
            f.hole = made[tf.hole].id
    _ = tf_by_name
    for c in (c for p in drawing.parts for c in p.contours):
        c.tags = []
    return TemplateResult(drawing=drawing, features=feats, names=names, thickness=thickness)


def _indices(contour: Contour, tags: list[str]) -> list[int]:
    wanted = set(tags)
    return [i for i, t in enumerate(contour.tags) if t & wanted]


def label_strokes(name: str, centre: Pt) -> list[Segment]:
    from slotfit.font import text_segments

    return text_segments(name.upper(), centre, LABEL_HEIGHT, anchor="centre")
