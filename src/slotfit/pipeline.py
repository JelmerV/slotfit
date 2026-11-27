"""The one pipeline the CLI and the GUI share (SPEC §12.1): analyse (read → repair → detect), apply, export."""

from __future__ import annotations

import hashlib
import pickle
from array import array
from collections import Counter, OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass, field

from slotfit.adjust.regen import ContourMoves
from slotfit.cache import SessionCache
from slotfit.check import CheckSettings
from slotfit.corners import Applied, CornerId, CornerSettings, Remembered, normalise
from slotfit.detect import Detection, detect, thickness_at
from slotfit.detect.units import UnitGuess, guess
from slotfit.geom import Line, Segment
from slotfit.importers import ImportOptions, apply_units, read_file
from slotfit.importers.base import RawDrawing
from slotfit.model import Drawing, Feature, Offer, Part, Problem, RepairRecord
from slotfit.repair import RepairResult, repair
from slotfit.settings import Group, Project
from slotfit.workers import check_cancel, stage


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
    reliefs: dict[CornerId, Remembered] = field(default_factory=dict)  # reliefs found in the file (§4.4)


def import_options(project: Project, cache: SessionCache | None = None, public: bool = False) -> ImportOptions:
    return ImportOptions(
        public=public,
        page=project.import_.page,
        curve_tolerance=project.tolerances.curve_tolerance,
        flat_angle=project.import_.flat_angle,
        flat_distance=project.import_.flat_distance,
        part_spacing=project.import_.part_spacing,
        cache=cache,
    )


def _stage_key(*parts: object) -> str:
    return hashlib.sha256(repr(parts).encode("utf-8")).hexdigest()


def stage_keys(data: bytes, name: str, project: Project) -> tuple[str, str, str]:
    """The keys of the read, repair and detect stages (SPEC §12.1): each stage's own inputs plus the previous key."""
    tol = project.tolerances.resolved()
    imp = project.import_
    read = _stage_key(
        "read",
        hashlib.sha256(data).hexdigest(),
        name.lower().rsplit(".", 1)[-1],
        imp.page,
        tol.curve_tolerance,
        imp.flat_angle,
        imp.flat_distance,
        imp.part_spacing,
        project.units,
        project.scale,
        [r.model_dump_json() for r in project.layers],
    )
    rep = _stage_key(
        "repair",
        read,
        project.repair.model_dump_json(),
        tol.min_segment,
        tol.dedupe_distance,
        tol.straighten_tolerance,
        tol.arc_fit_tolerance,
        tol.angle_snap,
        tol.join_tolerance,
        tol.max_gap,
    )
    det = _stage_key(
        "detect",
        rep,
        project.detect.model_dump_json(),
        [m.model_dump_json() for m in project.manual],
        list(project.stock),
        [h.model_dump_json() for h in project.hardware],
        [(g.name, g.design, g.design_gap) for g in project.groups],
        repr(tol),
    )
    return read, rep, det


def analyse(data: bytes, name: str, project: Project, cache: SessionCache | None = None, public: bool = False) -> Analysis:
    """Read, repair and detect a design file. With a session cache, a stage re-runs only when its inputs changed.
    ``public``: the online server (converter formats unavailable)."""
    a = _analyse(data, name, project, cache, public)
    digest = hashlib.sha256(data).hexdigest()
    if project.source.sha256 and project.source.sha256 != digest:
        a.problems = [
            *a.problems,
            Problem(
                severity="warning",
                code="source_changed",
                message=f"the project was saved for another file ({project.source.file or 'sha256 '}"
                f"{'' if project.source.file else project.source.sha256[:12]}); its overrides are matched by key",
            ),
        ]
    return a


