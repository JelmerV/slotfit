"""Every setting a user edits (SPEC §11): Pydantic models that are both valid forms and pleasant YAML.

Rules (SPEC §3): scalar fields, nested models, lists of models and ``Literal`` enums only, all with defaults; no
dicts, unions or ``None`` (sentinels instead); ``extra="forbid"`` everywhere. Short forms: ``size: 200x150x100`` and
``fit: 0.12`` (custom fit with that clearance).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from slotfit.forms.fields import ADVANCED, RADIO, SHORT_FORM

FORMAT_KEY = "slotfit"
FORMAT_VERSION = 1


class Model(BaseModel):
    """Base of every settings model."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, populate_by_name=True, serialize_by_alias=True)


def fmt_g(value: float) -> str:
    """A number as ``%g`` (the short form used in names and YAML)."""
    return f"{value:g}"


SIZE_PATTERN = re.compile(r"^\s*([0-9.]+)\s*[x×X*]\s*([0-9.]+)\s*[x×X*]\s*([0-9.]+)\s*$")


class Size(Model):
    """A box size L × W × H [mm]; written as ``200x150x100``."""

    __short_form__ = True

    length: float = Field(200.0, gt=0, description="Length along X [mm]")
    width: float = Field(150.0, gt=0, description="Width along Y [mm]")
    height: float = Field(100.0, gt=0, description="Height along Z [mm]")

    @model_validator(mode="before")
    @classmethod
    def _parse_short(cls, data: Any) -> Any:
        if isinstance(data, str):
            m = SIZE_PATTERN.match(data)
            if not m:
                raise ValueError(f"expected a size like 200x150x100, got {data!r}")
            return {"length": float(m.group(1)), "width": float(m.group(2)), "height": float(m.group(3))}
        return data

    @model_serializer(mode="plain")
    def _short(self) -> str:
        return f"{fmt_g(self.length)}x{fmt_g(self.width)}x{fmt_g(self.height)}"

    @classmethod
    def of(cls, text: str) -> Size:
        return cls.model_validate(text)


def size_field(text: str) -> Any:
    return Field(default_factory=lambda: Size.of(text), description="Size L × W × H [mm]")


# --------------------------------------------------------------------------------------------------------------------
# Source and templates


class Source(Model):
    file: str = Field("", description="The design file this project belongs to")
    sha256: str = Field("", description="SHA-256 of the design file")
    template: Literal["", "finger_box", "tray", "egg_crate", "tab_box"] = ""


class FingerBoxSettings(Model):
    size: Annotated[Size, SHORT_FORM] = size_field("200x150x100")
    sizes: Literal["outside", "inside"] = "outside"
    thickness: float = Field(3.0, gt=0, description="Sheet thickness [mm]")
    finger_width: float = Field(0.0, ge=0, description="Finger width, 0 = auto (2.5 × thickness) [mm]")
    top: Literal["closed", "open"] = "closed"
    finger_count: Annotated[int, ADVANCED] = Field(0, ge=0, description="Segments per edge, odd ≥ 3; 0 = auto")
    labels: Annotated[bool, ADVANCED] = Field(False, description="Engrave each part's name at its centre")
    part_spacing: Annotated[float, ADVANCED] = Field(5.0, ge=0, description="Gap between laid-out parts [mm]")


class TraySettings(Model):
    size: Annotated[Size, SHORT_FORM] = size_field("240x160x60")
    sizes: Literal["outside", "inside"] = "outside"
    thickness: float = Field(3.0, gt=0, description="Sheet thickness [mm]")
    rows: int = Field(2, ge=1, description="Compartments along W")
    columns: int = Field(3, ge=1, description="Compartments along L")
    divider_height: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Divider height, 0 = auto [mm]")
    finger_width: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Finger width, 0 = auto [mm]")
    part_spacing: Annotated[float, ADVANCED] = Field(5.0, ge=0, description="Gap between laid-out parts [mm]")


