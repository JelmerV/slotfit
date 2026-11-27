"""The design thickness estimate (SPEC §5.2): clusters, fit pairing, scores and thickness groups."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from slotfit.detect.measures import Measure
from slotfit.settings import DetectSettings, Group, Project, ResolvedTolerances, fmt_g, is_near_stock

BOTH_KINDS_BONUS = 1.5
STOCK_BONUS = 1.1
BODY_BONUS = 2.0
MIN_FIT_PAIRING = 0.3  # [mm] fit_pairing 0 = max(0.3 mm, 2 × cluster_bandwidth)
NAME_DIGITS = 4


@dataclass
class Cluster:
    gaps: list[float] = field(default_factory=list)
    steps: list[float] = field(default_factory=list)
    design: float = 0.0
    design_gap: float = 0.0
    score: float = 0.0
    near_stock: list[float] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.gaps) + len(self.steps)

    @property
    def value(self) -> float:
        return statistics.median(self.gaps + self.steps)


def group_name(design: float) -> str:
    return f"{fmt_g(round(design, NAME_DIGITS))} mm sheet"


def cluster(measures: list[Measure], tol: ResolvedTolerances) -> list[Cluster]:
    vals = sorted((m.value, m.kind) for m in measures if tol.thickness_min <= m.value <= tol.thickness_max)
    out: list[Cluster] = []
    prev = None
    for v, kind in vals:
        if prev is None or v - prev > tol.cluster_bandwidth:
            out.append(Cluster())
        (out[-1].gaps if kind == "gap" else out[-1].steps).append(v)
        prev = v
    for c in out:
        c.design = statistics.median(c.steps) if c.steps else statistics.median(c.gaps)
        c.design_gap = statistics.median(c.gaps) if c.gaps else c.design
    return out


def pair(clusters: list[Cluster], tol: ResolvedTolerances, settings: DetectSettings) -> list[Cluster]:
    """Gap-only and step-only clusters whose values differ by at most fit_pairing become one (closest pairs first)."""
    limit = settings.fit_pairing if settings.fit_pairing > 0 else max(MIN_FIT_PAIRING, 2 * tol.cluster_bandwidth)
    gaps = [c for c in clusters if c.gaps and not c.steps]
    steps = [c for c in clusters if c.steps and not c.gaps]
    cands = sorted(
        (
            (abs(g.value - s.value), gi, si)
            for gi, g in enumerate(gaps)
            for si, s in enumerate(steps)
            if abs(g.value - s.value) <= limit
        ),
        key=lambda t: t,
    )
    used_g: set[int] = set()
    used_s: set[int] = set()
    merged: list[Cluster] = []
    for _, gi, si in cands:
        if gi in used_g or si in used_s:
            continue
        used_g.add(gi)
        used_s.add(si)
        g, s = gaps[gi], steps[si]
        merged.append(
            Cluster(
                gaps=list(g.gaps), steps=list(s.steps), design=statistics.median(s.steps), design_gap=statistics.median(g.gaps)
            )
        )
    rest = [c for c in clusters if not ((c in gaps and gaps.index(c) in used_g) or (c in steps and steps.index(c) in used_s))]
    return sorted(merged + rest, key=lambda c: c.design)


def score(
    clusters: list[Cluster], tol: ResolvedTolerances, stock: list[float], bodies: list[float], min_size: int
) -> list[Cluster]:
    out = []
    for c in clusters:
        if c.count < min_size:
            continue
        s = float(c.count)
        if c.gaps and c.steps:
            s *= BOTH_KINDS_BONUS
        c.near_stock = is_near_stock(c.design, stock)
        if c.near_stock:
            s *= STOCK_BONUS
        if any(abs(c.design - b) <= tol.match_tolerance(c.design) for b in bodies):
            s *= BODY_BONUS
        c.score = s
        out.append(c)
    return out


@dataclass
class Estimate:
    groups: list[Group]
    clusters: list[Cluster]  # every scored cluster, groups first
    alternatives: list[Cluster]
    group_clusters: dict[str, Cluster]


def estimate(measures: list[Measure], project: Project, tol: ResolvedTolerances, bodies: list[float]) -> Estimate:
    """Thickness groups from the measures, the typed design thickness, the project's groups and body thicknesses."""
    settings = project.detect
    groups: list[Group] = []
    group_clusters: dict[str, Cluster] = {}
    alternatives: list[Cluster] = []
    scored: list[Cluster] = []
    if settings.design > 0:
        groups.append(Group(name=group_name(settings.design), design=settings.design, design_gap=settings.design))
    else:
        scored = score(pair(cluster(measures, tol), tol, settings), tol, project.stock, bodies, settings.min_cluster_size)
        if scored:
            best = max(scored, key=lambda c: (c.score, -c.design))
            chosen = [best] + [c for c in scored if c is not best and c.score >= settings.group_score_ratio * best.score]
            for c in chosen:
                g = Group(name=group_name(c.design), design=c.design, design_gap=c.design_gap)
                if any(x.name == g.name for x in groups):
                    continue
                groups.append(g)
                group_clusters[g.name] = c
            alternatives = [c for c in scored if c not in chosen]
    # project groups give their settings to the detected group of the same name; unmatched ones are added
    for pg in project.groups:
        match = next((g for g in groups if g.name == pg.name), None)
        if match is None:
            groups.append(pg.model_copy())
            continue
        data = pg.model_dump()
        if pg.design <= 0:
            data["design"] = match.design
        if pg.design_gap <= 0:
            data["design_gap"] = match.design_gap
        groups[groups.index(match)] = Group.model_validate(data)
    # a body thickness that matches no group becomes a group of its own
    for b in bodies:
        if b > 0 and not any(abs(g.design - b) <= tol.match_tolerance(b) for g in groups):
            groups.append(Group(name=group_name(b), design=b, design_gap=b))
    return Estimate(groups=groups, clusters=scored, alternatives=alternatives, group_clusters=group_clusters)


def group_for(value: float, kind: str, groups: list[Group], tol: ResolvedTolerances) -> Group | None:
    """The group whose design (step) or design_gap (gap) is nearest to the measure, within match_tolerance."""
    best: tuple[float, Group] | None = None
    for g in groups:
        ref = g.design_gap if kind == "gap" else g.design
        d = abs(value - ref)
        if d <= tol.match_tolerance(g.design) and (best is None or d < best[0]):
            best = (d, g)
    return best[1] if best else None