def _analyse(data: bytes, name: str, project: Project, cache: SessionCache | None, public: bool) -> Analysis:
    k_read, k_rep, k_det = stage_keys(data, name, project)
    if cache is not None:
        hit = cache.stages.get(k_det)
        if isinstance(hit, Analysis):
            return _copy_analysis(hit)
    stage("read")
    raw = cache.stages.get(k_read) if cache is not None else None
    if not isinstance(raw, RawDrawing):
        raw = apply_units(read_file(data, name, import_options(project, cache, public)), project.units, project.scale)
        if cache is not None:
            cache.stages.put(k_read, raw)
    stage("repair")
    rep = cache.stages.get(k_rep) if cache is not None else None
    if not isinstance(rep, RepairResult):
        rep = repair(raw, project)
        if cache is not None:
            cache.stages.put(k_rep, rep)
    stage("detect")
    a = _detect_stage(raw, rep, name, project)
    check_cancel()
    if cache is not None:
        cache.stages.put(k_det, a)
        return _copy_analysis(a)
    return a


def _copy_analysis(a: Analysis) -> Analysis:
    """A cached analysis handed out with its own features (callers may edit them)."""
    from dataclasses import replace

    return replace(a, features=[f.model_copy(deep=True) for f in a.features], offers=list(a.offers))


def _detect_stage(raw: RawDrawing, rep: RepairResult, name: str, project: Project) -> Analysis:
    bodies = [b.thickness for b in raw.bodies if not b.skipped]
    drawing, reliefs, relief_summary = normalise(rep.drawing)
    det = detect(drawing, project, bodies, set(reliefs))
    if project.manual:
        from slotfit.detect.manual import apply_manual, renumber

        det.features, manual_problems = apply_manual(drawing, det.features, det.groups, project.manual)
        renumber(drawing, det.features)
        det.problems += manual_problems
    if project.repair.keep_existing_reliefs and reliefs:
        _keep_reliefs(drawing, det.features, reliefs)
    tol = project.tolerances.resolved()
    x0, y0, x1, y1 = drawing.bbox()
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
    summary = relief_summary + list(det.summary)
    if det.groups and ug.stock_note:
        summary.insert(0, f"design thickness {det.groups[0].design:g} mm (nearest stock {ug.stock_note})")
    return Analysis(
        name=name,
        drawing=drawing,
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
        reliefs=reliefs,
    )


def _keep_reliefs(drawing: Drawing, features: list[Feature], reliefs: dict[CornerId, Remembered]) -> None:
    """repair.keep_existing_reliefs: features with a relief found at a corner are not adjusted (§4.4)."""
    from slotfit.corners import feature_corners

    parts = {p.label: p for p in drawing.parts}
    for f in features:
        part = parts.get(f.part)
        if part is None:
            continue
        if any((f.part, f.contour, k) in reliefs for k in feature_corners(f, part.contours[f.contour])):
            f.status = "not_adjustable"
            f.reason = "keeps the reliefs found in the file (repair.keep_existing_reliefs)"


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
    reliefs: list[tuple[str, Applied]] = field(default_factory=list)  # (part label, relief)
    blind: dict[str, float] = field(default_factory=dict)  # blind housings made: feature id -> depth
    adjusted: Drawing | None = None  # after regeneration, before corners and kerf (feature indices hold)

    @property
    def errors(self) -> bool:
        return any(p.severity == "error" for p in self.problems)

    @property
    def target(self) -> float:
        return self.groups[0].target_or_design() if self.groups else 0.0


@dataclass(frozen=True)
class ChunkInput:
    """Everything a part's chunk reads (SPEC §12.4): nothing outside the part and its moves."""

    part: Part
    moves: dict[int, ContourMoves]
    features: tuple[Feature, ...]
    corners: CornerSettings
    overrides: tuple[tuple[str, str], ...]  # corner key -> mode
    styles: tuple[tuple[str, str], ...]  # feature id -> corners
    remembered: tuple[tuple[tuple[int, int], Remembered], ...]
    kerf: float
    checks: CheckSettings
    blind: tuple[tuple[str, float], ...] = ()  # blind housings made on this part (§6.6): feature id -> depth

    def digest(self) -> str:
        feats = [
            (
                f.id,
                f.kind,
                f.enabled,
                f.contour,
                f.depth,
                f.roles.model_dump_json(),
                (f.position.k, f.position.on) if f.position is not None else None,
            )
            for f in self.features
        ]
        moves = sorted(
            (ci, sorted(m.disp.items()), sorted(m.trans.items()), sorted(m.rebuild.items())) for ci, m in self.moves.items()
        )
        h = hashlib.sha1()
        for c in self.part.contours:
            h.update(f"{c.kind}|{c.depth!r}|{c.layer}|{len(c.segs)}".encode())
            h.update(_segments_bytes(c.segs))
        data = pickle.dumps(
            (
                self.part.label,
                moves,
                feats,
                self.corners,
                self.overrides,
                self.styles,
                self.remembered,
                self.kerf,
                self.checks,
                self.blind,
            ),
            protocol=5,
        )
        h.update(data)
        return h.hexdigest()