class EggCrateSettings(Model):
    size: Annotated[Size, SHORT_FORM] = size_field("300x200x60")
    thickness: float = Field(3.0, gt=0, description="Sheet thickness [mm]")
    cells_l: int = Field(4, ge=1, description="Cells along L")
    cells_w: int = Field(3, ge=1, description="Cells along W")
    overhang: Annotated[float, ADVANCED] = Field(10.0, ge=0, description="Strip end beyond the last crossing [mm]")
    part_spacing: Annotated[float, ADVANCED] = Field(5.0, ge=0, description="Gap between laid-out parts [mm]")


class TabBoxSettings(Model):
    size: Annotated[Size, SHORT_FORM] = size_field("200x150x100")
    sizes: Literal["outside", "inside"] = "outside"
    thickness: float = Field(3.0, gt=0, description="Sheet thickness [mm]")
    tabs_per_edge: int = Field(0, ge=0, description="Tabs per bottom edge, 0 = auto")
    fastening: Literal["none", "M3", "M4"] = "none"
    tab_width: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Tab length, 0 = auto [mm]")
    tab_pitch: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Tab pitch, 0 = auto [mm]")
    screw_length: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Screw length, 0 = 16 (M3) / 20 (M4) [mm]")
    finger_count: Annotated[int, ADVANCED] = Field(0, ge=0, description="Finger segments per wall corner, 0 = auto")
    part_spacing: Annotated[float, ADVANCED] = Field(5.0, ge=0, description="Gap between laid-out parts [mm]")


class Templates(Model):
    finger_box: FingerBoxSettings = Field(default_factory=FingerBoxSettings)
    tray: TraySettings = Field(default_factory=TraySettings)
    egg_crate: EggCrateSettings = Field(default_factory=EggCrateSettings)
    tab_box: TabBoxSettings = Field(default_factory=TabBoxSettings)


# --------------------------------------------------------------------------------------------------------------------
# Import, layers, repair, tolerances, detection


class ImportSettings(Model):
    page: int = Field(1, ge=1, description="PDF page to read")
    part_spacing: Annotated[float, ADVANCED] = Field(5.0, ge=0, description="Gap between STEP bodies laid flat [mm]")
    flat_angle: Annotated[float, ADVANCED] = Field(0.5, gt=0, description="Flat-body angle tolerance [°]")
    flat_distance: Annotated[float, ADVANCED] = Field(0.01, gt=0, description="Flat-body distance tolerance [mm]")


class LayerRule(Model):
    match: str = Field("", description="Layer-name glob (case-insensitive), #rrggbb or aci:N")
    as_: Literal["cut", "pocket", "engrave", "ignore"] = Field("cut", alias="as")
    depth: float = Field(0.0, ge=0, description="Pocket depth [mm]")


class RepairSettings(Model):
    drop_degenerate: bool = True
    dedupe: bool = True
    straighten: bool = True
    refit_arcs: bool = True
    merge_collinear: bool = True
    snap_angles: bool = True
    join: bool = True
    split_shared: bool = True
    orient: bool = True
    close_offered_gaps: bool = Field(False, description="Close the gaps that were offered (up to max_gap)")
    keep_existing_reliefs: bool = Field(False, description="Leave existing reliefs; their features are not adjusted")


Quality = Literal["precise", "normal", "rough", "hand_drawn"]

