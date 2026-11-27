"""STEP and IGES import (SPEC §4.1.5): flat bodies become parts seen from their machined face.

The topology pass (``steptopo``, OpenCASCADE) runs once per file in the process pool and is cached in memory; every
step here — the flatness test, the machined face, outline, holes, pockets and the layout — works on its plain records.
"""

from __future__ import annotations

import hashlib
import importlib.util
import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from slotfit import __version__
from slotfit.cache import DEFAULT, SessionCache
from slotfit.geom import Arc, Line, Pt, Segment, rotate, seg_bbox
from slotfit.importers.base import BodyInfo, ImportFailure, ImportOptions, KindHint, RawDrawing, RawSegment

STEP_SUFFIXES = (".step", ".stp")
IGES_SUFFIXES = (".iges", ".igs")
LOOP_MATCH = 0.05  # [mm] two loops on opposite faces are the same through hole when their boxes agree this closely

V3 = tuple[float, float, float]


class EdgeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    points: list[list[float]]
    centre: list[float] = []
    radius: float = 0.0
    normal: list[float] = []
    mid: list[float] = []


class LoopRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outer: bool
    edges: list[EdgeRecord]


class FaceRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    normal: list[float]
    axis: list[float]
    offset: float
    area: float
    loops: list[LoopRecord]


class BodyRecord(BaseModel):
    """A solid as plain data (SPEC §4.1.5); serialises to JSON."""

    model_config = ConfigDict(extra="forbid")
    name: str
    faces: list[FaceRecord]


# --------------------------------------------------------------------------------------------------------------------
# The topology pass, its cache and how it is run (a module attribute, so tests can count calls)


def _run_topology(
    data: bytes, suffix: str, curve_tolerance: float, progress: Callable[[str], None] | None
) -> list[dict[str, Any]]:
    from slotfit import workers
    from slotfit.importers.steptopo import topology_pass

    result: list[dict[str, Any]] = workers.run(topology_pass, data, suffix, curve_tolerance, progress=progress)
    return result


TOPOLOGY = _run_topology


def ocp_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("cadquery-ocp")
    except PackageNotFoundError:
        return ""


def cache_key(data: bytes, curve_tolerance: float) -> str:
    return f"{hashlib.sha256(data).hexdigest()}|{curve_tolerance!r}|{__version__}|{ocp_version()}"


def read_records(
    data: bytes,
    name: str,
    suffix: str,
    curve_tolerance: float,
    cache: SessionCache | None = None,
    progress: Callable[[str], None] | None = None,
) -> list[BodyRecord]:
    from slotfit.workers import Cancelled, WorkerCrashed

    session = cache if cache is not None else DEFAULT
    key = cache_key(data, curve_tolerance)
    hit: list[BodyRecord] | None = session.step.get(key)
    if hit is not None:
        return hit
    try:
        dicts = TOPOLOGY(data, suffix, curve_tolerance, progress)
    except WorkerCrashed as exc:
        raise ImportFailure(f"{name}: OpenCASCADE crashed while reading the file ({exc})") from exc
    except Cancelled:
        raise
    except Exception as exc:
        raise ImportFailure(f"{name}: {exc}") from exc
    records = [BodyRecord.model_validate(d) for d in dicts]
    session.step.put(key, records)
    return records


# --------------------------------------------------------------------------------------------------------------------
# Flat bodies (pure Python on records)


def _dot(a: list[float] | V3, b: list[float] | V3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: V3, b: V3) -> V3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: V3) -> V3:
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 0 else (0.0, 0.0, 0.0)


@dataclass
class Flat:
    name: str
    thickness: float = 0.0
    skipped: str = ""
    segments: list[tuple[Segment, KindHint, float]] | None = None  # (segment, kind hint, depth) in the body's 2D frame


def canonical_normal(n: V3) -> V3:
    """The sign of n that points to +Z (then +Y, then +X)."""
    for k in (2, 1, 0):
        if abs(n[k]) > 1e-12:
            return n if n[k] > 0 else (-n[0], -n[1], -n[2])
    return n


