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


# --------------------------------------------------------------------------------------------------------------------
# Apply and export


@dataclass
class Result:
    """A design re-fitted to the user's sheet and machine (SPEC §6, §7)."""

    analysis: Analysis
    project: Project
    drawing: Drawing
    features: list[Feature]
    groups: list[Group]
    problems: list[Problem] = field(default_factory=list)
    repairs: list[RepairRecord] = field(default_factory=list)
    after: dict[str, object] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def errors(self) -> bool:
        return any(p.severity == "error" for p in self.problems)

    @property
    def target(self) -> float:
        return self.groups[0].target_or_design() if self.groups else 0.0


def apply(analysis: Analysis, project: Project) -> Result:
    """Adjust the analysed design to the project's groups, machine and overrides."""
    from slotfit.adjust import adjust

    adj = adjust(analysis.drawing, analysis.features, analysis.groups, project)
    problems = list(analysis.problems) + adj.problems
    return Result(
        analysis=analysis,
        project=project,
        drawing=adj.drawing,
        features=adj.features,
        groups=adj.groups,
        problems=problems,
        repairs=list(analysis.repairs) + adj.repairs,
        after=dict(adj.after),
    )


def output_format(project: Project, analysis: Analysis) -> str:
    fmt = project.export.format
    if fmt != "same":
        return fmt
    if analysis.template:
        return "svg"
    return analysis.raw.format if analysis.raw is not None and analysis.raw.format in ("dxf", "svg") else "dxf"


def result_project(result: Result) -> Project:
    """The project file that repeats this conversion: the groups as detected and set, everything else as given."""
    p = result.project.model_copy(deep=True)
    p.groups = [g.model_copy() for g in result.groups]
    return p


def export(result: Result, stem: str, fmt: str = "") -> dict[str, bytes]:
    """Every output file of a fitted design, by name (SPEC §2.1 output names, §8)."""
    from slotfit.exporters import resolve_preset, write
    from slotfit.render import RenderOptions, render
    from slotfit.report import result_report
    from slotfit.settings import dump_project, fmt_g

    project = result.project
    fmt = fmt or output_format(project, result.analysis)
    names = resolve_preset(project.export, project.machine.process)
    base = f"{stem}-{fmt_g(round(result.target, 4))}mm"
    out: dict[str, bytes] = {}
    drawing = merged_shared(result.drawing) if project.export.merge_shared_lines else result.drawing
    if project.export.one_file_per_part:
        for part in result.drawing.parts:
            out[f"{base}/{part.label}.{fmt}"] = write(single_part(result.drawing, part.label), fmt, names)
    else:
        out[f"{base}.{fmt}"] = write(drawing, fmt, names)
    if project.export.report:
        out[f"{base}.report.md"] = result_report(result, names).encode("utf-8")
    if project.export.compare:
        opts = RenderOptions(original=result.analysis.drawing, problems=True)
        out[f"{base}.compare.svg"] = render(result.drawing, result.features, result.problems, opts).encode("utf-8")
    if project.export.project:
        out[f"{stem}.slotfit.yaml"] = dump_project(result_project(result)).encode("utf-8")
    return out


def single_part(drawing: Drawing, label: str) -> Drawing:
    """One part moved so its bounding box starts at (0, 0), for CAM and nesting software (SPEC §8.3)."""
    from slotfit.geom import Contour
    from slotfit.model import Part

    part = drawing.part(label)
    x0, y0, _, _ = part.bbox()
    moved = Part(
        part.label, [Contour([s.translated((-x0, -y0)) for s in c.segs], c.kind, c.depth, c.layer) for c in part.contours]
    )
    return Drawing(parts=[moved])


def merged_shared(drawing: Drawing) -> Drawing:
    """Edges that two parts share and that are still identical are written once (common-line cutting)."""
    from slotfit.geom import segment_key
    from slotfit.model import LooseChain

    seen: set[tuple[object, ...]] = set()
    dup: set[tuple[object, ...]] = set()
    for p in drawing.parts:
        for c in p.contours:
            for s in c.segs:
                k = segment_key(s, 6)
                (dup if k in seen else seen).add(k)
    if not dup:
        return drawing
    written: set[tuple[object, ...]] = set()
    parts = []
    loose = list(drawing.loose)
    from slotfit.model import Part

    for p in drawing.parts:
        keep = []
        for c in p.contours:
            if not any(segment_key(s, 6) in dup for s in c.segs):
                keep.append(c)
                continue
            for s in c.segs:  # contours with a shared edge are written as single segments, the shared ones once
                k = segment_key(s, 6)
                if k in dup:
                    if k in written:
                        continue
                    written.add(k)
                loose.append(LooseChain([s], c.layer))
        if keep:
            parts.append(Part(p.label, keep))
    return Drawing(parts=parts, loose=loose, passthrough=drawing.passthrough)