# Quality presets (SPEC §11.2): name -> (precise, normal, rough, hand_drawn)
QUALITY_PRESETS: dict[str, tuple[float, float, float, float]] = {
    "dedupe_distance": (0.005, 0.01, 0.1, 0.3),
    "straighten_tolerance": (0.005, 0.01, 0.15, 0.5),
    "arc_fit_tolerance": (0.005, 0.01, 0.1, 0.3),
    "angle_snap": (0.05, 0.1, 2.0, 5.0),
    "parallel_tolerance": (0.2, 0.5, 3.0, 6.0),
    "join_tolerance": (0.01, 0.05, 0.3, 1.0),
    "max_gap": (0.2, 0.5, 1.5, 3.0),
    "cluster_bandwidth": (0.05, 0.1, 0.25, 0.5),
}
# match_tolerance: max(absolute, relative × design)
MATCH_PRESETS: dict[str, tuple[float, float]] = {
    "precise": (0.1, 0.03),
    "normal": (0.15, 0.05),
    "rough": (0.3, 0.10),
    "hand_drawn": (0.5, 0.15),
}
QUALITY_INDEX: dict[str, int] = {"precise": 0, "normal": 1, "rough": 2, "hand_drawn": 3}


class Tolerances(Model):
    quality: Quality = Field("normal", description="Drawing quality: sets every repair and matching tolerance")
    dedupe_distance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    straighten_tolerance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    arc_fit_tolerance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    angle_snap: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [°]")
    parallel_tolerance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [°]")
    join_tolerance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    max_gap: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    cluster_bandwidth: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    match_tolerance: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = from quality [mm]")
    min_segment: Annotated[float, ADVANCED] = Field(0.001, gt=0, description="Shorter segments are dropped [mm]")
    curve_tolerance: Annotated[float, ADVANCED] = Field(0.01, gt=0, description="Splines are flattened this closely [mm]")
    thickness_min: Annotated[float, ADVANCED] = Field(0.8, gt=0, description="Thinnest plausible sheet [mm]")
    thickness_max: Annotated[float, ADVANCED] = Field(30.0, gt=0, description="Thickest plausible sheet [mm]")
    size_min: Annotated[float, ADVANCED] = Field(5.0, gt=0, description="Smallest plausible design [mm]")
    size_max: Annotated[float, ADVANCED] = Field(3100.0, gt=0, description="Largest plausible design [mm]")
    min_confidence: Annotated[float, ADVANCED] = Field(0.5, ge=0, le=1, description="Below this a feature starts off")
    lead_in_max: Annotated[float, ADVANCED] = Field(1.5, ge=0, description="Longest slot lead-in skipped [mm]")
    min_web: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = max(1.5, 0.5 × target) [mm]")

    def resolved(self) -> ResolvedTolerances:
        i = QUALITY_INDEX[self.quality]
        values: dict[str, float] = {}
        for name, preset in QUALITY_PRESETS.items():
            own = float(getattr(self, name))
            values[name] = own if own > 0 else preset[i]
        absolute, relative = MATCH_PRESETS[self.quality]
        return ResolvedTolerances(
            quality=self.quality,
            match_absolute=self.match_tolerance if self.match_tolerance > 0 else absolute,
            match_relative=0.0 if self.match_tolerance > 0 else relative,
            min_segment=self.min_segment,
            curve_tolerance=self.curve_tolerance,
            thickness_min=self.thickness_min,
            thickness_max=self.thickness_max,
            size_min=self.size_min,
            size_max=self.size_max,
            min_confidence=self.min_confidence,
            lead_in_max=self.lead_in_max,
            min_web=self.min_web,
            **values,
        )


@dataclass(frozen=True)
class ResolvedTolerances:
    """Tolerances with every ``0 = from quality`` resolved."""

    quality: str
    dedupe_distance: float
    straighten_tolerance: float
    arc_fit_tolerance: float
    angle_snap: float
    parallel_tolerance: float
    join_tolerance: float
    max_gap: float
    cluster_bandwidth: float
    match_absolute: float
    match_relative: float
    min_segment: float
    curve_tolerance: float
    thickness_min: float
    thickness_max: float
    size_min: float
    size_max: float
    min_confidence: float
    lead_in_max: float
    min_web: float

    def match_tolerance(self, design: float) -> float:
        """The matching tolerance at a design thickness [mm]."""
        return max(self.match_absolute, self.match_relative * design)

    def web(self, target: float) -> float:
        return self.min_web if self.min_web > 0 else max(1.5, 0.5 * target)


