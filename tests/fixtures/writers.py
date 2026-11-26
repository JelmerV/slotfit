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
