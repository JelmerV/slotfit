"""SVG import (SPEC §4.1.2): svgelements on the cleaned tree; mm from width/height, else px at 96 per inch."""

from __future__ import annotations

import io
import itertools
import math
from typing import Any

import svgelements as se

from slotfit.geom import Arc, Line, Pt, Segment, same_point
from slotfit.importers.base import ImportFailure, ImportOptions, KindHint, RawDrawing, RawSegment
from slotfit.importers.svgclean import HIDDEN_ATTR, LAYER_ATTR, clean
from slotfit.model import PassThrough

PPI = 96.0
CIRCULAR = 1e-9  # relative rx/ry difference below which an elliptical arc is circular
MAX_BEZIER_DEPTH = 18


def _hex(colour: Any) -> str:
    if colour is None or getattr(colour, "value", None) is None:
        return ""
    return str(colour.hex)[:7].lower()


class SvgImporter:
    key = "svg"
    label = "SVG"
    suffixes = (".svg", ".svgz")

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        return True, "built in"

    def accepts(self, data: bytes) -> bool:
        return True

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing:
        cleaned = clean(data, name)
        try:
            svg = se.SVG.parse(io.BytesIO(cleaned.data), ppi=PPI)
        except Exception as exc:  # svgelements raises a variety of errors on broken input
            raise ImportFailure(f"{name}: not a readable SVG file ({exc})") from exc
        raw = RawDrawing(format="svg")
        for what, n in sorted(cleaned.counts.items()):
            raw.count(what, n)
        raw.units = "mm" if cleaned.absolute else "px96"
        raw.unitless = not cleaned.absolute
        k = cleaned.mm_per_unit
        reader = _Reader(raw, cleaned.height, k, options.curve_tolerance / k)
        hidden = cleaned.counts.get("hidden elements ignored", 0)
        for e in svg.elements():
            if isinstance(e, se.SVG | se.Group | se.Use):
                continue
            values = getattr(e, "values", {})
            if values.get(HIDDEN_ATTR) == "1":
                continue
            layer = str(values.get(LAYER_ATTR, "") or "")
            if isinstance(e, se.Text):
                reader.text(e, layer)
            elif isinstance(e, se.SVGImage):
                reader.image(e, layer)
            elif isinstance(e, se.Shape):
                reader.shape(e, layer)
        if hidden:
            raw.warnings.append(f"{hidden} hidden elements ignored")
        return raw


