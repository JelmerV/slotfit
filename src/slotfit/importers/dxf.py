"""DXF import (SPEC §4.1.1): model space only; blocks exploded with their transforms; units from $INSUNITS."""

from __future__ import annotations

import io
import itertools
import math
from typing import Any

from ezdxf import recover
from ezdxf.colors import aci2rgb
from ezdxf.lldxf.const import DXFStructureError

from slotfit.geom import Arc, Line, Pt, Segment, arc_from_bulge, same_point
from slotfit.importers.base import ImportFailure, ImportOptions, RawDrawing, RawSegment
from slotfit.model import PassThrough

INSUNITS_MM: dict[int, tuple[str, float]] = {
    0: ("mm", 1.0),
    1: ("in", 25.4),
    2: ("ft", 304.8),
    4: ("mm", 1.0),
    5: ("cm", 10.0),
    6: ("m", 1000.0),
}
INSUNITS_NAMES = {
    3: "miles", 7: "kilometres", 8: "microinches", 9: "mils", 10: "yards", 11: "angstroms", 12: "nanometres",
    13: "microns", 14: "decimetres", 15: "decametres", 16: "hectometres", 17: "gigametres", 18: "astronomical units",
    19: "light years", 20: "parsecs", 21: "US survey feet", 22: "US survey inches", 23: "US survey yards",
    24: "US survey miles",
}  # fmt: skip
CUT_TYPES = {"LINE", "ARC", "CIRCLE", "LWPOLYLINE", "POLYLINE", "SPLINE", "ELLIPSE"}
PASS_TYPES = {"TEXT", "MTEXT", "DIMENSION", "HATCH", "LEADER", "IMAGE", "MULTILEADER", "ATTRIB"}
IGNORED_TYPES = {"POINT", "VIEWPORT", "ATTDEF"}
XREF_FLAGS = 4 | 8  # block flags: external reference, overlay
MAX_INSERT_DEPTH = 16


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


class DxfImporter:
    key = "dxf"
    label = "DXF"
    suffixes = (".dxf",)

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        return True, "built in"

    def accepts(self, data: bytes) -> bool:
        return True

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing:
        try:
            doc, _auditor = recover.read(io.BytesIO(data))
        except (DXFStructureError, OSError, UnicodeDecodeError, ValueError) as exc:
            raise ImportFailure(f"{name}: not a readable DXF file ({exc})") from exc
        raw = RawDrawing(format="dxf")
        code = int(doc.header.get("$INSUNITS", 0) or 0)
        if code in INSUNITS_NAMES:
            raise ImportFailure(f"{name}: $INSUNITS: unsupported unit {INSUNITS_NAMES[code]} ({code})")
        if code not in INSUNITS_MM:
            raise ImportFailure(f"{name}: $INSUNITS: unknown unit code {code}")
        unit, scale = INSUNITS_MM[code]
        raw.units = unit if unit in ("mm", "cm", "in") else "explicit"
        raw.unitless = code == 0
        reader = _Reader(doc, raw, scale, options.curve_tolerance / scale)
        for entity in doc.modelspace():
            reader.entity(entity, depth=0)
        paper = sum(1 for layout in doc.layouts if layout.name != "Model" for _ in layout)
        if paper:
            raw.warnings.append(f"{paper} paper-space entities ignored; only model space is read")
        return raw


