"""The one pipeline the CLI and the GUI share (SPEC §12.1): analyse (read → repair → detect), apply, export."""

from __future__ import annotations

from dataclasses import dataclass, field

from slotfit.cache import SessionCache
from slotfit.detect import Detection, detect, thickness_at
from slotfit.detect.units import UnitGuess, guess
from slotfit.importers import ImportOptions, apply_units, read_file
from slotfit.importers.base import RawDrawing
from slotfit.model import Drawing, Feature, Offer, Problem, RepairRecord
from slotfit.repair import RepairResult, repair
from slotfit.settings import Group, Project


@dataclass
class Analysis:
    """Everything known about a design before the user's sheet and machine settings are applied."""

    name: str
    drawing: Drawing
    groups: list[Group]
    features: list[Feature]
    raw: RawDrawing | None = None
    repairs: list[RepairRecord] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    detection: Detection | None = None
    repair: RepairResult | None = None
    units: UnitGuess | None = None
    template: str = ""
    names: dict[str, str] = field(default_factory=dict)  # part label -> template part name


def import_options(project: Project, cache: SessionCache | None = None) -> ImportOptions:
    return ImportOptions(
        page=project.import_.page,
        curve_tolerance=project.tolerances.curve_tolerance,
        flat_angle=project.import_.flat_angle,
        flat_distance=project.import_.flat_distance,
        part_spacing=project.import_.part_spacing,
        cache=cache,
    )


def analyse(data: bytes, name: str, project: Project, cache: SessionCache | None = None) -> Analysis:
    """Read, repair and detect a design file."""
    raw = apply_units(read_file(data, name, import_options(project, cache)), project.units, project.scale)
    rep = repair(raw, project)
    bodies = [b.thickness for b in raw.bodies if not b.skipped]
    det = detect(rep.drawing, project, bodies)
    tol = project.tolerances.resolved()
    x0, y0, x1, y1 = rep.drawing.bbox()
    longest = max(x1 - x0, y1 - y0)
    ug = guess(
        raw.units,
        raw.format == "step",
        lambda k: thickness_at(det.measures, project, k),
        longest,
        project.stock,
        tol.size_min,
        tol.size_max,
    )
    offers = list(rep.offers)
    if ug.offer is not None and project.units == "auto":
        offers.insert(0, ug.offer)
    offers.extend(det.offers)
    warnings = list(raw.warnings) + ug.warnings + det.warnings
    summary = list(det.summary)
    if det.groups and ug.stock_note:
        summary.insert(0, f"design thickness {det.groups[0].design:g} mm (nearest stock {ug.stock_note})")
    return Analysis(
        name=name,
        drawing=rep.drawing,
        groups=det.groups,
        features=det.features,
        raw=raw,
        repairs=rep.records,
        offers=offers,
        problems=rep.problems + det.problems,
        warnings=warnings,
        summary=summary,
        detection=det,
        repair=rep,
        units=ug,
    )


def analyse_template(project: Project) -> Analysis:
    """A template's drawing and features, known exactly (SPEC §4.5): detection is skipped."""
    from slotfit.templates import generate

    res = generate(project)
    settings = project.template_settings()
    t = settings.thickness
    group = Group(name=res.features[0].group if res.features else f"{t:g} mm sheet", design=t, design_gap=t)
    for pg in project.groups:
        if pg.name == group.name:
            data = pg.model_dump()
            data["design"], data["design_gap"] = t, t
            group = Group.model_validate(data)
    return Analysis(
        name=project.source.template,
        drawing=res.drawing,
        groups=[group],
        features=res.features,
        template=project.source.template,
        names=res.names,
    )
