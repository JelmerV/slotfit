"""The viewer's drawing (SPEC §9.3): a pure function from a result to SVG markup, each feature, corner and problem a
group with a ``data-id``. Used by the GUI, by ``compare.svg`` and by ``inspect``'s ``report.svg``.

Nothing from a file is inserted as markup: text is escaped and images are drawn as their outline box only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from slotfit.geom import Arc, Segment, seg_bbox
from slotfit.model import Drawing, Feature, Problem

COLOURS = {
    "slot": "#2563eb",
    "mortise": "#2563eb",
    "housing": "#2563eb",
    "finger_edge": "#ea580c",
    "tab": "#7c3aed",
    "notch": "#7c3aed",
    "captive_nut": "#0d9488",
    "hole": "#0d9488",
}
DASHES = {
    "slot": "",
    "mortise": "",
    "housing": "4 2",
    "finger_edge": "6 2",
    "tab": "2 2",
    "notch": "2 2",
    "captive_nut": "1 1",
    "hole": "1 1",
}
RELIEF = "#b91c1c"
PROBLEM = "#dc2626"
SKIPPED = "#d97706"
PASS = "#9ca3af"
LOOSE = "#c026d3"
GHOST = "#d1d5db"
OUTLINE = "#1f2937"
MATERIAL = "#f5ead6"
POCKET_GREYS = ("#d4d4d4", "#bdbdbd", "#a3a3a3", "#8c8c8c")
MARGIN = 5.0  # [mm]
DECIMALS = 3


@dataclass
class RenderOptions:
    original: Drawing | None = None  # drawn as a light grey dashed ghost under the result
    features: bool = True
    reliefs: bool = True
    problems: bool = True
    dimensions: bool = False
    selected: str = ""
    corner_ids: dict[str, tuple[float, float]] = field(default_factory=dict)  # corner key -> location
    reliefs_at: list[tuple[str, list[Segment]]] = field(default_factory=list)  # (corner id, relief segments)
    stroke: float = 0.25  # [mm] base stroke width
    legend: bool = True
    feature_drawing: Drawing | None = None  # the contours feature roles index (before reliefs); default: drawing
    tag: bool = False  # tag mode: every edge and concave corner is a clickable group
    dimension_labels: dict[str, str] = field(default_factory=dict)  # feature id -> "3.00 → 4.00 mm"


def _n(v: float) -> str:
    s = f"{v:.{DECIMALS}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


class _Frame:
    def __init__(self, box: tuple[float, float, float, float]) -> None:
        x0, y0, x1, y1 = box
        self.x0, self.y1 = x0 - MARGIN, y1 + MARGIN
        self.w = (x1 - x0) + 2 * MARGIN
        self.h = (y1 - y0) + 2 * MARGIN

    def p(self, pt: tuple[float, float]) -> str:
        return f"{_n(pt[0] - self.x0)} {_n(self.y1 - pt[1])}"


def _path(segs: list[Segment], f: _Frame, closed: bool) -> str:
    if not segs:
        return ""
    out = [f"M {f.p(segs[0].a)}"]
    last = segs[0].a
    for s in segs:
        if abs(s.a[0] - last[0]) > 1e-9 or abs(s.a[1] - last[1]) > 1e-9:
            out.append(f"M {f.p(s.a)}")
        last = s.b
        if isinstance(s, Arc):
            r = _n(s.radius)
            large = 1 if abs(s.sweep) > 3.141592653589793 else 0
            sweep = 0 if s.ccw else 1
            out.append(f"A {r} {r} 0 {large} {sweep} {f.p(s.b)}")
        else:
            out.append(f"L {f.p(s.b)}")
    if closed:
        out.append("Z")
    return " ".join(out)


def to_view(
    drawing: Drawing, original: Drawing | None, box: tuple[float, float, float, float]
) -> tuple[float, float, float, float]:
    """A model-space box (x0, y0, x1, y1) as (x, y, w, h) in the coordinates of ``render``'s SVG."""
    segs = _all_segments(drawing) + (_all_segments(original) if original is not None else [])
    f = _Frame(seg_bbox(segs) if segs else (0.0, 0.0, 100.0, 100.0))
    x0, y0, x1, y1 = box
    return (x0 - f.x0, f.y1 - y1, x1 - x0, y1 - y0)