class _Reader:
    def __init__(self, doc: Any, raw: RawDrawing, scale: float, tolerance: float) -> None:
        self.doc = doc
        self.raw = raw
        self.k = scale
        self.tol = tolerance

    def p(self, v: Any) -> Pt:
        return (float(v[0]) * self.k, float(v[1]) * self.k)

    def colour(self, e: Any) -> tuple[str, int]:
        layer = e.dxf.get("layer", "0")
        aci = int(e.dxf.get("color", 256))
        if e.dxf.hasattr("true_color"):
            r, g, b = (e.dxf.true_color >> 16) & 255, (e.dxf.true_color >> 8) & 255, e.dxf.true_color & 255
            return _hex((r, g, b)), aci
        if aci in (0, 256):
            try:
                lay = self.doc.layers.get(layer)
            except Exception:
                return "", -1
            if lay.dxf.hasattr("true_color"):
                tc = lay.dxf.true_color
                return _hex(((tc >> 16) & 255, (tc >> 8) & 255, tc & 255)), abs(int(lay.dxf.color))
            aci = abs(int(lay.dxf.color))
        if 1 <= aci <= 255:
            return _hex(aci2rgb(aci)), aci
        return "", aci

    def add(self, e: Any, seg: Segment, curve: bool = False) -> None:
        if same_point(seg.a, seg.b, 0.0) and isinstance(seg, Line):
            self.raw.count("zero-length lines read")
        colour, aci = self.colour(e)
        handle = e.dxf.get("handle", "")
        self.raw.segments.append(
            RawSegment(
                seg,
                layer=e.dxf.get("layer", "0"),
                colour=colour,
                aci=aci,
                entity=f"{e.dxftype()} {handle}".strip(),
                curve=curve,
            )
        )

    def entity(self, e: Any, depth: int) -> None:
        t = e.dxftype()
        if t == "INSERT":
            self.insert(e, depth)
        elif t in CUT_TYPES:
            self.cut(e)
        elif t in PASS_TYPES:
            self.passthrough(e)
        elif t in IGNORED_TYPES:
            pass
        else:
            self.raw.count(f"{t} entities ignored")

    def insert(self, e: Any, depth: int) -> None:
        block = self.doc.blocks.get(e.dxf.name)
        if block is None:
            self.raw.count("missing blocks ignored")
            return
        if block.block is not None and int(block.block.dxf.get("flags", 0)) & XREF_FLAGS:
            self.raw.count("external references ignored")
            return
        if depth > MAX_INSERT_DEPTH:
            self.raw.warnings.append(f"blocks nested deeper than {MAX_INSERT_DEPTH} levels ignored")
            return
        try:
            children = list(e.virtual_entities())
        except Exception as exc:
            self.raw.warnings.append(f"block {e.dxf.name!r} could not be exploded: {exc}")
            return
        for child in children:
            if child.dxf.get("layer", "0") == "0":
                child.dxf.layer = e.dxf.get("layer", "0")
            self.entity(child, depth + 1)

    def cut(self, e: Any) -> None:
        t = e.dxftype()
        if t == "LINE":
            self.add(e, Line(self.p(e.dxf.start), self.p(e.dxf.end)))
        elif t in ("ARC", "CIRCLE"):
            self.arc(e)
        elif t == "LWPOLYLINE":
            ocs = e.ocs()
            elev = float(e.dxf.get("elevation", 0.0))
            flip = ocs.uz.z < 0
            pts = [(ocs.to_wcs((x, y, elev)), float(b)) for x, y, b in e.get_points("xyb")]
            self.polyline(e, [(self.p(v), -b if flip else b) for v, b in pts], bool(e.closed))
        elif t == "POLYLINE":
            if e.is_2d_polyline:
                ocs = e.ocs()
                flip = ocs.uz.z < 0
                verts = [(self.p(ocs.to_wcs(v.dxf.location)), float(v.dxf.get("bulge", 0.0))) for v in e.vertices]
                self.polyline(e, [(p, -b if flip else b) for p, b in verts], bool(e.is_closed))
            elif e.is_3d_polyline:
                pts = [self.p(v.dxf.location) for v in e.vertices]
                self.polyline(e, [(p, 0.0) for p in pts], bool(e.is_closed))
            else:
                self.raw.count("polyface and mesh entities ignored")
        elif t in ("SPLINE", "ELLIPSE"):
            try:
                pts = [self.p(v) for v in e.flattening(self.tol)]
            except Exception as exc:
                self.raw.warnings.append(f"{t} {e.dxf.get('handle', '')} could not be flattened: {exc}")
                return
            for a, b in itertools.pairwise(pts):
                if not same_point(a, b, 0.0):
                    self.add(e, Line(a, b), curve=True)
            if t == "ELLIPSE" and _is_closed_ellipse(e) and pts and not same_point(pts[0], pts[-1], 1e-9):
                self.add(e, Line(pts[-1], pts[0]), curve=True)

    def arc(self, e: Any) -> None:
        ocs = e.ocs()
        centre = self.p(ocs.to_wcs(e.dxf.center))
        r = float(e.dxf.radius) * self.k
        ccw = ocs.uz.z >= 0
        if e.dxftype() == "CIRCLE":
            left = (centre[0] - r, centre[1])
            right = (centre[0] + r, centre[1])
            self.add(e, Arc(left, right, centre, True))
            self.add(e, Arc(right, left, centre, True))
            return
        a = self.p(e.start_point)
        b = self.p(e.end_point)
        if not ccw:
            self.add(e, Arc(a, b, centre, False))
        else:
            self.add(e, Arc(a, b, centre, True))

    def polyline(self, e: Any, verts: list[tuple[Pt, float]], closed: bool) -> None:
        n = len(verts)
        if n < 2:
            return
        last = n if closed else n - 1
        for i in range(last):
            p1, bulge = verts[i]
            p2 = verts[(i + 1) % n][0]
            if same_point(p1, p2, 0.0):
                continue
            self.add(e, arc_from_bulge(p1, p2, bulge))

    def passthrough(self, e: Any) -> None:
        t = e.dxftype()
        layer = e.dxf.get("layer", "0")
        colour, _ = self.colour(e)
        if t in ("TEXT", "ATTRIB"):
            ins = self.p(e.dxf.insert)
            self.raw.passthrough.append(
                PassThrough(
                    kind="text",
                    layer=layer,
                    text=e.dxf.get("text", ""),
                    position=ins,
                    height=float(e.dxf.get("height", 1.0)) * self.k,
                    rotation=float(e.dxf.get("rotation", 0.0)),
                    dxftype=t,
                    color=colour,
                )
            )
        elif t == "MTEXT":
            ins = self.p(e.dxf.insert)
            self.raw.passthrough.append(
                PassThrough(
                    kind="text",
                    layer=layer,
                    text=e.plain_text(),
                    position=ins,
                    height=float(e.dxf.get("char_height", 1.0)) * self.k,
                    rotation=float(e.dxf.get("rotation", 0.0)),
                    dxftype=t,
                    color=colour,
                )
            )
        elif t == "IMAGE":
            try:
                pts = [self.p(v) for v in e.boundary_path_wcs()]
            except Exception:
                pts = [self.p(e.dxf.insert)]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            self.raw.passthrough.append(
                PassThrough(kind="image", layer=layer, box=(min(xs), min(ys), max(xs), max(ys)), dxftype=t)
            )
            self.raw.count("external image files not read")
        else:
            segs: list[Segment] = []
            try:
                from ezdxf import path as ezpath

                paths = list(ezpath.from_hatch(e)) if t == "HATCH" else [ezpath.make_path(v) for v in e.virtual_entities()]
                for pth in paths:
                    pts = [self.p(v) for v in pth.flattening(self.tol * 10)]
                    segs.extend(Line(a, b) for a, b in itertools.pairwise(pts) if not same_point(a, b, 0.0))
            except Exception:
                segs = []
            self.raw.passthrough.append(PassThrough(kind="entity", layer=layer, segs=segs, dxftype=t, color=colour))


def _is_closed_ellipse(e: Any) -> bool:
    start = float(e.dxf.get("start_param", 0.0))
    end = float(e.dxf.get("end_param", math.tau))
    return math.isclose(abs(end - start), math.tau, abs_tol=1e-9)