class _Reader:
    def __init__(self, raw: RawDrawing, height: float, k: float, tol_units: float) -> None:
        self.raw = raw
        self.h = height
        self.k = k
        self.tol = max(tol_units, 1e-9)

    def p(self, x: float, y: float) -> Pt:
        return (float(x) * self.k, (self.h - float(y)) * self.k)

    def shape(self, e: Any, layer: str) -> None:
        stroke = _hex(e.stroke)
        fill = _hex(e.fill)
        hint: KindHint
        if stroke:
            hint, colour = "", stroke
        elif fill:
            hint, colour = "engrave", fill
        else:
            hint, colour = "", ""
        try:
            path = abs(se.Path(e))
        except Exception:
            self.raw.count("unreadable shapes skipped")
            return
        segs: list[tuple[Segment, bool]] = []
        start: Pt | None = None
        for s in path:
            if isinstance(s, se.Move):
                start = self.p(s.end.x, s.end.y)
                continue
            if s.start is None or s.end is None:
                continue
            a = self.p(s.start.x, s.start.y)
            b = self.p(s.end.x, s.end.y)
            if isinstance(s, se.Close | se.Line):
                if not same_point(a, b, 0.0):
                    segs.append((Line(a, b), False))
            elif isinstance(s, se.Arc):
                segs.extend(self.arc(s, a, b))
            elif isinstance(s, se.CubicBezier | se.QuadraticBezier):
                pts = _flatten_bezier(s, self.tol)
                mm = [self.p(x, y) for x, y in pts]
                mm[0], mm[-1] = a, b
                segs.extend((Line(u, v), True) for u, v in itertools.pairwise(mm) if not same_point(u, v, 0.0))
        _ = start
        for seg, curve in segs:
            self.raw.segments.append(
                RawSegment(
                    seg,
                    layer=layer,
                    colour=colour,
                    entity=f"{type(e).__name__} {e.id or ''}".strip(),
                    kind_hint=hint,
                    curve=curve,
                )
            )

    def arc(self, s: Any, a: Pt, b: Pt) -> list[tuple[Segment, bool]]:
        rx, ry = float(s.rx), float(s.ry)
        if rx > 0 and abs(rx - ry) <= CIRCULAR * max(rx, ry) and s.center is not None:
            c = self.p(s.center.x, s.center.y)
            sweep = float(s.sweep)
            ccw = sweep < 0  # a positive sweep in Y-down turns clockwise once Y points up
            if abs(sweep) >= 2 * math.pi - 1e-12:
                mid = self.p(*s.point(0.5))
                return [(Arc(a, mid, c, ccw), False), (Arc(mid, b, c, ccw), False)]
            return [(Arc(a, b, c, ccw), False)]
        n = max(8, int(abs(float(s.sweep)) / (2 * math.acos(max(-1.0, 1 - self.tol / max(rx, ry, 1e-9)))) + 1))
        pts = [self.p(*s.point(k / n)) for k in range(n + 1)]
        pts[0], pts[-1] = a, b
        return [(Line(u, v), True) for u, v in itertools.pairwise(pts) if not same_point(u, v, 0.0)]

    def text(self, e: Any, layer: str) -> None:
        x, y = float(e.x or 0.0), float(e.y or 0.0)
        m = e.transform
        tx = m.a * x + m.c * y + m.e
        ty = m.b * x + m.d * y + m.f
        scale = math.sqrt(abs(m.a * m.d - m.b * m.c)) or 1.0
        height = float(e.font_size or 0.0) * scale * self.k
        self.raw.passthrough.append(
            PassThrough(
                kind="text", layer=layer, text=str(e.text or ""), position=self.p(tx, ty), height=height, dxftype="text"
            )
        )

    def image(self, e: Any, layer: str) -> None:
        x, y = float(e.x or 0.0), float(e.y or 0.0)
        w, h = float(e.width or 0.0), float(e.height or 0.0)
        m = e.transform
        corners = [(x, y), (x + w, y), (x, y + h), (x + w, y + h)]
        pts = [self.p(m.a * cx + m.c * cy + m.e, m.b * cx + m.d * cy + m.f) for cx, cy in corners]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        box = (min(xs), min(ys), max(xs), max(ys))
        self.raw.passthrough.append(PassThrough(kind="image", layer=layer, box=box, dxftype="image"))


def _flatten_bezier(s: Any, tol: float) -> list[tuple[float, float]]:
    """Adaptive subdivision until each piece's control points lie within tol of its chord."""
    pts = [(float(s.start.x), float(s.start.y))]
    if isinstance(s, se.QuadraticBezier):
        p0, q, p3 = pts[0], (float(s.control.x), float(s.control.y)), (float(s.end.x), float(s.end.y))
        ctrl = [
            p0,
            (p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1])),
            (p3[0] + 2 / 3 * (q[0] - p3[0]), p3[1] + 2 / 3 * (q[1] - p3[1])),
            p3,
        ]
    else:
        ctrl = [
            pts[0],
            (float(s.control1.x), float(s.control1.y)),
            (float(s.control2.x), float(s.control2.y)),
            (float(s.end.x), float(s.end.y)),
        ]
    out: list[tuple[float, float]] = [ctrl[0]]
    _subdivide(ctrl, tol, out, 0)
    return out


def _subdivide(c: list[tuple[float, float]], tol: float, out: list[tuple[float, float]], depth: int) -> None:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = c
    dx, dy = x3 - x0, y3 - y0
    n = math.hypot(dx, dy)
    if n > 0:
        d1 = abs((x1 - x0) * dy - (y1 - y0) * dx) / n
        d2 = abs((x2 - x0) * dy - (y2 - y0) * dx) / n
    else:
        d1 = math.hypot(x1 - x0, y1 - y0)
        d2 = math.hypot(x2 - x0, y2 - y0)
    if max(d1, d2) * 0.75 <= tol or depth >= MAX_BEZIER_DEPTH:
        out.append((x3, y3))
        return
    m01 = ((x0 + x1) / 2, (y0 + y1) / 2)
    m12 = ((x1 + x2) / 2, (y1 + y2) / 2)
    m23 = ((x2 + x3) / 2, (y2 + y3) / 2)
    m012 = ((m01[0] + m12[0]) / 2, (m01[1] + m12[1]) / 2)
    m123 = ((m12[0] + m23[0]) / 2, (m12[1] + m23[1]) / 2)
    mid = ((m012[0] + m123[0]) / 2, (m012[1] + m123[1]) / 2)
    _subdivide([(x0, y0), m01, m012, mid], tol, out, depth + 1)
    _subdivide([mid, m123, m23, (x3, y3)], tol, out, depth + 1)
