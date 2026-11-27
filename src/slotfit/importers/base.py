"""What every importer returns (SPEC §4.1): a ``RawDrawing`` of segments with their source attributes."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from slotfit.geom import Segment, transform_segment
from slotfit.model import PassThrough

KindHint = Literal["", "cut", "engrave", "pocket", "pocket_back", "ignore"]

# mm per unit of each interpretation the unit guess knows (SPEC §4.1.7)
UNIT_MM: dict[str, float] = {
    "mm": 1.0,
    "cm": 10.0,
    "in": 25.4,
    "px96": 25.4 / 96,
    "px90": 25.4 / 90,
    "px72": 25.4 / 72,
}


class ImportFailure(ValueError):
    """The file cannot be read; the message names the file."""


@dataclass
class RawSegment:
    seg: Segment
    layer: str = ""
    colour: str = ""  # "#rrggbb" or ""
    aci: int = -1  # DXF colour index, -1 when not a DXF colour
    entity: str = ""  # source entity, e.g. "LINE 1F"
    kind_hint: KindHint = ""
    depth_hint: float = 0.0
    body: str = ""
    curve: bool = False  # flattened from a spline, Bézier or ellipse


@dataclass
class BodyInfo:
    name: str
    thickness: float
    skipped: str = ""  # reason when the body is not flat


@dataclass
class RawDrawing:
    segments: list[RawSegment] = field(default_factory=list)
    passthrough: list[PassThrough] = field(default_factory=list)
    units: str = "mm"  # the interpretation the coordinates were read in (a key of UNIT_MM, or "explicit")
    unitless: bool = False  # the file declared no unit
    format: str = ""
    pages: int = 1
    bodies: list[BodyInfo] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)  # summary counts ("external references ignored": 2)

    def count(self, what: str, n: int = 1) -> None:
        self.counts[what] = self.counts.get(what, 0) + n

    def scaled(self, k: float) -> RawDrawing:
        """The drawing scaled about the origin (used by a unit choice)."""
        if k == 1.0:
            return self
        m = (k, 0.0, 0.0, k, 0.0, 0.0)
        segs = [
            RawSegment(
                transform_segment(r.seg, m), r.layer, r.colour, r.aci, r.entity, r.kind_hint, r.depth_hint, r.body, r.curve
            )
            for r in self.segments
        ]
        pts = []
        for p in self.passthrough:
            q = PassThrough(
                kind=p.kind,
                layer=p.layer,
                segs=[transform_segment(s, m) for s in p.segs],
                text=p.text,
                position=(p.position[0] * k, p.position[1] * k),
                height=p.height * k,
                rotation=p.rotation,
                box=(p.box[0] * k, p.box[1] * k, p.box[2] * k, p.box[3] * k),
                dxftype=p.dxftype,
                color=p.color,
            )
            pts.append(q)
        return RawDrawing(
            segs, pts, self.units, self.unitless, self.format, self.pages, self.bodies, list(self.warnings), dict(self.counts)
        )


@dataclass(frozen=True)
class ImportOptions:
    page: int = 1
    curve_tolerance: float = 0.01
    public: bool = False  # online mode: converter formats are unavailable
    flat_angle: float = 0.5  # [°] STEP/IGES flat-body test
    flat_distance: float = 0.01  # [mm]
    part_spacing: float = 5.0  # [mm] STEP/IGES bodies laid flat
    cache: Any = field(default=None, compare=False)  # a session's cache of STEP records and conversions
    progress: Callable[[str], None] | None = field(default=None, compare=False)


class Importer(Protocol):
    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...
    @property
    def suffixes(self) -> tuple[str, ...]: ...

    def available(self, options: ImportOptions) -> tuple[bool, str]:
        """(usable here, how it reads: 'built in', a program path and version, or what to install)."""
        ...

    def accepts(self, data: bytes) -> bool:
        """Whether this importer reads these bytes (used for suffixes shared by several importers, like ``.ai``)."""
        ...

    def read(self, data: bytes, name: str, options: ImportOptions) -> RawDrawing: ...
