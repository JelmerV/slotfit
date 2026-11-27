"""Adjustment (SPEC §6): feature overrides by key, wall squaring, edge moves, regeneration, joints and rollback."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from slotfit.adjust.moves import Request, Settings, Table, feature_requests, link_edge_move, stay_requests
from slotfit.adjust.regen import ContourMoves, RegenFailure, regenerate
from slotfit.adjust.squaring import square_walls
from slotfit.geom import Contour
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, Drawing, Feature, Part, Problem, RepairRecord
from slotfit.settings import FeatureOverride, Group, Project, Screw, fmt_g

MAX_ROUNDS = 64


class ChunkFailure(Exception):
    """Regeneration failed on some contours of a part: (contour, segments, reason) for each."""

    def __init__(self, failures: list[tuple[int, list[int], str]]) -> None:
        super().__init__("; ".join(f[2] for f in failures))
        self.failures = failures


class ChunkOut(Protocol):
    @property
    def part(self) -> Part: ...


ChunkRunner = Callable[[Part, dict[int, ContourMoves], list[Feature], dict[str, float]], ChunkOut]


@dataclass
class Regenerated:
    part: Part


def regenerate_part(part: Part, moves: dict[int, ContourMoves], min_segment: float) -> Part:
    """The part's contours after their edge moves (SPEC §6.8); ChunkFailure names every contour that failed."""
    contours: list[Contour] = []
    failures: list[tuple[int, list[int], str]] = []
    for ci, c in enumerate(part.contours):
        m = moves.get(ci)
        if m is None:
            contours.append(c)
            continue
        try:
            contours.append(regenerate(c, m, min_segment))
        except RegenFailure as exc:
            failures.append((ci, exc.segments, exc.reason))
            contours.append(c)
    if failures:
        raise ChunkFailure(failures)
    return Part(part.label, contours, part.valid, part.invalid_reason, part.invalid_at, part.body, part.thickness)


@dataclass
class After:
    value: float  # new width or depth [mm]
    status: str  # adjusted | skipped | rolled back | unchanged


@dataclass
class Adjusted:
    drawing: Drawing
    features: list[Feature]
    groups: list[Group]
    problems: list[Problem] = field(default_factory=list)
    repairs: list[RepairRecord] = field(default_factory=list)
    after: dict[str, After] = field(default_factory=dict)
    moves: dict[tuple[str, int], ContourMoves] = field(default_factory=dict)
    chunks: dict[str, ChunkOut] = field(default_factory=dict)  # part label -> its chunk's output
    blind: dict[str, float] = field(default_factory=dict)  # blind housings made (§6.6): feature id -> depth
    tab_depths: dict[str, float] = field(default_factory=dict)  # tabs shortened for blind housings: id -> depth


def own_group(project: Project, groups: list[Group], label: str) -> Group | None:
    """The group of a part's own sheet: `parts[].sheet`, else the first group."""
    sheet = next((ps.sheet for ps in project.parts if ps.part == label), "")
    if sheet:
        named = next((g for g in groups if g.name == sheet), None)
        if named is not None:
            return named
    return groups[0] if groups else None


def blind_depths(
    feats: list[Feature], overrides: dict[str, FeatureOverride], groups: list[Group], project: Project
) -> dict[str, float]:
    """The mortises and slots made blind (§6.6, router only): feature id -> depth (0 = half the own sheet's target)."""
    if project.machine.process != "router":
        return {}
    out: dict[str, float] = {}
    for f in feats:
        ov = overrides.get(f.key)
        if ov is None or not ov.blind or f.kind not in ("mortise", "slot") or not f.enabled or f.status != "ok":
            continue
        g = own_group(project, groups, f.part)
        target = g.target_or_design() if g is not None else 0.0
        depth = ov.depth if ov.depth > 0 else target / 2
        if depth > 0:
            out[f.id] = depth
    return out


def effective_groups(groups: list[Group], project: Project) -> list[Group]:
    """The analysed groups with the project's apply-stage settings of the same name (target, fit, anchors, …)."""
    out = []
    for g in groups:
        pg = next((p for p in project.groups if p.name == g.name), None)
        if pg is None:
            out.append(g.model_copy())
            continue
        data = pg.model_dump()
        data["design"], data["design_gap"] = g.design, g.design_gap
        out.append(Group.model_validate(data))
    return out