class DetectSettings(Model):
    design: float = Field(0.0, ge=0, description="Design thickness, 0 = detect [mm]")
    min_cluster_size: Annotated[int, ADVANCED] = Field(3, ge=1, description="Smallest cluster that counts")
    fit_pairing: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="0 = auto [mm]")
    group_score_ratio: Annotated[float, ADVANCED] = Field(0.3, ge=0, le=1, description="Share of the best score")


# --------------------------------------------------------------------------------------------------------------------
# Groups, parts, machine


FitName = Literal["press", "snug", "slip", "loose", "custom"]
Process = Literal["laser", "router", "none"]

# Fit presets per process (SPEC §6.5) [mm]
FIT_PRESETS: dict[str, dict[str, float]] = {
    "laser": {"press": -0.05, "snug": 0.0, "slip": 0.10, "loose": 0.20},
    "router": {"press": 0.0, "snug": 0.10, "slip": 0.20, "loose": 0.40},
    "none": {"press": 0.0, "snug": 0.05, "slip": 0.15, "loose": 0.30},
}


class Group(Model):
    name: Annotated[str, ADVANCED] = Field("", description="Thickness group name")
    design: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Design thickness (step value) [mm]")
    design_gap: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Design slot width (gap value) [mm]")
    target: float = Field(0.0, ge=0, description="The sheet you have, 0 = design [mm]")
    fit: FitName = "snug"
    clearance: Annotated[float, ADVANCED] = Field(0.10, description="Clearance when fit is custom [mm]")
    depth_offset: Annotated[float, ADVANCED] = Field(0.0, description="Added to finger, tab and notch depths [mm]")
    width_anchor: Annotated[Literal["centre", "left", "right"], ADVANCED] = "centre"
    depth_anchor: Literal["keep_outside", "keep_inside"] = "keep_outside"
    anchor_asked: Annotated[bool, ADVANCED] = False

    @model_validator(mode="before")
    @classmethod
    def _fit_short(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("fit"), int | float) and not isinstance(data.get("fit"), bool):
            data = dict(data)
            data["clearance"] = float(data["fit"])
            data["fit"] = "custom"
        return data

    def target_or_design(self) -> float:
        return self.target if self.target > 0 else self.design

    def clearance_for(self, process: str) -> float:
        if self.fit == "custom":
            return self.clearance
        return FIT_PRESETS[process][self.fit]


class PartSheet(Model):
    part: str = Field("P1", description="Part label")
    sheet: str = Field("", description="Group name of the part's own sheet, '' = the first group")


class Machine(Model):
    process: Annotated[Process, RADIO] = "laser"
    tool_diameter: float = Field(6.0, gt=0, description="Router cutter diameter [mm]")
    relief_extra: Annotated[float, ADVANCED] = Field(0.05, ge=0, description="Added to the relief radius [mm]")
    material: Annotated[Literal["wood", "acrylic", "metal", "other"], ADVANCED] = "wood"
    corners: Literal["default", "auto", "dogbone", "tbone", "none"] = "default"
    corner_allowance: float = Field(-1.0, ge=-1, description="How far a relief may stay short, -1 = by material [mm]")
    nut_allowance: Annotated[float, ADVANCED] = Field(0.5, ge=0, description="Corner allowance of nut cross-cuts [mm]")
    relief_on: Annotated[Literal["feature_corners", "all_inside_corners", "none"], ADVANCED] = "feature_corners"
    kerf: float = Field(0.0, ge=0, description="Laser kerf to compensate, 0 = off [mm]")
    bottom_clearance: Annotated[float, ADVANCED] = Field(0.2, ge=0, description="Blind tab shorter than pocket [mm]")
    slot_extra_depth: Annotated[float, ADVANCED] = Field(0.0, ge=0, description="Deepens every slot [mm]")

    def corners_style(self) -> str:
        if self.corners != "default":
            return self.corners
        return "auto" if self.process == "router" else "none"

    def allowance(self) -> float:
        if self.corner_allowance >= 0:
            return self.corner_allowance
        return 0.2 if self.material == "wood" else 0.0