def _extruded_along(face: FaceRecord, n: V3, tol: float) -> bool:
    """A free-form face whose edges are only straight lines along n and curves at one level along n is a wall
    extruded along n (IGES writes cylinders this way)."""
    for loop in face.loops:
        for e in loop.edges:
            levels = [_dot(p, n) for p in e.points]
            if max(levels) - min(levels) <= tol:
                continue  # a curve at one level
            a, b = e.points[0], e.points[-1]
            da = _dot(a, n)
            db = _dot(b, n)
            side = [b[k] - a[k] - (db - da) * n[k] for k in range(3)]
            if math.sqrt(_dot(side, side)) <= tol and all(
                math.sqrt(_dot(d, d)) <= tol
                for d in ([p[k] - a[k] - (_dot(p, n) - da) * n[k] for k in range(3)] for p in e.points)
            ):
                continue  # a straight generator along n
            return False
    return True


def flatten_body(body: BodyRecord, flat_angle: float, flat_distance: float) -> Flat:
    planes = [f for f in body.faces if f.type == "plane"]
    if not planes:
        return Flat(body.name, skipped="no planar face")
    largest = max(planes, key=lambda f: f.area)
    n = canonical_normal(_unit((largest.normal[0], largest.normal[1], largest.normal[2])))
    cos_tol = math.cos(math.radians(flat_angle))
    sin_tol = math.sin(math.radians(flat_angle))
    parallel: list[tuple[FaceRecord, float, int]] = []  # faces perpendicular to n: (face, offset along n, ±1 facing)
    for i, f in enumerate(body.faces):
        if f.type == "plane":
            d = _dot(f.normal, n)
            if abs(d) >= cos_tol:
                parallel.append((f, f.offset * (1 if d > 0 else -1), 1 if d > 0 else -1))
                continue
            if abs(d) <= sin_tol:
                continue
            return Flat(
                body.name, skipped=f"face {i + 1} is at {math.degrees(math.acos(min(1.0, abs(d)))):.1f}° (chamfered or drafted)"
            )
        if f.type in ("cylinder", "extrusion"):
            if abs(_dot(f.axis, n)) >= cos_tol:
                continue
            return Flat(body.name, skipped=f"face {i + 1} is a {f.type} not along the thickness (curved panel)")
        if _extruded_along(f, n, flat_distance):
            continue
        return Flat(body.name, skipped=f"face {i + 1} is curved ({f.type})")
    top = max(o for _, o, _ in parallel)
    bottom = min(o for _, o, _ in parallel)
    thickness = top - bottom
    if thickness <= flat_distance:
        return Flat(body.name, skipped="no thickness")
    tops = [f for f, o, s in parallel if abs(o - top) <= flat_distance and s > 0]
    bottoms = [f for f, o, s in parallel if abs(o - bottom) <= flat_distance and s < 0]
    floors = [(f, o, s) for f, o, s in parallel if bottom + flat_distance < o < top - flat_distance]
    from_top = sum(1 for _, _, s in floors if s > 0)
    from_bottom = sum(1 for _, _, s in floors if s < 0)
    view = n if from_top >= from_bottom else (-n[0], -n[1], -n[2])
    machined_top = view == n
    # a right-handed frame (u, v, view): looking at the machined face
    ref = (1.0, 0.0, 0.0) if abs(view[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = _unit(_cross(ref, view))
    v = _cross(view, u)

    def to2d(p: list[float]) -> Pt:
        return (_dot(p, u), _dot(p, v))

    def loop_segments(loop: LoopRecord) -> list[Segment]:
        out: list[Segment] = []
        for e in loop.edges:
            pts = [to2d(p) for p in e.points]
            if e.kind == "line":
                out.append(Line(pts[0], pts[-1]))
            elif e.kind == "circle":
                c = to2d(e.centre)
                ccw = _dot(e.normal, view) > 0
                a, b = pts[0], pts[-1]
                if math.dist(a, b) < 1e-9:  # a full circle
                    mid = to2d(e.mid)
                    out.extend([Arc(a, mid, c, ccw), Arc(mid, b, c, ccw)])
                else:
                    out.append(Arc(a, b, c, ccw))
            else:
                out.extend(Line(pts[k], pts[k + 1]) for k in range(len(pts) - 1))
        return out

    entry = tops if machined_top else bottoms
    exit_ = bottoms if machined_top else tops
    if not entry or not exit_:
        return Flat(body.name, skipped="no extreme faces")
    outline_face = max(entry + exit_, key=lambda f: f.area)
    outline_loop = next((lp for lp in outline_face.loops if lp.outer), outline_face.loops[0])
    segs: list[tuple[Segment, KindHint, float]] = [(s, "", 0.0) for s in loop_segments(outline_loop)]

    def loop_box(loop: LoopRecord) -> tuple[float, float, float, float]:
        return seg_bbox(loop_segments(loop))

    other = exit_ if outline_face in entry else entry
    other_boxes = [loop_box(lp) for f in other for lp in f.loops if not lp.outer]
    for lp in outline_face.loops:
        if lp.outer:
            continue
        box = loop_box(lp)
        if any(all(abs(box[k] - ob[k]) <= LOOP_MATCH for k in range(4)) for ob in other_boxes):
            segs.extend((s, "", 0.0) for s in loop_segments(lp))
    machined_offset = top if machined_top else bottom
    for f, o, s in floors:
        facing_machined = (s > 0) == machined_top
        depth = abs(machined_offset - o) if facing_machined else abs((bottom if machined_top else top) - o)
        kind: KindHint = "pocket" if facing_machined else "pocket_back"
        lp = next((x for x in f.loops if x.outer), f.loops[0])
        segs.extend((seg, kind, round(depth, 6)) for seg in loop_segments(lp))
    return Flat(body.name, thickness=round(thickness, 6), segments=segs)


def layout(flats: list[Flat], spacing: float) -> list[tuple[Flat, list[tuple[Segment, KindHint, float]]]]:
    """Bodies in one row in file order, ``spacing`` apart, bottoms at y = 0, each turned so its minimum-area bounding
    rectangle is axis-aligned with the long side along X."""
    from shapely.geometry import MultiPoint

    from slotfit.geom import transform_segment

    out = []
    x = 0.0
    for fl in flats:
        assert fl.segments is not None
        pts = [p for s, kind, _ in fl.segments if kind == "" for p in s.points(0.05)]
        rect = MultiPoint(pts).minimum_rotated_rectangle
        coords = list(rect.exterior.coords)[:4]
        edges = [(coords[k], coords[(k + 1) % 4]) for k in range(4)]
        a, b = max(edges, key=lambda e: math.dist(e[0], e[1]))
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        angle = (angle + math.pi / 2) % math.pi - math.pi / 2  # the long side's direction in (-90°, 90°]
        if abs(angle) < 1e-12:
            angle = 0.0
        turned = [(transform_segment(s, _rotation(-angle)), kind, d) for s, kind, d in fl.segments]
        x0, y0, x1, _ = seg_bbox([s for s, kind, _ in turned if kind == ""])
        moved = [(s.translated((x - x0, -y0)), kind, d) for s, kind, d in turned]
        out.append((fl, moved))
        x += (x1 - x0) + spacing
    _ = rotate
    return out


def _rotation(angle: float) -> tuple[float, float, float, float, float, float]:
    c, s = math.cos(angle), math.sin(angle)
    return (c, s, -s, c, 0.0, 0.0)


def records_to_raw(records: list[BodyRecord], options: ImportOptions) -> RawDrawing:
    raw = RawDrawing(format="step", units="explicit")
    flats = [flatten_body(b, options.flat_angle, options.flat_distance) for b in records]
    for fl in flats:
        raw.bodies.append(BodyInfo(fl.name, fl.thickness, fl.skipped))
        if fl.skipped:
            raw.warnings.append(f"body {fl.name!r} skipped: not flat ({fl.skipped})")
    good = [fl for fl in flats if not fl.skipped]
    for fl, segs in layout(good, options.part_spacing):
        for s, kind, depth in segs:
            raw.segments.append(
                RawSegment(s, layer=fl.name, entity=f"body {fl.name}", kind_hint=kind, depth_hint=depth, body=fl.name)
            )
        if any(kind == "pocket_back" for _, kind, _ in segs):
            raw.warnings.append(f"body {fl.name!r} has pockets from the back: they need the part turned over")
    return raw


class StepImporter:
    key = "step"
    label = "STEP / IGES (flat bodies)"
    suffixes = STEP_SUFFIXES + IGES_SUFFIXES

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        if importlib.util.find_spec("OCP") is None:
            return False, "the step extra (OpenCASCADE): uv sync --extra step, or pip install 'slotfit[step]'"
        return True, f"built in (OpenCASCADE {ocp_version()})"

    def accepts(self, data: bytes) -> bool:
        return True

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing:
        suffix = "." + name.rsplit(".", 1)[-1].lower()
        records = read_records(data, name, suffix, options.curve_tolerance, options.cache, options.progress)
        return records_to_raw(records, options)