def apply_overrides(
    features: list[Feature], project: Project
) -> tuple[list[Feature], dict[str, FeatureOverride], list[Problem]]:
    feats = [f.model_copy(deep=True) for f in features]
    by_key = {o.key: o for o in project.features if o.key}
    problems: list[Problem] = []
    keys = {f.key for f in feats}
    for o in project.features:
        if o.key and o.key not in keys:
            problems.append(
                Problem(
                    severity="warning",
                    code="override_unmatched",
                    message=f"the override for feature key {o.key} matches no feature (the design changed?)",
                )
            )
    by_id = {f.id: f for f in feats}
    by_feature_key: dict[str, list[Feature]] = defaultdict(list)
    for f in feats:
        by_feature_key[f.key].append(f)
    for f in feats:
        ov = by_key.get(f.key)
        if ov is None:
            continue
        if not ov.enabled:
            f.enabled = False
        if ov.position.mode == "off" and f.position is not None:
            f.position.on = False
        elif ov.position.mode == "manual":
            from slotfit.model import PositionLink

            f.position = PositionLink(
                edge=o.position.edge, reference=o.position.reference, k=o.position.k, on=True, confidence=1.0, source="manual"
            )
    for f in feats:
        mo = by_key.get(f.key)
        if mo is None or mo.mate == "auto":
            continue
        for m in list(f.mates):
            if m in by_id and f.id in by_id[m].mates:
                by_id[m].mates.remove(f.id)
        f.mates = []
        if mo.mate != "none":
            partners = [p for p in by_feature_key.get(mo.mate, []) if p.part != f.part]
            if not partners:
                problems.append(
                    Problem(
                        severity="warning",
                        code="mate_unmatched",
                        message=f"{f.id}: the linked mate key {mo.mate} matches no feature on another part",
                        feature=f.id,
                    )
                )
            for p in partners:
                f.mates.append(p.id)
                if f.id not in p.mates:
                    p.mates.append(f.id)
    for f in feats:
        f.mates = sorted(set(f.mates))
    return feats, by_key, problems


def joints(features: list[Feature]) -> dict[str, set[str]]:
    """Each feature's joint: the features connected to it by mate links."""
    ids = {f.id for f in features}
    parent = {f.id: f.id for f in features}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for f in features:
        for m in f.mates:
            if m in ids:
                a, b = find(f.id), find(m)
                if a != b:
                    parent[max(a, b)] = min(a, b)
    groups: dict[str, set[str]] = defaultdict(set)
    for f in features:
        groups[find(f.id)].add(f.id)
    return {f.id: groups[find(f.id)] for f in features}


