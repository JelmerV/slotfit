"""``tab_box``: an open box whose raised bottom is held by tabs through mortises (SPEC §4.6)."""

from __future__ import annotations

import math

from slotfit.geom import Contour, Line, Pt, Segment, add, circle_arcs, mul, rot90
from slotfit.settings import TabBoxSettings, fmt_g
from slotfit.templates.box import box_panels, trace_box_panel
from slotfit.templates.build import (
    NUT_PLAY,
    SCREW_TIP_CLEARANCE,
    EdgeSpec,
    Piece,
    TemplateResult,
    TFeature,
    TPart,
    assemble,
    rect_hole,
    trace_panel,
)

WALLS = ("front", "back", "left", "right")
MIN_TAB = 10.0  # [mm] auto tab width = max(10, 3 t)
TAB_FACTOR = 3.0
SCREW_LENGTH = {"M3": 16.0, "M4": 20.0}
HARDWARE = {"M3": (3.4, 5.5, 2.4), "M4": (4.5, 7.0, 3.2)}  # clearance, nut across flats, nut thickness
HOLE_LINK_K = 1.5
NUT_SETBACK = 2.0  # [mm] nut centre = screw_length − t − 2 from the body edge
# bottom edge -> (wall, wall bottom-edge tag); the bottom panel's x is the box X, its y the box Y
BOTTOM_EDGES = {"bottom": "front", "top": "back", "left": "left", "right": "right"}
INWARD: dict[str, tuple[float, float]] = {"bottom": (0.0, 1.0), "top": (0.0, -1.0), "left": (1.0, 0.0), "right": (-1.0, 0.0)}


def tab_layout(body: float, mid: float, tw: float, count: int, pitch: float) -> list[float]:
    """Tab centres placed symmetrically about the edge's midpoint at the given pitch."""
    return [mid + (i - (count - 1) / 2) * pitch for i in range(count)]


def nut_position(lo: float, hi: float, centres: list[float], tw: float) -> float:
    """The edge's midpoint if no tab is there, else the middle of the largest gap (first on ties) (SPEC §4.6)."""
    mid = (lo + hi) / 2
    if all(abs(mid - c) >= tw / 2 for c in centres):
        return mid
    edges = [lo] + [x for c in sorted(centres) for x in (c - tw / 2, c + tw / 2)] + [hi]
    gaps = [(edges[i], edges[i + 1]) for i in range(0, len(edges), 2)]
    best = max(gaps, key=lambda g: (round(g[1] - g[0], 9), -g[0]))
    return (best[0] + best[1]) / 2


class TabBox:
    key = "tab_box"
    label = "Tab-and-slot box"
    Settings = TabBoxSettings

    def generate(self, s: TabBoxSettings) -> TemplateResult:
        t = s.thickness
        inside = s.sizes == "inside"
        length, width, height = s.size.length, s.size.width, s.size.height
        if inside:
            length, width, height = length + 2 * t, width + 2 * t, height + 2 * t
        panels, features = box_panels(length, width, height, t, inside, 0.0, s.finger_count, False, False, 2 * t)
        tw = s.tab_width if s.tab_width > 0 else max(MIN_TAB, TAB_FACTOR * t)
        screw = s.fastening
        bottom_edges: dict[str, EdgeSpec] = {}
        holes: dict[str, list[Contour]] = {w: [] for w in WALLS}
        nuts: list[tuple[str, float]] = []
        for edge, wall in BOTTOM_EDGES.items():
            extent = length if edge in ("bottom", "top") else width
            body = extent - 2 * t
            count = s.tabs_per_edge if s.tabs_per_edge > 0 else max(1, math.floor(body / (3 * tw)))
            pitch = s.tab_pitch if s.tab_pitch > 0 else body / count
            centres = tab_layout(body, extent / 2, tw, count, pitch)
            # the extent rectangle minus everything outside the tabs, t deep: the body edge with tabs standing out
            tag = f"bottom:{edge}"
            cuts = [t] + [x for c in centres for x in (c - tw / 2, c + tw / 2)] + [extent - t]
            pieces = [Piece(0.0, t, t, f"{tag}:inner")]
            pieces += [Piece(cuts[i], cuts[i + 1], t, f"{tag}:inner") for i in range(0, len(cuts), 2)]
            pieces.append(Piece(extent - t, extent, t, f"{tag}:inner"))
            bottom_edges[edge] = EdgeSpec(pieces, base_tag=f"{tag}:outer")
            for k, c in enumerate(centres):
                name = f"m:{wall}:{k}"
                holes[wall].append(
                    rect_hole(c - tw / 2, t, c + tw / 2, 2 * t, (f"{name}:near", f"{name}:end", f"{name}:far", f"{name}:end"))
                )
                features.append(
                    TFeature(
                        name=name,
                        kind="mortise",
                        part=wall,
                        contour=len(holes[wall]),
                        roles={"walls": [f"{name}:near", f"{name}:far"], "connectors": [f"{name}:end"]},
                        measured=t,
                        length=tw,
                        mates=[tag],
                        position=(f"{wall}:bottom:plain", "near", 1.0),
                        direction=(0.0, 1.0),
                    )
                )
            features.append(
                TFeature(
                    name=tag,
                    kind="tab",
                    part="bottom",
                    contour=0,
                    roles={"outer": [f"{tag}:outer"], "inner": [f"{tag}:inner"], "connectors": [f"{tag}:inner:step"]},
                    measured=t,
                    length=tw,
                    count=count,
                    mates=[f"m:{wall}:{k}" for k in range(count)],
                )
            )
            if screw != "none":
                nuts.append((edge, nut_position(t, extent - t, centres, tw)))
        bottom = trace_panel(length, width, bottom_edges)

        if screw != "none":
            clearance, af, nt = HARDWARE[screw]
            screw_length = s.screw_length if s.screw_length > 0 else SCREW_LENGTH[screw]
            for edge, c in nuts:
                wall = BOTTOM_EDGES[edge]
                name = f"cn:{edge}"
                bottom = splice_tslot(bottom, edge, c, length, width, t, clearance, af, nt, screw_length, name)
                hole_name = f"h:{wall}"
                circle = Contour(
                    circle_arcs((c, HOLE_LINK_K * t), clearance / 2, ccw=False), tags=[frozenset({f"{hole_name}:arc"})] * 2
                )
                holes[wall].append(circle)
                features.append(
                    TFeature(
                        name=name,
                        kind="captive_nut",
                        part="bottom",
                        contour=0,
                        roles={
                            "walls": [f"{name}:wall"],
                            "nut": [f"{name}:nut"],
                            "bottom": [f"{name}:end"],
                            "mouth": [f"{name}:mouth"],
                        },
                        measured=screw_length,
                        length=screw_length - t - NUT_SETBACK,
                        screw=screw,
                        mates=[hole_name],
                        hole=hole_name,
                        direction=INWARD[edge],
                    )
                )
                features.append(
                    TFeature(
                        name=hole_name,
                        kind="hole",
                        part=wall,
                        contour=len(holes[wall]),
                        roles={"walls": [f"{hole_name}:arc"]},
                        measured=clearance,
                        mates=[name],
                        position=(f"{wall}:bottom:plain", "centre", HOLE_LINK_K),
                        screw=screw,
                    )
                )
        parts = [TPart(name=w, outer=trace_box_panel(panels[w], t), holes=holes[w]) for w in WALLS]
        parts.append(TPart(name="bottom", outer=bottom))
        return assemble(parts, features, s.part_spacing, t, f"{fmt_g(t)} mm sheet")


