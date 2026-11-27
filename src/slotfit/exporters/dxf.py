"""DXF output (SPEC §8.1): R2010, closed contours as LWPOLYLINEs with bulges, true arcs, $INSUNITS 4, fixed metadata."""

from __future__ import annotations

import io
import math

import ezdxf
from ezdxf import units
from ezdxf.document import Drawing as Drawing_

from slotfit.geom import Arc, Line, Segment, bulge_of
from slotfit.model import Drawing
from slotfit.settings import CustomLayers

from . import collect_layers

DXF_VERSION = "R2010"
MM = 4  # $INSUNITS millimetres

ezdxf.options.write_fixed_meta_data_for_testing = True  # no timestamps or GUIDs: deterministic files (SPEC §3)


def _rgb(colour: str) -> tuple[int, int, int]:
    return (int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16))


def _aci(colour: str) -> int:
    return {"#ff0000": 1, "#0000ff": 5, "#ff00ff": 6, "#000000": 7, "#ff8000": 30}.get(colour, 3)


def dxf_bytes(doc: Drawing_) -> bytes:
    """Write a document deterministically.

    ezdxf adds the CLASS entries of the entity types in use from a set, so their order would follow Python's hash
    seed; registering them first in sorted order keeps the file byte-identical between runs.
    """
    ezdxf.options.write_fixed_meta_data_for_testing = True
    from ezdxf.sections.classes import REQ_R2004, REQUIRED_CLASSES

    for name in REQUIRED_CLASSES.get(doc.dxfversion, REQ_R2004):
        doc.classes.add_class(name)
    for dxftype in sorted(doc.entitydb.dxf_types_in_use()):
        doc.classes.add_class(dxftype)
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode("utf-8")


def _n(v: float) -> float:
    """A number as written: to 1e-9, so a last-digit difference between platforms' maths libraries (Windows and
    Linux round some sines and tangents differently) does not change the file; + 0.0 turns -0.0 into 0.0."""
    return round(v, 9) + 0.0


def _pt(p: tuple[float, float]) -> tuple[float, float]:
    return (_n(p[0]), _n(p[1]))


def polyline_points(segs: list[Segment]) -> list[tuple[float, float, float]]:
    return [(_n(s.a[0]), _n(s.a[1]), _n(bulge_of(s)) if isinstance(s, Arc) else 0.0) for s in segs]


class DxfExporter:
    key = "dxf"
    label = "DXF"
    suffix = ".dxf"

    def write(self, drawing: Drawing, names: CustomLayers) -> bytes:
        ezdxf.options.write_fixed_meta_data_for_testing = True
        doc = ezdxf.new(DXF_VERSION, setup=False)
        doc.units = units.MM
        doc.header["$INSUNITS"] = MM
        doc.header["$MEASUREMENT"] = 1
        msp = doc.modelspace()
        for layer in collect_layers(drawing, names):
            if layer.name not in doc.layers:
                entry = doc.layers.add(layer.name)
                entry.color = _aci(layer.colour)
                entry.rgb = _rgb(layer.colour)
            attribs = {"layer": layer.name}
            for item in layer.items:
                pt = item.passthrough
                if pt is not None and pt.kind == "text":
                    msp.add_text(
                        pt.text,
                        height=_n(pt.height or 1.0),
                        rotation=_n(pt.rotation),
                        dxfattribs={**attribs, "insert": _pt(pt.position)},
                    )
                    continue
                if pt is not None and pt.kind == "image":
                    x0, y0, x1, y1 = (_n(v) for v in pt.box)
                    msp.add_lwpolyline([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], close=True, dxfattribs=attribs)
                    continue
                if not item.segs:
                    continue
                if item.closed:
                    msp.add_lwpolyline(polyline_points(item.segs), format="xyb", close=True, dxfattribs=attribs)
                else:
                    for s in item.segs:
                        if isinstance(s, Line):
                            msp.add_line(_pt(s.a), _pt(s.b), dxfattribs=attribs)
                        else:
                            a0, a1 = math.degrees(s.start_angle), math.degrees(s.end_angle)
                            if not s.ccw:
                                a0, a1 = a1, a0
                            msp.add_arc(_pt(s.c), _n(s.radius), _n(a0), _n(a1), dxfattribs=attribs)
        return dxf_bytes(doc)