# --------------------------------------------------------------------------------------------------------------------
# Per-feature overrides, manual tags, corners


class PositionOverride(Model):
    mode: Literal["auto", "off", "manual"] = "auto"
    edge: int = Field(0, ge=0, description="Index of the outer-contour edge, from the canonical start")
    reference: Literal["centre", "near", "far"] = "centre"
    k: float = Field(1.0, description="Multiple of the thickness")


class FeatureOverride(Model):
    key: str = ""
    enabled: bool = True
    width_anchor: Literal["group", "centre", "left", "right"] = "group"
    depth_anchor: Literal["group", "keep_outside", "keep_inside"] = "group"
    own_clearance: bool = False
    clearance: float = Field(0.0, description="Own clearance [mm]")
    corners: Literal["group", "auto", "dogbone", "tbone", "none"] = "group"
    blind: bool = False
    depth: float = Field(0.0, ge=0, description="Blind depth, 0 = half the own sheet [mm]")
    position: PositionOverride = Field(default_factory=PositionOverride)
    screw: str = Field("auto", description="Screw size from the hardware table, auto = as detected")
    screw_length: float = Field(0.0, ge=0, description="0 = as detected [mm]")
    keep: Literal["screw_length", "nut_position"] = "screw_length"
    mate: str = Field("auto", description="auto | none | the key of a feature on another part")


class ManualFeature(Model):
    kind: Literal["slot", "mortise", "housing", "tab", "notch"] = "slot"
    edges: list[str] = Field(default_factory=lambda: ["", ""], description="Edge keys")


class CornerOverride(Model):
    key: str = ""
    mode: Literal["relief", "none", "fillet"] = "relief"


class CustomLayers(Model):
    outline: str = "OUTLINE"
    cut_inner: str = "CUT_IN"
    pocket: str = "POCKET_Z{depth}"
    pocket_back: str = "BACK_POCKET_Z{depth}"
    engrave: str = "ENGRAVE"
    loose: str = "LOOSE"


class ExportSettings(Model):
    format: Literal["same", "dxf", "svg"] = "same"
    layers: Literal["default", "cam", "simple", "custom"] = "default"
    merge_shared_lines: bool = False
    one_file_per_part: bool = False
    report: bool = True
    compare: bool = True
    project: bool = True
    custom: Annotated[CustomLayers, ADVANCED] = Field(default_factory=CustomLayers)


class Screw(Model):
    size: str = "M3"
    clearance: float = Field(3.4, gt=0, description="Clearance hole [mm]")
    nut_af: float = Field(5.5, gt=0, description="Nut across flats [mm]")
    nut_t: float = Field(2.4, gt=0, description="Nut thickness [mm]")


DEFAULT_STOCK: tuple[float, ...] = (
    1.5, 2, 3, 4, 5, 6, 8, 9, 10, 12, 15, 16, 18, 19, 22, 25,
    1.5875, 3.175, 4.7625, 6.35, 9.525, 12.7, 15.875, 19.05,
)  # fmt: skip

DEFAULT_HARDWARE: tuple[tuple[str, float, float, float], ...] = (
    ("M2.5", 2.9, 5.0, 2.0),
    ("M3", 3.4, 5.5, 2.4),
    ("M4", 4.5, 7.0, 3.2),
    ("M5", 5.5, 8.0, 4.7),
    ("M6", 6.6, 10.0, 5.2),
)


def default_hardware() -> list[Screw]:
    return [Screw(size=s, clearance=c, nut_af=af, nut_t=nt) for s, c, af, nt in DEFAULT_HARDWARE]