def _segments_bytes(segs: list[Segment]) -> bytes:
    flat = array("d")
    for s in segs:
        if isinstance(s, Line):
            flat.extend((0.0, s.a[0], s.a[1], s.b[0], s.b[1]))
        else:
            flat.extend((1.0 if s.ccw else 2.0, s.a[0], s.a[1], s.b[0], s.b[1], s.c[0], s.c[1]))
    return flat.tobytes()


@dataclass
class ChunkOutput:
    part: Part  # final: regenerated, relieved, kerf-compensated
    regenerated: Part
    applied: list[Applied]
    problems: list[Problem]
    lobes: dict[str, float]  # mortise/housing id -> how far its hidden reliefs reach beyond its ends
    kerf_fallbacks: int = 0
    features: list[Feature] = field(default_factory=list)  # the part's features as they are now (blind housings)


def run_chunk(inp: ChunkInput) -> ChunkOutput:
    """One part's chunk: regenerate (and make its blind housings) → corners → kerf → the part's own checks (a pure
    function of its input)."""
    from slotfit.adjust import regenerate_part
    from slotfit.adjust.blind import convert
    from slotfit.check import contour_checks, feature_checks
    from slotfit.corners import plan_part, relieve, tbone_depth
    from slotfit.kerf import apply_kerf

    regenerated, feats = convert(
        regenerate_part(inp.part, inp.moves, inp.corners.min_segment), list(inp.features), dict(inp.blind)
    )
    remembered = dict(inp.remembered)
    plans, problems = plan_part(
        regenerated, feats, inp.corners, dict(inp.overrides), remembered, dict(inp.styles), designed=inp.part
    )
    relieved = relieve(regenerated, plans, inp.corners, remembered)
    problems += relieved.problems
    final, fallbacks, kept = apply_kerf(relieved.part, inp.kerf)
    for ci in kept:
        problems.append(
            Problem(
                severity="warning",
                code="kerf_too_small",
                message=f"{inp.part.label}: contour {ci} is smaller than the kerf and is left as drawn",
                part=inp.part.label,
            )
        )
    problems += contour_checks(final, inp.part.label)
    problems += feature_checks(regenerated, feats, inp.checks)
    kinds = {f.id: f.kind for f in feats}
    lobes: dict[str, float] = {}
    for pl in plans:
        if pl.style == "tbone" and kinds.get(pl.feature) in ("mortise", "housing"):
            lobes[pl.feature] = max(lobes.get(pl.feature, 0.0), tbone_depth(inp.corners.radius, pl.u))
    return ChunkOutput(final, regenerated, relieved.applied, problems, lobes, fallbacks, feats)


_CHUNKS: OrderedDict[str, ChunkOutput] = OrderedDict()
CHUNK_CACHE_SIZE = 8192


def cached_chunk(inp: ChunkInput, cache: SessionCache | None = None) -> ChunkOutput:
    """``run_chunk`` cached by the digest of its input, so an edit re-runs only the chunks whose input changed. With a
    session cache the chunks are kept there (online, nothing is shared between sessions)."""
    key = inp.digest()
    if cache is not None:
        found = cache.chunks.get(key)
        if isinstance(found, ChunkOutput):
            return found
        out = run_chunk(inp)
        cache.chunks.put(key, out)
        return out
    hit = _CHUNKS.get(key)
    if hit is not None:
        _CHUNKS.move_to_end(key)
        return hit
    out = run_chunk(inp)
    _CHUNKS[key] = out
    if len(_CHUNKS) > CHUNK_CACHE_SIZE:
        _CHUNKS.popitem(last=False)
    return out


