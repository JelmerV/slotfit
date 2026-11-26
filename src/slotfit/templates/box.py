"""Finger-jointed box panels (SPEC §4.6 ``finger_box``), shared by ``finger_box``, ``tray`` and ``tab_box``."""

from __future__ import annotations

from dataclasses import dataclass, field

from slotfit.geom import Contour
from slotfit.templates.build import EdgeSpec, Piece, TFeature, finger_bounds, finger_count, notch_pieces, trace_panel

FINGER_WIDTH_FACTOR = 2.5  # auto finger width = 2.5 t
RANK = {"front": 3, "back": 3, "left": 2, "right": 2, "bottom": 1, "top": 1}

# Corners of a panel as (edge, axis coordinate end) pairs that meet there.
CORNERS: tuple[tuple[tuple[str, int], tuple[str, int]], ...] = (
    (("bottom", 0), ("left", 0)),
    (("bottom", 1), ("right", 0)),
    (("top", 1), ("right", 1)),
    (("top", 0), ("left", 1)),
)


@dataclass
class Panel:
    name: str
    width: float
    height: float
    joints: dict[str, tuple[list[float], set[int]]] = field(default_factory=dict)  # edge -> (bounds, notched)
    extra: dict[str, list[Piece]] = field(default_factory=dict)  # edge -> more pieces (e.g. nothing for boxes)

    def edge_length(self, edge: str) -> float:
        return self.width if edge in ("bottom", "top") else self.height


@dataclass
class Joint:
    a: tuple[str, str]  # (panel, edge)
    b: tuple[str, str]
    length: float
    lo: float  # distance from the edge's start (axis 0) to the inner face
    hi: float  # distance from the edge's end to the inner face


def box_panels(
    length: float,
    width: float,
    height: float,
    t: float,
    inside: bool,
    finger_width: float,
    fixed_count: int,
    top_closed: bool,
    with_bottom: bool,
    foot: float,
) -> tuple[dict[str, Panel], list[TFeature]]:
    """Panels of a box with outside sizes L × W × H; ``foot`` is the distance from a wall's bottom to the inner face."""
    panels: dict[str, Panel] = {
        "front": Panel("front", length, height),
        "back": Panel("back", length, height),
        "left": Panel("left", width, height),
        "right": Panel("right", width, height),
    }
    if with_bottom:
        panels["bottom"] = Panel("bottom", length, width)
    if top_closed:
        panels["top"] = Panel("top", length, width)
    top_gap = t if top_closed else 0.0
    joints: list[Joint] = [
        Joint(("front", "left"), ("left", "left"), height, foot, top_gap),
        Joint(("front", "right"), ("right", "left"), height, foot, top_gap),
        Joint(("back", "left"), ("left", "right"), height, foot, top_gap),
        Joint(("back", "right"), ("right", "right"), height, foot, top_gap),
    ]
    if with_bottom:
        joints += [
            Joint(("front", "bottom"), ("bottom", "bottom"), length, t, t),
            Joint(("back", "bottom"), ("bottom", "top"), length, t, t),
            Joint(("left", "bottom"), ("bottom", "left"), width, t, t),
            Joint(("right", "bottom"), ("bottom", "right"), width, t, t),
        ]
    if top_closed:
        joints += [
            Joint(("front", "top"), ("top", "bottom"), length, t, t),
            Joint(("back", "top"), ("top", "top"), length, t, t),
            Joint(("left", "top"), ("top", "left"), width, t, t),
            Joint(("right", "top"), ("top", "right"), width, t, t),
        ]
    fw = finger_width if finger_width > 0 else FINGER_WIDTH_FACTOR * t
    features: list[TFeature] = []
    for j in joints:
        n = finger_count(j.length, fw, fixed_count)
        bounds = finger_bounds(j.length, n, j.lo, j.hi, inside)
        (pa, _ea), (pb, _eb) = j.a, j.b
        higher = pa if RANK[pa] > RANK[pb] else pb
        odd = {k for k in range(n) if k % 2 == 1}
        even = {k for k in range(n) if k % 2 == 0}
        for p, e in (j.a, j.b):
            panels[p].joints[e] = (bounds, odd if p == higher else even)
        for (p, e), (q, f) in ((j.a, j.b), (j.b, j.a)):
            notched = panels[p].joints[e][1]
            fingers = n - len(notched)
            features.append(
                TFeature(
                    name=f"{p}:{e}",
                    kind="finger_edge",
                    part=p,
                    contour=0,
                    roles={"outer": [f"{p}:{e}:outer"], "inner": [f"{p}:{e}:inner"], "connectors": [f"{p}:{e}:inner:step"]},
                    measured=t,
                    length=j.length,
                    count=fingers,
                    mates=[f"{q}:{f}"],
                )
            )
    return panels, features


def trace_box_panel(panel: Panel, t: float) -> Contour:
    """The panel's outline: its rectangle minus notches t deep and minus corner squares (SPEC §4.6)."""
    removed: set[tuple[str, int]] = set()
    for (e1, end1), (e2, end2) in CORNERS:
        if _end_notched(panel, e1, end1) or _end_notched(panel, e2, end2):
            removed.add((e1, end1))
            removed.add((e2, end2))
    edges: dict[str, EdgeSpec] = {}
    for edge in ("bottom", "right", "top", "left"):
        e_len = panel.edge_length(edge)
        if edge in panel.joints:
            bounds, notched = panel.joints[edge]
            inner_tag = f"{panel.name}:{edge}:inner"
            pieces = notch_pieces(bounds, notched, t, inner_tag)
            corner_tag = inner_tag
            base = f"{panel.name}:{edge}:outer"
        else:
            pieces = []
            corner_tag = f"{panel.name}:{edge}:corner"
            base = f"{panel.name}:{edge}:plain"
        if (edge, 0) in removed:
            pieces.append(Piece(0.0, t, t, corner_tag))
        if (edge, 1) in removed:
            pieces.append(Piece(e_len - t, e_len, t, corner_tag))
        pieces.extend(panel.extra.get(edge, []))
        edges[edge] = EdgeSpec(pieces=pieces, base_tag=base)
    return trace_panel(panel.width, panel.height, edges)


def _end_notched(panel: Panel, edge: str, end: int) -> bool:
    if edge not in panel.joints:
        return False
    bounds, notched = panel.joints[edge]
    n = len(bounds) - 1
    return (0 if end == 0 else n - 1) in notched


def outside_size(
    length: float, width: float, height: float, t: float, inside: bool, top_closed: bool, foot_extra: float
) -> tuple[float, float, float]:
    """Outside L × W × H from the given size; ``foot_extra`` is the inside-to-outside height added at the bottom."""
    if not inside:
        return length, width, height
    return length + 2 * t, width + 2 * t, height + foot_extra + (t if top_closed else 0.0)
