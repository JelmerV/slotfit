"""Test-side writers: a template's parts as DXF, SVG, PDF and LightBurn files, written independently of slotfit's
own exporters (SPEC §13 Formats)."""

from __future__ import annotations

import io
import math

import ezdxf

from slotfit.geom import Arc, Line, Segment
from slotfit.model import Drawing


def _closed_runs(d: Drawing) -> list[tuple[str, int, list[Segment]]]:
    return [(p.label, i, c.segs) for p in d.parts for i, c in enumerate(p.contours)]


def dxf_bytes(d: Drawing, units: int = 4, scale: float = 1.0) -> bytes:
    """Outlines as LINE/ARC entities, holes as LWPOLYLINEs with bulges, full circles as CIRCLE, a layer per part."""
    ezdxf.options.write_fixed_meta_data_for_testing = True
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = units
    msp = doc.modelspace()

    def p(pt: tuple[float, float]) -> tuple[float, float]:
        return (pt[0] / scale, pt[1] / scale)

    for label, index, segs in _closed_runs(d):
        layer = f"PART_{label}"
        if layer not in doc.layers:
            doc.layers.add(layer)
        if len(segs) == 2 and all(isinstance(s, Arc) for s in segs) and segs[0].c == segs[1].c:  # type: ignore[union-attr]
            arc = segs[0]
            assert isinstance(arc, Arc)
            msp.add_circle(p(arc.c), arc.radius / scale, dxfattribs={"layer": layer})
        elif index == 0:
            for s in segs:
                if isinstance(s, Line):
                    msp.add_line(p(s.a), p(s.b), dxfattribs={"layer": layer})
                else:
                    a0, a1 = math.degrees(s.start_angle), math.degrees(s.end_angle)
                    if not s.ccw:
                        a0, a1 = a1, a0
                    msp.add_arc(p(s.c), s.radius / scale, a0, a1, dxfattribs={"layer": layer})
        else:
            pts = [(*p(s.a), math.tan(s.sweep / 4) if isinstance(s, Arc) else 0.0) for s in segs]
            msp.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": layer})
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


def _n(v: float) -> str:
    return f"{v:.6f}".rstrip("0").rstrip(".")


def svg_bytes(d: Drawing, unit: str = "mm", dpi: float = 96.0, nested: bool = True) -> bytes:
    """Parts as SVG elements of several kinds (rect, polygon, relative paths, circles) inside nested transforms.

    ``unit="mm"``: width/height in mm against a viewBox in mm; ``unit="px"``: no units, numbers in px at ``dpi``.
    """
    from slotfit.geom import seg_bbox

    segs_all = [s for p in d.parts for c in p.contours for s in c.segs]
    x0, y0, x1, y1 = seg_bbox(segs_all)
    k = 1.0 if unit == "mm" else dpi / 25.4
    w, h = (x1 - x0) * k, (y1 - y0) * k

    def pt(p: tuple[float, float], dx: float = 0.0, dy: float = 0.0) -> tuple[float, float]:
        return ((p[0] - x0) * k - dx, (y1 - p[1]) * k - dy)

    size = f'width="{_n(w)}mm" height="{_n(h)}mm"' if unit == "mm" else f'width="{_n(w)}" height="{_n(h)}"'
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" {size} '
        f'viewBox="0 0 {_n(w)} {_n(h)}">',
        '<g inkscape:groupmode="layer" inkscape:label="Cut" style="stroke:#ff0000;fill:none;stroke-width:0.1">',
    ]
    for n, part in enumerate(d.parts):
        px0, _, _, py1 = part.bbox()
        ox, oy = pt((px0, py1))
        # each part in its own group translated to its top-left corner, with a second nested scale(2) · scale(0.5)
        if nested:
            out.append(
                f'<g id="part{n}" transform="translate({_n(ox)},{_n(oy)})"><g transform="scale(2)"><g transform="scale(0.5)">'
            )
        else:
            out.append(f'<g id="part{n}">')
        dx, dy = (ox, oy) if nested else (0.0, 0.0)
        for i, c in enumerate(part.contours):
            segs = c.segs
            if len(segs) == 2 and all(isinstance(s, Arc) for s in segs):
                arc = segs[0]
                assert isinstance(arc, Arc)
                cx, cy = pt(arc.c, dx, dy)
                out.append(f'<circle cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(arc.radius * k)}"/>')
            elif len(segs) == 4 and all(isinstance(s, Line) for s in segs) and _is_axis_rect(segs):
                bx0, by0, bx1, by1 = seg_bbox(segs)
                ax, ay = pt((bx0, by1), dx, dy)
                out.append(f'<rect x="{_n(ax)}" y="{_n(ay)}" width="{_n((bx1 - bx0) * k)}" height="{_n((by1 - by0) * k)}"/>')
            elif i == 0 and all(isinstance(s, Line) for s in segs) and n % 2 == 0:
                pts = " ".join(f"{_n(a)},{_n(b)}" for a, b in (pt(s.a, dx, dy) for s in segs))
                out.append(f'<polygon points="{pts}"/>')
            else:
                cmds = []
                cur = pt(segs[0].a, dx, dy)
                cmds.append(f"M {_n(cur[0])} {_n(cur[1])}")
                for j, s in enumerate(segs):
                    if j == len(segs) - 1 and isinstance(s, Line):
                        break  # the closing line is implied by z
                    nxt = pt(s.b, dx, dy)
                    rel = (nxt[0] - cur[0], nxt[1] - cur[1])
                    if isinstance(s, Arc):
                        r = s.radius * k
                        large = 1 if abs(s.sweep) > math.pi else 0
                        sweep = 0 if s.ccw else 1
                        cmds.append(f"a {_n(r)} {_n(r)} 0 {large} {sweep} {_n(rel[0])} {_n(rel[1])}")
                    else:
                        cmds.append(f"l {_n(rel[0])} {_n(rel[1])}")
                    cur = nxt
                cmds.append("z")
                out.append(f'<path d="{" ".join(cmds)}"/>')
        out.append("</g></g></g>" if nested else "</g>")
    out += ["</g>", "</svg>"]
    return ("\n".join(out) + "\n").encode()


def _is_axis_rect(segs: list[Segment]) -> bool:
    return all(abs(s.a[0] - s.b[0]) < 1e-12 or abs(s.a[1] - s.b[1]) < 1e-12 for s in segs)
