"""Records shared by every stage: drawings, parts, features, problems and repairs.

Containers that hold geometry (``Part``, ``Drawing``, ``PassThrough``) are dataclasses, for speed; the records a user
sees (``Feature``, ``Problem``, ``RepairRecord``, ``Offer``) are Pydantic models.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from slotfit.geom import Contour, Pt, Segment, seg_bbox

FeatureKind = Literal["captive_nut", "finger_edge", "slot", "tab", "notch", "mortise", "housing", "hole"]
WIDTH_KINDS: frozenset[str] = frozenset({"slot", "mortise", "housing"})
DEPTH_KINDS: frozenset[str] = frozenset({"finger_edge", "tab", "notch"})
DETECTOR_ORDER: tuple[str, ...] = ("captive_nut", "finger_edge", "slot", "tab", "notch", "mortise", "housing")

Severity = Literal["error", "warning", "info"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Roles(Record):
    """Segment indices (in the feature's contour) by role (SPEC §5.6)."""

    walls: list[int] = Field(default_factory=list)
    bottom: list[int] = Field(default_factory=list)
    mouth: list[int] = Field(default_factory=list)
    outer: list[int] = Field(default_factory=list)
    inner: list[int] = Field(default_factory=list)
    connectors: list[int] = Field(default_factory=list)
    nut: list[int] = Field(default_factory=list)
    screw: list[int] = Field(default_factory=list)
    rigid: list[int] = Field(default_factory=list)

    def own(self) -> list[int]:
        """The feature's own segments (without the mouth, which is the edge it opens onto)."""
        out: set[int] = set()
        for name in ("walls", "bottom", "outer", "inner", "connectors", "nut", "screw", "rigid"):
            out.update(getattr(self, name))
        return sorted(out)

    def all(self) -> list[int]:
        out: set[int] = set()
        for name in ("walls", "bottom", "mouth", "outer", "inner", "connectors", "nut", "screw", "rigid"):
            out.update(getattr(self, name))
        return sorted(out)


class PositionLink(Record):
    """A distance of k × design from a parallel outer edge (SPEC §5.4)."""

    edge: int  # index of the outer-contour segment
    reference: Literal["centre", "near", "far"]
    k: float
    on: bool = True
    distance: float = 0.0  # [mm] as drawn
    confidence: float = 0.4
    source: Literal["detected", "template", "manual"] = "detected"


class Measured(Record):
    value: float = 0.0  # width (width kinds) or depth (depth kinds) as drawn [mm]
    length: float = 0.0  # slot depth, mortise length, tab width [mm]
    count: int = 0  # fingers, tabs
    screw: str = ""  # captive nut size
    extra: list[float] = Field(default_factory=list)


class Axis(Record):
    direction: tuple[float, float] = (0.0, 1.0)  # into the slot / out of the edge
    origin: tuple[float, float] = (0.0, 0.0)  # a point on the reference line


class Feature(Record):
    id: str = ""
    key: str = ""
    kind: FeatureKind = "slot"
    source: Literal["detected", "template", "manual"] = "detected"
    part: str = ""
    contour: int = 0
    depth: float = 0.0  # [mm] the contour's depth (0 = through)
    group: str = ""
    roles: Roles = Field(default_factory=Roles)
    axis: Axis = Field(default_factory=Axis)
    measured: Measured = Field(default_factory=Measured)
    position: PositionLink | None = None
    mates: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    status: Literal["ok", "ambiguous", "not_adjustable"] = "ok"
    reason: str = ""
    enabled: bool = True
    hole: str = ""  # captive nut: id of the mated clearance hole (template or manual)


class Problem(Record):
    severity: Severity
    code: str
    message: str
    part: str = ""
    feature: str = ""
    location: tuple[float, float] | None = None
    features: list[str] = Field(default_factory=list)


class RepairRecord(Record):
    kind: str
    count: int = 0
    max_distance: float = 0.0
    locations: list[tuple[float, float]] = Field(default_factory=list)
    message: str = ""


class Offer(Record):
    """A one-click notice that needs the user's consent (SPEC §9.4)."""

    kind: Literal["units", "gaps", "hand_drawn", "pocket_depth", "anchor", "alternative"]
    message: str
    choices: list[str] = Field(default_factory=list)
    value: float = 0.0


@dataclass
class PassThrough:
    """Geometry or entities copied to the output untouched (engraving, text, images, …)."""

    kind: Literal["engrave", "text", "image", "entity"]
    layer: str = ""
    segs: list[Segment] = field(default_factory=list)
    text: str = ""
    position: Pt = (0.0, 0.0)
    height: float = 0.0
    rotation: float = 0.0
    box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    dxftype: str = ""
    color: str = ""

    def bbox(self) -> tuple[float, float, float, float]:
        if self.segs:
            return seg_bbox(self.segs)
        if self.kind == "image":
            return self.box
        x, y = self.position
        return (x, y, x + max(self.height, 0.1) * max(1, len(self.text)) * 0.6, y + self.height)


@dataclass
class LooseChain:
    segs: list[Segment]
    layer: str = ""


@dataclass
class Part:
    label: str
    contours: list[Contour]  # [0] is the outline, then holes and pockets
    valid: bool = True
    invalid_reason: str = ""
    invalid_at: Pt | None = None
    body: str = ""  # STEP/IGES body name
    thickness: float = 0.0  # known body thickness (STEP/IGES) [mm]

    @property
    def outer(self) -> Contour:
        return self.contours[0]

    def bbox(self) -> tuple[float, float, float, float]:
        return self.outer.bbox()

    def size_key(self) -> str:
        x0, y0, x1, y1 = self.bbox()
        return f"{round(x1 - x0, 1):.1f}x{round(y1 - y0, 1):.1f}"

    def holes(self) -> list[int]:
        return [i for i, c in enumerate(self.contours) if i > 0 and c.kind == "through"]

    def pockets(self) -> list[int]:
        return [i for i, c in enumerate(self.contours) if c.kind != "through"]

    def segment_count(self) -> int:
        return sum(len(c) for c in self.contours)


@dataclass
class Drawing:
    parts: list[Part] = field(default_factory=list)
    loose: list[LooseChain] = field(default_factory=list)
    passthrough: list[PassThrough] = field(default_factory=list)
    units: str = "mm"
    scale: float = 1.0  # applied to the file's numbers to get mm
    format: str = ""

    def part(self, label: str) -> Part:
        for p in self.parts:
            if p.label == label:
                return p
        raise KeyError(label)

    def bbox(self) -> tuple[float, float, float, float]:
        segs: list[Segment] = []
        for p in self.parts:
            segs.extend(p.outer.segs)
        for chain in self.loose:
            segs.extend(chain.segs)
        for pt in self.passthrough:
            segs.extend(pt.segs)
        if not segs:
            return (0.0, 0.0, 0.0, 0.0)
        return seg_bbox(segs)

    def segment_count(self) -> int:
        return sum(p.segment_count() for p in self.parts) + sum(len(c.segs) for c in self.loose)


def short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def feature_key(kind: str, part: Part | tuple[float, float, float, float], points: list[Pt]) -> str:
    """Key of SPEC §5.6: SHA-1 over ``kind|W×H|`` + end points relative to the part's lower-left, sorted.

    ``part`` may be the part's bounding box, to compute many keys of one part cheaply."""
    x0, y0, x1, y1 = part if isinstance(part, tuple) else part.bbox()
    size = f"{round(x1 - x0, 1):.1f}x{round(y1 - y0, 1):.1f}"
    rel = sorted((f"{round(p[0] - x0, 2) + 0.0:.2f}", f"{round(p[1] - y0, 2) + 0.0:.2f}") for p in points)
    return short_hash(f"{kind}|{size}|" + ";".join(f"{a},{b}" for a, b in rel))


def segments_points(segs: list[Segment]) -> list[Pt]:
    pts: list[Pt] = []
    for s in segs:
        pts.append(s.a)
        pts.append(s.b)
    return pts