def splice_tslot(
    contour: Contour,
    edge: str,
    centre: float,
    length: float,
    width: float,
    t: float,
    clearance: float,
    af: float,
    nt: float,
    screw_length: float,
    name: str,
) -> Contour:
    """Cut a captive-nut T-slot into the bottom's body edge (the line t inside the extent) at ``centre``."""
    frames: dict[str, tuple[Pt, Pt]] = {  # (point on the body edge at the centre, inward direction)
        "bottom": ((centre, t), (0.0, 1.0)),
        "top": ((centre, width - t), (0.0, -1.0)),
        "left": ((t, centre), (1.0, 0.0)),
        "right": ((length - t, centre), (-1.0, 0.0)),
    }
    origin, inward = frames[edge]
    along = (inward[1], -inward[0])  # walking direction of a counter-clockwise outline at this edge
    nut_centre = screw_length - t - NUT_SETBACK
    n0 = nut_centre - (nt + NUT_PLAY) / 2
    n1 = nut_centre + (nt + NUT_PLAY) / 2
    end = screw_length - t + SCREW_TIP_CLEARANCE
    hw, hn = clearance / 2, (af + NUT_PLAY) / 2

    def p(a: float, d: float) -> Pt:
        return add(add(origin, mul(along, a)), mul(inward, d))

    path = [
        (p(-hw, 0), p(-hw, n0), "wall"),
        (p(-hw, n0), p(-hn, n0), "nut"),
        (p(-hn, n0), p(-hn, n1), "nut"),
        (p(-hn, n1), p(-hw, n1), "nut"),
        (p(-hw, n1), p(-hw, end), "wall"),
        (p(-hw, end), p(hw, end), "end"),
        (p(hw, end), p(hw, n1), "wall"),
        (p(hw, n1), p(hn, n1), "nut"),
        (p(hn, n1), p(hn, n0), "nut"),
        (p(hn, n0), p(hw, n0), "nut"),
        (p(hw, n0), p(hw, 0), "wall"),
    ]
    _ = rot90
    for i, seg in enumerate(contour.segs):
        if not isinstance(seg, Line):
            continue
        d = (seg.b[0] - seg.a[0], seg.b[1] - seg.a[1])
        rel = (origin[0] - seg.a[0], origin[1] - seg.a[1])
        length_sq = d[0] * d[0] + d[1] * d[1]
        if length_sq == 0:
            continue
        cross = d[0] * rel[1] - d[1] * rel[0]
        u = (d[0] * rel[0] + d[1] * rel[1]) / length_sq
        if abs(cross) / math.sqrt(length_sq) < 1e-9 and 0 < u < 1:
            tag = contour.tags[i]
            mouth = frozenset({*tag, f"{name}:mouth"})  # the edge pieces beside the slot: the nut's mouth
            new: list[Segment] = [Line(seg.a, p(-hw, 0))]
            new_tags = [mouth]
            for a, b, role in path:
                new.append(Line(a, b))
                new_tags.append(frozenset({f"{name}:{role}"}))
            new.append(Line(p(hw, 0), seg.b))
            new_tags.append(mouth)
            segs = contour.segs[:i] + new + contour.segs[i + 1 :]
            tags = contour.tags[:i] + new_tags + contour.tags[i + 1 :]
            return Contour(segs, tags=tags)
    raise AssertionError(f"no body edge found for the captive nut on the {edge} edge")