def apply(analysis: Analysis, project: Project, cache: SessionCache | None = None) -> Result:
    """Adjust the analysed design to the project's groups, machine and overrides, then relieve corners, compensate
    kerf and check (SPEC §6, §7), part by part."""
    from slotfit.adjust import adjust, effective_groups, own_group
    from slotfit.check import CheckSettings, count_check, overlap_check, shoulder_check

    tol = project.tolerances.resolved()
    machine = project.machine
    cs = CornerSettings.of(machine, project.repair.keep_existing_reliefs, tol.min_segment)
    kerf = machine.kerf if machine.process == "laser" else 0.0
    groups = effective_groups(analysis.groups, project)
    overrides = {o.key: o.mode for o in project.corners if o.key}
    by_key = {o.key: o for o in project.features if o.key}
    styles = {f.id: by_key[f.key].corners for f in analysis.features if f.key in by_key and by_key[f.key].corners != "group"}
    remembered: dict[str, list[tuple[tuple[int, int], Remembered]]] = {}
    for (label, ci, k), r in sorted(analysis.reliefs.items(), key=lambda kv: kv[0]):
        remembered.setdefault(label, []).append(((ci, k), r))

    def chunk(part: Part, moves: dict[int, ContourMoves], feats: list[Feature], blind: dict[str, float]) -> ChunkOutput:
        check_cancel()  # a newer edit (or the online step limit) stops this run at the next chunk
        g = own_group(project, groups, part.label)
        target = g.target_or_design() if g is not None else 0.0
        checks = CheckSettings(
            min_web=tol.web(target) if target > 0 else tol.web(0.0),
            router=machine.process == "router",
            tool_diameter=machine.tool_diameter,
            own_target=target,
        )
        ids = {f.id for f in feats}
        inp = ChunkInput(
            part=part,
            moves=moves,
            features=tuple(feats),
            corners=cs,
            overrides=tuple(sorted(overrides.items())) if overrides else (),
            styles=tuple(sorted((k, v) for k, v in styles.items() if k in ids)),
            remembered=tuple(remembered.get(part.label, [])),
            kerf=kerf,
            checks=checks,
            blind=tuple(sorted(blind.items())),
        )
        return cached_chunk(inp, cache)

    stage("apply")
    adj = adjust(analysis.drawing, analysis.features, analysis.groups, project, run_chunk=chunk)
    check_cancel()
    problems = list(analysis.problems) + adj.problems + _unmatched_corners(analysis.drawing, overrides)
    reliefs: list[tuple[str, Applied]] = []
    lobes: dict[str, float] = {}
    fallbacks = 0
    regenerated_parts = []
    now: dict[str, Feature] = {}  # features as their chunk left them (blind housings change kind and contour)
    for part in adj.drawing.parts:
        out = adj.chunks.get(part.label)
        if not isinstance(out, ChunkOutput):
            regenerated_parts.append(part)
            continue
        problems += out.problems
        reliefs += [(part.label, a) for a in out.applied]
        lobes.update(out.lobes)
        fallbacks += out.kerf_fallbacks
        regenerated_parts.append(out.regenerated)
        now.update({f.id: f for f in out.features})
    features = [now.get(f.id, f) for f in adj.features]
    adjusted = Drawing(
        parts=regenerated_parts,
        loose=adj.drawing.loose,
        passthrough=adj.drawing.passthrough,
        units=adj.drawing.units,
        scale=adj.drawing.scale,
        format=adj.drawing.format,
    )
    by_id = {f.id: f for f in analysis.features}
    became = Counter(by_id[fid].kind for fid in adj.blind if fid in by_id)  # mortises lose a hole, all gain a pocket
    problems += count_check(analysis.drawing, adj.drawing, (0, -became["mortise"], len(adj.blind), 0))
    problems += overlap_check(analysis.drawing, adj.drawing)
    shoulder_problems, notes = shoulder_check(adjusted, features, lobes)  # feature indices hold before reliefs
    problems += shoulder_problems
    blind_problems, blind_notes = blind_report(features, adj.blind, adj.tab_depths, machine.bottom_clearance)
    problems += blind_problems
    notes += blind_notes + nut_notes(features, groups, project)
    if fallbacks:
        notes.append(f"kerf: {fallbacks} contour(s) crossed themselves when offset and were buffered instead")
    return Result(
        analysis=analysis,
        project=project,
        drawing=adj.drawing,
        features=features,
        groups=adj.groups,
        problems=problems,
        repairs=list(analysis.repairs) + adj.repairs,
        after=dict(adj.after),
        notes=notes,
        reliefs=reliefs,
        adjusted=adjusted,
        blind=dict(adj.blind),
    )


