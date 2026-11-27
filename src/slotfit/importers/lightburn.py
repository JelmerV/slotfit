"""LightBurn import (SPEC §4.1.4): Rect, Ellipse, Path and Group shapes with their XForm; layers C00, C01, …"""

from __future__ import annotations

import itertools
import math
import re
from typing import Any
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from slotfit.geom import Arc, Line, Segment, same_point, transform_segment
from slotfit.importers.base import ImportFailure, ImportOptions, KindHint, RawDrawing, RawSegment
from slotfit.importers.curves import flatten_cubic

# LightBurn's default layer palette, C00 … C29
PALETTE = (
    "#000000", "#0000ff", "#ff0000", "#00e000", "#d0d000", "#ff8000", "#00e0e0", "#ff00ff", "#b4b4b4", "#0000a0",
    "#a00000", "#00a000", "#a0a000", "#c08000", "#00a0ff", "#a000a0", "#808080", "#7d87b9", "#bb7784", "#4a6fe3",
    "#d33f6a", "#8cd78c", "#f0b98d", "#f6c4e1", "#fa9ed4", "#500a78", "#b45a00", "#004754", "#86fa88", "#ffdb66",
)  # fmt: skip
ENGRAVE_TYPES = {"scan", "image", "offset fill", "offset", "fill"}
ENTITY_MESSAGE = "this LightBurn file declares XML entities; save it again from LightBurn"
VERT_RE = re.compile(r"V([-+0-9.eE]+)\s+([-+0-9.eE]+)((?:c[01][xy][-+0-9.eE]+)*)")
CTRL_RE = re.compile(r"c([01])([xy])([-+0-9.eE]+)")
PRIM_RE = re.compile(r"([LB])(\d+)\s+(\d+)")
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _matrix(el: Element) -> tuple[float, ...]:
    x = el.find("XForm")
    if x is None or not (x.text or "").strip():
        return IDENTITY
    vals = [float(v) for v in x.text.split()]  # type: ignore[union-attr]
    return tuple(vals) if len(vals) == 6 else IDENTITY


def _compose(outer: tuple[float, ...], inner: tuple[float, ...]) -> tuple[float, ...]:
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


class LightBurnImporter:
    key = "lightburn"
    label = "LightBurn"
    suffixes = (".lbrn", ".lbrn2")

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        return True, "built in"

    def accepts(self, data: bytes) -> bool:
        return True

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing:
        try:
            root = fromstring(data, forbid_dtd=False, forbid_entities=True, forbid_external=True)
        except DefusedXmlException as exc:
            raise ImportFailure(f"{name}: {ENTITY_MESSAGE}") from exc
        except Exception as exc:
            raise ImportFailure(f"{name}: not a readable LightBurn file ({exc})") from exc
        if root.tag != "LightBurnProject":
            raise ImportFailure(f"{name}: not a LightBurn project (root element <{root.tag}>)")
        raw = RawDrawing(format="lightburn", units="mm")
        modes: dict[int, str] = {}
        names: dict[int, str] = {}
        for cs in root.iter("CutSetting"):
            idx_el = cs.find("index")
            idx = int(float(idx_el.get("Value", "0"))) if idx_el is not None else 0
            modes[idx] = (cs.get("type") or "Cut").lower()
            name_el = cs.find("name")
            names[idx] = name_el.get("Value", f"C{idx:02d}") if name_el is not None else f"C{idx:02d}"
        reader = _Reader(raw, modes, options.curve_tolerance)
        for shape in root.findall("Shape"):
            reader.shape(shape, IDENTITY)
        return raw


