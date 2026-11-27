"""The test coupon (SPEC §7.7): a comb of slots from t − 0.10 to t + 0.40, a test strip, and for routers a strip of
mortises with corner allowances 0–0.4 and one blind housing. Widths are exact; reliefs and kerf as for any design."""

from __future__ import annotations

from dataclasses import replace

from slotfit.corners import CornerSettings, plan_part, relieve
from slotfit.font import text_segments
from slotfit.geom import Contour, Line, Pt, Segment
from slotfit.kerf import apply_kerf
from slotfit.model import Drawing, Feature, Part, PassThrough, Problem, Roles
from slotfit.settings import Machine

GAP = 5.0  # [mm] between parts
COMB_HEIGHT = 40.0
SLOT_DEPTH = 15.0
CLEARANCES = [round(-0.10 + 0.05 * i, 2) for i in range(11)]
LABEL = 3.0  # [mm] cap height
STRIP = (20.0, 80.0)
MORTISE_LENGTH = 20.0
MORTISE_PITCH = 30.0
ALLOWANCES = (0.0, 0.1, 0.2, 0.3, 0.4)
MORTISE_EXTRA = 0.10


def _closed(pts: list[Pt], kind: str = "through", depth: float = 0.0) -> Contour:
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return Contour(segs, kind=kind, depth=depth)  # type: ignore[arg-type]


def _comb(t: float, x0: float) -> tuple[Part, list[Feature], list[Segment], float]:
    pitch = max(12.0, 3 * t)
    length = 12 * pitch
    top, bottom = COMB_HEIGHT, COMB_HEIGHT - SLOT_DEPTH
    pts: list[Pt] = [(x0, 0.0), (x0 + length, 0.0), (x0 + length, top)]
    slots = []
    for i in reversed(range(11)):  # walking left along the top edge
        cx, w = x0 + pitch * (i + 1), t + CLEARANCES[i]
        pts += [(cx + w / 2, top), (cx + w / 2, bottom), (cx - w / 2, bottom), (cx - w / 2, top)]
        slots.append(i)
    pts.append((x0, top))
    outline = _closed(pts)
    feats = []
    for n in range(len(slots)):
        k = 3 + 4 * n  # this slot's first wall
        feats.append(
            Feature(
                id=f"P1.slot.{11 - n}",
                kind="slot",
                source="template",
                part="P1",
                roles=Roles(walls=[k, k + 2], bottom=[k + 1], mouth=[k - 1, k + 3]),
            )
        )
    labels: list[Segment] = []
    for i, c in enumerate(CLEARANCES):
        labels += text_segments(f"{c:+.2f}", (x0 + pitch * (i + 1), bottom - 2.0), LABEL, "top-centre")
    return Part("P1", [outline]), feats, labels, length


def _router_strip(t: float, x0: float, label: str) -> tuple[Part, list[Feature], list[Segment], dict[str, float]]:
    w = t + MORTISE_EXTRA
    length = MORTISE_PITCH * (len(ALLOWANCES) + 2)
    contours = [_closed([(x0, 0.0), (x0 + length, 0.0), (x0 + length, COMB_HEIGHT), (x0, COMB_HEIGHT)])]
    feats: list[Feature] = []
    allowance: dict[str, float] = {}
    labels: list[Segment] = []
    y0, y1 = 12.0, 12.0 + MORTISE_LENGTH
    for i in range(len(ALLOWANCES) + 1):
        cx = x0 + MORTISE_PITCH * (i + 1)
        blind = i == len(ALLOWANCES)
        # clockwise: up the right wall, along the top end, down the left wall, along the bottom end
        pts = [(cx + w / 2, y0), (cx - w / 2, y0), (cx - w / 2, y1), (cx + w / 2, y1)]
        contours.append(_closed(pts, "pocket" if blind else "through", t / 2 if blind else 0.0))
        fid = f"{label}.{'housing' if blind else 'mortise'}.{1 if blind else i + 1}"
        feats.append(
            Feature(
                id=fid,
                kind="housing" if blind else "mortise",
                source="template",
                part=label,
                contour=len(contours) - 1,
                depth=t / 2 if blind else 0.0,
                roles=Roles(walls=[1, 3], connectors=[0, 2]),
            )
        )
        if not blind:
            allowance[fid] = ALLOWANCES[i]
        text = "BLIND" if blind else f"U{ALLOWANCES[i]:g}"
        labels += text_segments(text, (cx, y0 - 3.0), LABEL, "top-centre")
    return Part(label, contours), feats, labels, allowance


def coupon(t: float, machine: Machine) -> tuple[Drawing, list[Problem]]:
    """The coupon for sheet thickness t on this machine, with its relief warnings."""
    comb, feats, labels, length = _comb(t, 0.0)
    sx, sy = STRIP
    x = length + GAP
    strip = Part("P2", [_closed([(x, 0.0), (x + sx, 0.0), (x + sx, sy), (x, sy)])])
    parts: list[tuple[Part, list[Feature], dict[str, float]]] = [(comb, feats, {}), (strip, [], {})]
    if machine.process == "router":
        part, mortises, more, allowance = _router_strip(t, x + sx + GAP, "P3")
        parts.append((part, mortises, allowance))
        labels += more
    cs = CornerSettings.of(machine, False, 0.001)
    kerf = machine.kerf if machine.process == "laser" else 0.0
    out: list[Part] = []
    problems: list[Problem] = []
    for part, pf, allowance in parts:
        plans, found = plan_part(part, pf, cs, {}, {})
        plans = [replace(p, u=allowance.get(p.feature, p.u)) for p in plans]
        relieved = relieve(part, plans, cs, {})
        final, _, _ = apply_kerf(relieved.part, kerf)
        out.append(final)
        problems += found + relieved.problems
    engrave = [PassThrough(kind="engrave", layer="ENGRAVE", segs=labels)]
    return Drawing(parts=out, passthrough=engrave), problems