def _unmatched_corners(drawing: Drawing, overrides: Mapping[str, str]) -> list[Problem]:
    """A corner override whose key matches no concave corner of the design is reported (§5.5)."""
    if not overrides:
        return []
    from slotfit.corners import concave_corners, corner_key

    found: set[str] = set()
    for p in drawing.parts:
        box = p.bbox()
        for c in p.contours:
            found.update(corner_key(box, c.segs[k].b) for k in concave_corners(c))
    return [
        Problem(
            severity="warning",
            code="corner_unmatched",
            message=f"the corner override for key {key} matches no corner (the design changed?)",
        )
        for key in sorted(set(overrides) - found)
    ]


def blind_report(
    features: list[Feature], blind: dict[str, float], tab_depths: dict[str, float], bottom_clearance: float
) -> tuple[list[Problem], list[str]]:
    """Each blind housing and the tab that enters it: shortened (a mate), or a warning naming the length (§6.6)."""
    from slotfit.settings import fmt_g

    by_id = {f.id: f for f in features}
    problems: list[Problem] = []
    notes: list[str] = []
    for fid, depth in sorted(blind.items()):
        f = by_id.get(fid)
        if f is None:
            continue
        tabs = [m for m in f.mates if m in tab_depths]
        size = fmt_g(round(depth, 3))
        if tabs:
            for t in tabs:
                notes.append(
                    f"{fid} is a blind housing {size} mm deep; {t} is shortened to {fmt_g(round(tab_depths[t], 3))} mm"
                )
            continue
        tab = fmt_g(round(depth - bottom_clearance, 3))
        notes.append(f"{fid} is a blind housing {size} mm deep: shorten the tab that enters {fid} to {tab} mm")
        problems.append(
            Problem(
                severity="warning",
                code="tab_not_shortened",
                message=f"shorten the tab that enters {fid} to {tab} mm (link its mate to do it automatically)",
                part=f.part,
                feature=fid,
            )
        )
    return problems, notes


def nut_notes(features: list[Feature], groups: list[Group], project: Project) -> list[str]:
    """With keep: nut_position the screw must be longer by Δ; the report says how long (§6.7)."""
    from slotfit.settings import fmt_g

    by_group = {g.name: g for g in groups}
    out = []
    for f in features:
        ov = project.feature_override(f.key)
        g = by_group.get(f.group)
        if f.kind != "captive_nut" or ov is None or ov.keep != "nut_position" or g is None:
            continue
        delta = g.target_or_design() - g.design
        length = (ov.screw_length if ov.screw_length > 0 else f.measured.value) + delta
        size = ov.screw if ov.screw not in ("auto", "") else f.measured.screw
        out.append(f"{f.id} keeps its nut where it was: it needs {size} × {fmt_g(round(length, 2))} mm screws")
    return out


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
        opts = RenderOptions(
            original=result.analysis.drawing,
            problems=True,
            feature_drawing=result.adjusted,
            reliefs_at=[(ap.key or f"{label}.corner", list(ap.segs)) for label, ap in result.reliefs],
        )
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