def adjust(
    drawing: Drawing,
    features: list[Feature],
    groups_in: list[Group],
    project: Project,
    run_chunk: ChunkRunner | None = None,
) -> Adjusted:
    """Edge moves for every feature (the pass that crosses parts), then each valid part's chunk (§12.4); a feature
    whose chunk fails rolls back its joint, and the chunks run again until none fails (unchanged ones are cached by
    the runner)."""
    groups = effective_groups(groups_in, project)
    by_group = {g.name: g for g in groups}
    feats, overrides, problems = apply_overrides(features, project)
    tol = project.tolerances.resolved()
    squared, records = square_walls(drawing, feats, tol)
    parts = {p.label: p for p in squared.parts}
    joint = joints(feats)
    by_id = {f.id: f for f in feats}

    blind = blind_depths(feats, overrides, groups, project)
    tab_depths: dict[str, float] = {}
    for f in feats:
        if f.kind == "tab":
            depths = [blind[m] for m in f.mates if m in blind]
            if depths:
                tab_depths[f.id] = min(depths) - project.machine.bottom_clearance
    new_screw: dict[str, tuple[Screw, Screw]] = {}  # captive nut id -> (old, new) screw size
    hole_radius: dict[str, float] = {}
    for f in feats:
        ov = overrides.get(f.key)
        if f.kind != "captive_nut" or ov is None or ov.screw in ("auto", "", f.measured.screw):
            continue
        old, new = project.screw(f.measured.screw), project.screw(ov.screw)
        if old is None or new is None:
            problems.append(
                Problem(
                    severity="warning",
                    code="screw_unknown",
                    message=f"{f.id}: screw size {ov.screw} is not in the hardware table; the nut is kept as drawn",
                    part=f.part,
                    feature=f.id,
                )
            )
            continue
        new_screw[f.id] = (old, new)
        if f.hole:
            hole_radius[f.hole] = new.clearance / 2

    def settings(f: Feature) -> Settings | None:
        g = by_group.get(f.group)
        if g is None:
            return None
        screws = new_screw.get(f.id)
        return Settings(
            group=g,
            process=project.machine.process,
            machine=project.machine,
            override=overrides.get(f.key),
            tab_depth=tab_depths.get(f.id),
            hole_radius=hole_radius.get(f.id),
            screw=screws[1] if screws else None,
            old_screw=screws[0] if screws else None,
        )

    skipped: set[str] = set()
    for f in feats:
        part = parts.get(f.part)
        if not f.enabled or f.status != "ok" or part is None or not part.valid or settings(f) is None:
            skipped |= joint[f.id]
    user_off = {f.id for f in feats if not f.enabled}
    withdrawn: dict[str, str] = {}  # feature -> reason
    result_parts: dict[str, Part] = {}
    moves: dict[tuple[str, int], ContourMoves] = {}
    chunks: dict[str, ChunkOut] = {}
    by_part: dict[str, list[Feature]] = defaultdict(list)
    for f in feats:
        by_part[f.part].append(f)

    def default_chunk(part: Part, pm: dict[int, ContourMoves], _feats: list[Feature], _blind: dict[str, float]) -> ChunkOut:
        return Regenerated(regenerate_part(part, pm, tol.min_segment))

    runner = run_chunk or default_chunk
    for _ in range(MAX_ROUNDS):
        active = [f for f in feats if f.id not in skipped and f.id not in withdrawn]
        active_ids = {f.id for f in active}
        table = Table()
        for f in feats:
            if f.id in withdrawn:
                for r in stay_requests(f, parts[f.part]):
                    table.add(r)
        for f in active:  # phase A: depth features and the edges that keep_inside links move
            s = settings(f)
            assert s is not None
            if f.kind in DEPTH_KINDS:
                for r in feature_requests(f, parts[f.part], s, table):
                    table.add(r)
            edge = link_edge_move(f, s)
            if edge is not None:
                table.add(edge)
        for f in active:  # phase B: width features, holes and captive nuts, placed from the moved edges
            s = settings(f)
            assert s is not None
            if f.kind not in DEPTH_KINDS:
                for r in feature_requests(f, parts[f.part], s, table):
                    table.add(r)
        failed: dict[str, str] = {}
        for a, b, key in table.conflicts:
            for fid, other in ((a, b), (b, a)):
                if fid in by_id and fid not in withdrawn:
                    failed[fid] = f"it and {other} ask one edge of {key[0]} to move differently"
        if not failed:
            moves = _contour_moves(table)
            result_parts = {}
            chunks = {}
            per_part: dict[str, dict[int, ContourMoves]] = defaultdict(dict)
            for (label, ci), m in moves.items():
                per_part[label][ci] = m
            for part in squared.parts:
                if not part.valid:
                    result_parts[part.label] = part
                    continue
                own = by_part.get(part.label, [])
                active_blind = {f.id: blind[f.id] for f in own if f.id in blind and f.id in active_ids}
                try:
                    out = runner(part, per_part.get(part.label, {}), own, active_blind)
                except ChunkFailure as exc:
                    for ci, segs, reason in exc.failures:
                        for fid in _blame(table, part.label, ci, segs, feats):
                            if fid not in withdrawn:
                                failed[fid] = f"a wall of {fid} is shorter than the move ({reason})"
                    continue
                chunks[part.label] = out
                result_parts[part.label] = out.part
        if not failed:
            break
        for fid, reason in failed.items():
            for member in joint[fid]:
                withdrawn.setdefault(member, reason)
    out_drawing = Drawing(
        parts=[result_parts.get(p.label, p) for p in squared.parts],
        loose=squared.loose,
        passthrough=squared.passthrough,
        units=squared.units,
        format=squared.format,
    )
    after: dict[str, After] = {}
    for f in feats:
        s = settings(f)
        if f.id in withdrawn:
            f.status = "not_adjustable"
            f.reason = withdrawn[f.id]
            after[f.id] = After(f.measured.value, "rolled back")
        elif f.id in skipped:
            after[f.id] = After(f.measured.value, "skipped")
        elif s is not None and f.kind in WIDTH_KINDS:
            after[f.id] = After(s.target + s.clearance(), "adjusted")
        elif s is not None and f.kind in DEPTH_KINDS:
            after[f.id] = After(tab_depths.get(f.id, s.target + s.group.depth_offset), "adjusted")
        else:
            after[f.id] = After(f.measured.value, "adjusted")
    problems += _joint_problems(feats, joint, withdrawn, skipped, user_off, by_group)
    links_off = [f.id for f in feats if f.position is not None and not f.position.on]
    if links_off:
        problems.append(
            Problem(
                severity="warning",
                code="links_off",
                message="position links that are off: " + ", ".join(links_off),
                features=links_off,
            )
        )
    return Adjusted(
        drawing=out_drawing,
        features=feats,
        groups=groups,
        problems=problems,
        repairs=records,
        after=after,
        moves=moves,
        chunks=chunks,
        blind={fid: d for fid, d in blind.items() if fid not in withdrawn and fid not in skipped},
        tab_depths={fid: d for fid, d in tab_depths.items() if fid not in withdrawn and fid not in skipped},
    )


