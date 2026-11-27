"""SVG output (SPEC §8.1): millimetres, Y flipped back to SVG's down, one Inkscape layer and colour per layer."""

from __future__ import annotations

import math
from xml.sax.saxutils import escape, quoteattr

from slotfit.geom import Arc, Segment, seg_bbox
from slotfit.model import Drawing
from slotfit.settings import CustomLayers

from . import STROKE_WIDTH, Layer, collect_layers

DECIMALS = 4
LARGE_ARC = math.pi


def num(v: float) -> str:
    s = f"{v:.{DECIMALS}f}"
    return "0.0000" if s == "-0.0000" else s


def xml_id(name: str) -> str:
    out = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)
    return out if out and (out[0].isalpha() or out[0] == "_") else f"_{out}"


class Frame:
    """Drawing millimetres (Y up) to SVG user units (mm, Y down), with the drawing's lower-left at the page's."""

    def __init__(self, bbox: tuple[float, float, float, float]) -> None:
        self.x0, self.y0, self.x1, self.y1 = bbox
        self.width = max(self.x1 - self.x0, 0.0)
        self.height = max(self.y1 - self.y0, 0.0)

    def pt(self, p: tuple[float, float]) -> str:
        return f"{num(p[0] - self.x0)} {num(self.y1 - p[1])}"


def path_data(segs: list[Segment], closed: bool, f: Frame) -> str:
    if not segs:
        return ""
    parts = [f"M {f.pt(segs[0].a)}"]
    last = segs[0].a
    for s in segs:
        if abs(s.a[0] - last[0]) > 1e-9 or abs(s.a[1] - last[1]) > 1e-9:  # a gap: a new subpath (engraved strokes)
            parts.append(f"M {f.pt(s.a)}")
        last = s.b
        if isinstance(s, Arc):
            r = num(s.radius)
            large = 1 if abs(s.sweep) > LARGE_ARC + 1e-12 else 0
            sweep = 0 if s.ccw else 1  # counter-clockwise in Y-up is SVG's negative-angle direction once Y points down
            if abs(abs(s.sweep) - 2 * math.pi) < 1e-9:
                mid = s.point_at(0.5)
                parts.append(f"A {r} {r} 0 1 {sweep} {f.pt(mid)}")
            parts.append(f"A {r} {r} 0 {large} {sweep} {f.pt(s.b)}")
        else:
            parts.append(f"L {f.pt(s.b)}")
    if closed:
        parts[-1] = parts[-1]
        parts.append("Z")
    return " ".join(parts)


def _layer_svg(layer: Layer, f: Frame) -> list[str]:
    out = [
        f'  <g inkscape:groupmode="layer" inkscape:label={quoteattr(layer.name)} id={quoteattr(xml_id(layer.name))} '
        f'stroke="{layer.colour}" stroke-width="{STROKE_WIDTH}" fill="none">'
    ]
    for item in layer.items:
        pt = item.passthrough
        if pt is not None and pt.kind == "text":
            x, y = pt.position
            rot = f' transform="rotate({num(-pt.rotation)} {f.pt((x, y))})"' if pt.rotation else ""
            px, py = f.pt((x, y)).split()
            out.append(
                f'    <text x="{px}" y="{py}" font-size="{num(pt.height)}" fill="{layer.colour}" stroke="none"{rot}>'
                f"{escape(pt.text)}</text>"
            )
            continue
        if pt is not None and pt.kind == "image":
            x0, y0, x1, y1 = pt.box
            px, py = f.pt((x0, y1)).split()
            out.append(f'    <rect x="{px}" y="{py}" width="{num(x1 - x0)}" height="{num(y1 - y0)}"/>')
            continue
        if not item.segs:
            continue
        out.append(f'    <path d="{path_data(item.segs, item.closed, f)}"/>')
    out.append("  </g>")
    return out


def drawing_bbox(drawing: Drawing) -> tuple[float, float, float, float]:
    segs: list[Segment] = []
    for p in drawing.parts:
        for c in p.contours:
            segs.extend(c.segs)
    for chain in drawing.loose:
        segs.extend(chain.segs)
    boxes = []
    for pt in drawing.passthrough:
        segs.extend(pt.segs)
        if not pt.segs:
            boxes.append(pt.bbox())
    if not segs and not boxes:
        return (0.0, 0.0, 0.0, 0.0)
    x0, y0, x1, y1 = seg_bbox(segs) if segs else boxes[0]
    for b in boxes:
        x0, y0, x1, y1 = min(x0, b[0]), min(y0, b[1]), max(x1, b[2]), max(y1, b[3])
    return (x0, y0, x1, y1)


class SvgExporter:
    key = "svg"
    label = "SVG"
    suffix = ".svg"

    def write(self, drawing: Drawing, names: CustomLayers) -> bytes:
        f = Frame(drawing_bbox(drawing))
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            f'version="1.1" width="{num(f.width)}mm" height="{num(f.height)}mm" viewBox="0 0 {num(f.width)} {num(f.height)}">',
        ]
        for layer in collect_layers(drawing, names):
            lines.extend(_layer_svg(layer, f))
        lines.append("</svg>")
        return ("\n".join(lines) + "\n").encode("utf-8")