class _Reader:
    def __init__(self, raw: RawDrawing, modes: dict[int, str], tol: float) -> None:
        self.raw = raw
        self.modes = modes
        self.tol = tol

    def emit(self, segs: list[tuple[Segment, bool]], cut_index: int, m: tuple[float, ...]) -> None:
        layer = f"C{cut_index:02d}"
        colour = PALETTE[cut_index % len(PALETTE)]
        hint: KindHint = "engrave" if self.modes.get(cut_index, "cut") in ENGRAVE_TYPES else ""
        for s, curve in segs:
            t = transform_segment(s, m)
            if not same_point(t.a, t.b, 0.0) or isinstance(t, Arc):
                self.raw.segments.append(RawSegment(t, layer=layer, colour=colour, entity="Shape", kind_hint=hint, curve=curve))

    def shape(self, el: Element, parent: tuple[float, ...]) -> None:
        kind = el.get("Type", "")
        m = _compose(parent, _matrix(el))
        idx = int(float(el.get("CutIndex", "0") or 0))
        if kind == "Group":
            children = el.find("Children")
            for child in children.findall("Shape") if children is not None else []:
                self.shape(child, m)
        elif kind == "Rect":
            self.emit(self.rect(float(el.get("W", "0")), float(el.get("H", "0")), float(el.get("Cr", "0") or 0)), idx, m)
        elif kind == "Ellipse":
            self.emit(self.ellipse(float(el.get("Rx", "0")), float(el.get("Ry", "0"))), idx, m)
        elif kind == "Path":
            self.emit(self.path(el), idx, m)
        elif kind == "Text":
            self.raw.count("text shapes not imported")
        else:
            self.raw.count(f"{kind or 'unknown'} shapes ignored")

    @staticmethod
    def rect(w: float, h: float, cr: float) -> list[tuple[Segment, bool]]:
        x0, y0, x1, y1 = -w / 2, -h / 2, w / 2, h / 2
        r = max(0.0, min(cr, w / 2, h / 2))
        if r <= 0:
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            return [(Line(pts[k], pts[(k + 1) % 4]), False) for k in range(4)]
        out: list[tuple[Segment, bool]] = [
            (Line((x0 + r, y0), (x1 - r, y0)), False),
            (Arc((x1 - r, y0), (x1, y0 + r), (x1 - r, y0 + r), True), False),
            (Line((x1, y0 + r), (x1, y1 - r)), False),
            (Arc((x1, y1 - r), (x1 - r, y1), (x1 - r, y1 - r), True), False),
            (Line((x1 - r, y1), (x0 + r, y1)), False),
            (Arc((x0 + r, y1), (x0, y1 - r), (x0 + r, y1 - r), True), False),
            (Line((x0, y1 - r), (x0, y0 + r)), False),
            (Arc((x0, y0 + r), (x0 + r, y0), (x0 + r, y0 + r), True), False),
        ]
        return [(s, c) for s, c in out if s.length > 0]

    def ellipse(self, rx: float, ry: float) -> list[tuple[Segment, bool]]:
        if abs(rx - ry) <= 1e-9 * max(rx, ry, 1.0):
            return [
                ((Arc((-rx, 0.0), (rx, 0.0), (0.0, 0.0), True)), False),
                ((Arc((rx, 0.0), (-rx, 0.0), (0.0, 0.0), True)), False),
            ]
        n = max(16, int(2 * math.pi * max(rx, ry) / max(math.sqrt(8 * self.tol * min(rx, ry)), 1e-3)))
        pts = [(rx * math.cos(2 * math.pi * k / n), ry * math.sin(2 * math.pi * k / n)) for k in range(n)]
        return [(Line(pts[k], pts[(k + 1) % n]), True) for k in range(n)]

    def path(self, el: Element) -> list[tuple[Segment, bool]]:
        verts: list[dict[str, Any]] = []
        vl = el.find("VertList")
        if vl is not None and (vl.text or "").strip():
            for m in VERT_RE.finditer(vl.text or ""):
                v: dict[str, Any] = {"p": (float(m.group(1)), float(m.group(2)))}
                for c in CTRL_RE.finditer(m.group(3)):
                    v[f"c{c.group(1)}{c.group(2)}"] = float(c.group(3))
                verts.append(v)
        elif vl is not None:
            for ve in vl.findall("V"):
                v = {"p": (float(ve.get("vx", "0")), float(ve.get("vy", "0")))}
                for key in ("c0x", "c0y", "c1x", "c1y"):
                    if ve.get(key) is not None:
                        v[key] = float(ve.get(key, "0"))
                verts.append(v)
        prims: list[tuple[str, int, int]] = []
        pl = el.find("PrimList")
        if pl is not None and (pl.text or "").strip():
            prims = [(m.group(1), int(m.group(2)), int(m.group(3))) for m in PRIM_RE.finditer(pl.text or "")]
        elif pl is not None:
            prims = [((pe.get("T") or "L")[0], int(pe.get("p0", "0")), int(pe.get("p1", "0"))) for pe in pl.findall("P")]
        if not prims and len(verts) > 1:  # no primitive list: a closed polyline through the vertices
            prims = [("L", k, (k + 1) % len(verts)) for k in range(len(verts))]
        out: list[tuple[Segment, bool]] = []
        for kind, i, j in prims:
            if i >= len(verts) or j >= len(verts):
                continue
            a, b = verts[i]["p"], verts[j]["p"]
            if kind == "B":
                c0 = (verts[i].get("c0x", a[0]), verts[i].get("c0y", a[1]))
                c1 = (verts[j].get("c1x", b[0]), verts[j].get("c1y", b[1]))
                flat = flatten_cubic(a, c0, c1, b, self.tol)
                out.extend((Line(u, w), True) for u, w in itertools.pairwise(flat) if not same_point(u, w, 0.0))
            elif not same_point(a, b, 0.0):
                out.append((Line(a, b), False))
        return out