def _all_segments(d: Drawing) -> list[Segment]:
    segs: list[Segment] = [s for p in d.parts for c in p.contours for s in c.segs]
    segs += [s for chain in d.loose for s in chain.segs]
    segs += [s for pt in d.passthrough for s in pt.segs]
    return segs


def _tag_layer(drawing: Drawing, f: _Frame, stroke: float) -> list[str]:
    """Tag mode (§9.3): each edge a wide transparent hit area, each concave corner a small circle."""
    from slotfit.corners import concave_corners

    out = ['<g class="tag-edges" fill="none" stroke="#2563eb" stroke-opacity="0.08" stroke-width="2">']
    for p in drawing.parts:
        for ci, c in enumerate(p.contours):
            for k, s in enumerate(c.segs):
                out.append(f'<path class="edge" data-id="edge:{escape(p.label)}:{ci}:{k}" d="{_path([s], f, False)}"/>')
    out.append("</g>")
    out.append(f'<g class="tag-corners" fill="#ffffff" stroke="{RELIEF}" stroke-width="{_n(stroke)}">')
    for p in drawing.parts:
        for ci, c in enumerate(p.contours):
            for k in concave_corners(c):
                cx, cy = f.p(c.segs[k].b).split()
                out.append(f'<circle class="corner" data-id="corner:{escape(p.label)}:{ci}:{k}" cx="{cx}" cy="{cy}" r="1"/>')
    out.append("</g>")
    return out