def _contour_moves(table: Table) -> dict[tuple[str, int], ContourMoves]:
    out: dict[tuple[str, int], ContourMoves] = defaultdict(ContourMoves)
    for (part, ci, k), r in table.items.items():
        m = out[(part, ci)]
        if r.rebuild is not None:
            m.rebuild[k] = r.rebuild
        elif r.trans is not None:
            m.trans[k] = r.trans
        else:
            m.disp[k] = r.disp
        if r.radius is not None:
            m.radius[k] = r.radius
    return dict(out)


def _blame(table: Table, part: str, ci: int, segs: list[int], feats: list[Feature]) -> set[str]:
    """Features whose moves or roles touch the failed segments or their neighbours."""
    touched = set(segs) | {s + 1 for s in segs} | {s - 1 for s in segs}
    out = {
        r.feature
        for (p, c, k), r in table.items.items()
        if p == part and c == ci and k in touched and (r.disp or r.trans or r.rebuild is not None)
    }
    for f in feats:
        if (
            f.part == part
            and f.contour == ci
            and set(f.roles.all()) & set(segs)
            and f.id in {r.feature for r in table.items.values()}
        ):
            out.add(f.id)
    return out


def _joint_problems(
    feats: list[Feature],
    joint: dict[str, set[str]],
    withdrawn: dict[str, str],
    skipped: set[str],
    user_off: set[str],
    groups: dict[str, Group],
) -> list[Problem]:
    out: list[Problem] = []
    seen: set[frozenset[str]] = set()
    by_id = {f.id: f for f in feats}
    for f in feats:
        members = frozenset(joint[f.id])
        if members in seen:
            continue
        if f.id in withdrawn:
            seen.add(members)
            ids = sorted(members)
            g = groups.get(f.group)
            design = fmt_g(round(g.design, 3)) if g else "?"
            target = fmt_g(round(g.target_or_design(), 3)) if g else "?"
            names = " and ".join(ids) if len(ids) <= 2 else ", ".join(ids[:-1]) + " and " + ids[-1]
            verb = "kept their" if len(ids) > 1 else "kept its"
            msg = f"{names} {verb} {design} mm geometry because {withdrawn[f.id]}: they will not fit {target} mm sheet"
            out.append(Problem(severity="error", code="rolled_back", message=msg, part=f.part, feature=f.id, features=ids))
            if len(ids) == 1:
                out.append(_no_mate(f))
        elif f.id in skipped:
            seen.add(members)
            ids = sorted(members)
            off = sorted(members & user_off)
            reason = (
                "switched off"
                if off
                else ("ambiguous" if any(by_id[i].status == "ambiguous" for i in ids) else "not adjustable")
            )
            out.append(
                Problem(
                    severity="warning",
                    code="skipped",
                    message=f"skipped ({reason}): " + ", ".join(ids),
                    part=f.part,
                    feature=f.id,
                    features=ids,
                )
            )
            if len(ids) == 1:
                out.append(_no_mate(f))
    return out


def _no_mate(f: Feature) -> Problem:
    return Problem(
        severity="warning",
        code="no_mate",
        message=f"{f.id} has no mate: its partner on another part may have been adjusted; link it to keep the joint together",
        part=f.part,
        feature=f.id,
    )


_ = (math, Request)