class Project(Model):
    """The complete project model (SPEC §11.4)."""

    slotfit: Literal[1] = 1
    source: Source = Field(default_factory=Source)
    templates: Annotated[Templates, ADVANCED] = Field(default_factory=Templates)
    units: Literal["auto", "mm", "cm", "in", "px96", "px90", "px72", "scale"] = "auto"
    scale: Annotated[float, ADVANCED] = Field(1.0, gt=0, description="Used when units is scale")
    import_: Annotated[ImportSettings, ADVANCED] = Field(default_factory=ImportSettings, alias="import")
    layers: Annotated[list[LayerRule], ADVANCED] = Field(default_factory=list)
    repair: Annotated[RepairSettings, ADVANCED] = Field(default_factory=RepairSettings)
    tolerances: Tolerances = Field(default_factory=Tolerances)
    detect: Annotated[DetectSettings, ADVANCED] = Field(default_factory=DetectSettings)
    groups: list[Group] = Field(default_factory=list)
    parts: Annotated[list[PartSheet], ADVANCED] = Field(default_factory=list)
    machine: Machine = Field(default_factory=Machine)
    features: Annotated[list[FeatureOverride], ADVANCED] = Field(default_factory=list)
    manual: Annotated[list[ManualFeature], ADVANCED] = Field(default_factory=list)
    corners: Annotated[list[CornerOverride], ADVANCED] = Field(default_factory=list)
    export: Annotated[ExportSettings, ADVANCED] = Field(default_factory=ExportSettings)
    stock: Annotated[list[float], ADVANCED] = Field(default_factory=lambda: list(DEFAULT_STOCK))
    hardware: Annotated[list[Screw], ADVANCED] = Field(default_factory=default_hardware)

    def template_settings(self) -> FingerBoxSettings | TraySettings | EggCrateSettings | TabBoxSettings:
        name = self.source.template
        if not name:
            raise ValueError("source.template is empty")
        settings: FingerBoxSettings | TraySettings | EggCrateSettings | TabBoxSettings = getattr(self.templates, name)
        return settings

    def feature_override(self, key: str) -> FeatureOverride | None:
        return next((f for f in self.features if f.key == key), None)

    def screw(self, size: str) -> Screw | None:
        return next((s for s in self.hardware if s.size == size), None)


def group_dump(group: Group) -> dict[str, Any]:
    """A group as YAML data with the ``fit: 0.12`` short form for custom fits."""
    data = group.model_dump(exclude_defaults=True)
    if group.fit == "custom":
        data["fit"] = group.clearance
        data.pop("clearance", None)
    return data


def project_dump(project: Project) -> dict[str, Any]:
    """Only values that differ from the defaults, after the first key ``slotfit: 1`` (SPEC §11.1)."""
    data = project.model_dump(exclude_defaults=True)
    data.pop(FORMAT_KEY, None)
    if project.groups:
        data["groups"] = [group_dump(g) for g in project.groups]
    if "hardware" in data:
        data["hardware"] = [s.model_dump() for s in project.hardware]
    if "manual" in data:
        data["manual"] = [m.model_dump() for m in project.manual]
    return {FORMAT_KEY: FORMAT_VERSION, **data}


def is_near_stock(value: float, stock: list[float]) -> list[float]:
    """Stock thicknesses that ``value`` is near (within max(0.1 mm, 3 %), SPEC §11.3), nearest first."""
    near = [s for s in stock if abs(value - s) <= max(0.1, 0.03 * s)]
    return sorted(near, key=lambda s: (abs(value - s), s))


def load_project(text: str, filename: str) -> Project:
    """Read a project file; a file without ``slotfit: 1`` is refused (SPEC §11.1). Raises SettingsError."""
    from slotfit.forms.storage import load_model

    return load_model(Project, text, filename, FORMAT_KEY, FORMAT_VERSION)


def dump_project(project: Project) -> str:
    from slotfit.forms.storage import dump_yaml

    return dump_yaml(project_dump(project))