def render(drawing: Drawing, features: list[Feature], problems: list[Problem], options: RenderOptions | None = None) -> str:
    """SVG markup of a drawing with its features highlighted (Y up, mm)."""
    o = options or RenderOptions()
    segs = _all_segments(drawing) + (_all_segments(o.original) if o.original is not None else [])
    box = seg_bbox(segs) if segs else (0.0, 0.0, 100.0, 100.0)
    f = _Frame(box)
    sw = _n(o.stroke)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="slotfit-view" viewBox="0 0 {_n(f.w)} {_n(f.h)}" '
        f'width="{_n(f.w)}mm" height="{_n(f.h)}mm" font-family="sans-serif">',
        f'<rect class="background" x="0" y="0" width="{_n(f.w)}" height="{_n(f.h)}" fill="#ffffff"/>',
    ]
    if o.original is not None:
        out.append(f'<g class="original" fill="none" stroke="{GHOST}" stroke-width="{sw}" stroke-dasharray="1.5 1">')
        for p in o.original.parts:
            for c in p.contours:
                out.append(f'<path d="{_path(c.segs, f, True)}"/>')
        out.append("</g>")
    depths = sorted({c.depth for p in drawing.parts for c in p.contours if c.kind != "through"})
    out.append(f'<g class="parts" stroke="{OUTLINE}" stroke-width="{sw}">')
    for p in drawing.parts:
        d = " ".join(_path(c.segs, f, True) for c in p.contours if c.kind == "through")
        out.append(f'<g class="part" data-id={quoteattr(p.label)}><path d="{d}" fill="{MATERIAL}" fill-rule="evenodd"/>')
        for c in p.contours:
            if c.kind != "through":
                grey = POCKET_GREYS[depths.index(c.depth) % len(POCKET_GREYS)]
                out.append(f'<path class="pocket" d="{_path(c.segs, f, True)}" fill="{grey}" stroke-dasharray="2 1"/>')
        x0, _, _, y1 = p.bbox()
        out.append(
            f'<text x="{_n(x0 - f.x0)}" y="{_n(f.y1 - y1 - 1)}" font-size="3" fill="{OUTLINE}" stroke="none">'
            f"{escape(p.label)}</text></g>"
        )
    out.append("</g>")
    if drawing.passthrough:
        out.append(f'<g class="passthrough" fill="none" stroke="{PASS}" stroke-width="{sw}">')
        for pt in drawing.passthrough:
            if pt.kind == "text":
                x, y = pt.position
                out.append(
                    f'<text x="{_n(x - f.x0)}" y="{_n(f.y1 - y)}" font-size="{_n(max(pt.height, 0.5))}" fill="{PASS}" '
                    f'stroke="none">{escape(pt.text)}</text>'
                )
            elif pt.kind == "image":
                x0, y0, x1, y1 = pt.box
                out.append(
                    f'<rect x="{_n(x0 - f.x0)}" y="{_n(f.y1 - y1)}" width="{_n(x1 - x0)}" height="{_n(y1 - y0)}" '
                    'stroke-dasharray="1 1"/>'
                )
            elif pt.segs:
                out.append(f'<path d="{_path(pt.segs, f, False)}"/>')
        out.append("</g>")
    if drawing.loose:
        out.append(f'<g class="loose" fill="none" stroke="{LOOSE}" stroke-width="{sw}">')
        for chain in drawing.loose:
            out.append(f'<path d="{_path(chain.segs, f, False)}"/>')
            for end in (chain.segs[0].a, chain.segs[-1].b):
                ex, ey = f.p(end).split()
                out.append(f'<circle cx="{ex}" cy="{ey}" r="0.8" fill="{LOOSE}"/>')
        out.append("</g>")
    if o.features:
        parts = {p.label: p for p in (o.feature_drawing or drawing).parts}
        out.append('<g class="features" fill="none">')
        for feat in features:
            part = parts.get(feat.part)
            if part is None or feat.contour >= len(part.contours):
                continue
            c = part.contours[feat.contour]
            idx = [k for k in feat.roles.own() if k < len(c.segs)]
            colour = COLOURS.get(feat.kind, "#2563eb") if feat.enabled and feat.status == "ok" else SKIPPED
            dash = DASHES.get(feat.kind, "")
            width = _n(o.stroke * (4 if feat.id == o.selected else 2.5))
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            paths = " ".join(_path([c.segs[k]], f, False) for k in idx)
            out.append(
                f'<g class="feature {escape(feat.kind)}" data-id={quoteattr(feat.id)} data-kind={quoteattr(feat.kind)} '
                f'stroke="{colour}" stroke-width="{width}"{dash_attr}><path d="{paths}"/></g>'
            )
        out.append("</g>")
        if o.selected and o.selected in o.dimension_labels:
            chosen = next((x for x in features if x.id == o.selected), None)
            part = parts.get(chosen.part) if chosen is not None else None
            if chosen is not None and part is not None and chosen.contour < len(part.contours):
                c = part.contours[chosen.contour]
                own = [c.segs[k] for k in chosen.roles.own() if k < len(c.segs)]
                if own:
                    x0, y0, x1, y1 = seg_bbox(own)
                    tx, ty = f.p((x1 + 1.5, (y0 + y1) / 2)).split()
                    out.append(
                        f'<text class="dimension" x="{tx}" y="{ty}" font-size="3.5" fill="{OUTLINE}" stroke="#ffffff" '
                        f'stroke-width="0.6" paint-order="stroke">{escape(o.dimension_labels[o.selected])}</text>'
                    )
    if o.tag:
        out += _tag_layer(o.feature_drawing or drawing, f, o.stroke)
    if o.reliefs and o.reliefs_at:
        out.append(f'<g class="reliefs" fill="none" stroke="{RELIEF}" stroke-width="{_n(o.stroke * 2)}">')
        for cid, rsegs in o.reliefs_at:
            out.append(f'<path class="relief" data-id={quoteattr(cid)} d="{_path(rsegs, f, False)}"/>')
        out.append("</g>")
    if o.problems:
        out.append(f'<g class="problems" fill="none" stroke="{PROBLEM}" stroke-width="{_n(o.stroke * 3)}">')
        for i, pr in enumerate(problems):
            if pr.location is None:
                continue
            px, py = f.p(pr.location).split()
            pid = f"problem.{i + 1}"
            out.append(f'<circle class="problem {pr.severity}" data-id="{pid}" cx="{px}" cy="{py}" r="3"/>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"
