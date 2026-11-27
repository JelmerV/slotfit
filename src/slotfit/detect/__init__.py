"""Detection: candidate measures, clustering, groups, detectors, position links, mates, ids and keys (SPEC §5)."""

from __future__ import annotations

from dataclasses import dataclass, field

from slotfit.model import Drawing, Feature, Offer, Problem
from slotfit.settings import Group, Project, fmt_g


@dataclass
class Detection:
    groups: list[Group]
    features: list[Feature]
    clusters: list[object] = field(default_factory=list)
    alternatives: list[object] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: list[str] = field(default_factory=list)
    measures: list[object] = field(default_factory=list)


def detect(
    drawing: Drawing,
    project: Project,
    bodies: list[float] | None = None,
    relieved: set[tuple[str, int, int]] | None = None,
) -> Detection:
    """Groups and features of a drawing (SPEC §5): measures → clusters → groups → detectors → links → mates → ids.

    ``relieved``: the corners (part, contour, vertex) where §4.4 found a relief (a confidence bonus, §5.7)."""
    from slotfit.detect.confidence import score
    from slotfit.detect.detectors import round_holes, run_detectors
    from slotfit.detect.ids import assign_ids
    from slotfit.detect.mates import find_mates
    from slotfit.detect.measures import collect
    from slotfit.detect.positions import link_positions
    from slotfit.detect.thickness import estimate

    tol = project.tolerances.resolved()
    measures = collect(drawing, tol)
    est = estimate(measures, project, tol, [b for b in (bodies or []) if b > 0])
    features, ctx = run_detectors(drawing, est.groups, project, tol)
    holes = [(p.label, ci) for p in drawing.parts if p.valid for ci in round_holes(p)]
    features.extend(link_positions(drawing, features, holes, est.groups, tol))
    assign_ids(drawing, features)
    find_mates(drawing, features)
    score(drawing, features, est.groups, tol, relieved)
    det = Detection(
        groups=est.groups,
        features=features,
        clusters=list(est.clusters),
        alternatives=list(est.alternatives),
        measures=list(measures),
    )
    for c in est.alternatives:
        det.offers.append(
            Offer(
                kind="alternative",
                message=f"also {fmt_g(round(c.design, 3))} mm, {c.count} measures — add as a group",
                value=c.design,
            )
        )
    for g in est.groups:
        if g.design_gap and abs(g.design_gap - g.design) > 1e-9:
            diff = g.design - g.design_gap
            what = "narrower" if diff > 0 else "wider"
            det.summary.append(
                f"slots are {fmt_g(round(abs(diff), 3))} mm {what} than the finger depth in the {g.name}: a built-in fit"
            )
    if not features and not est.groups:
        det.summary.append("no thickness features found: type the design thickness or tag features")
    _ = ctx
    return det


def thickness_at(measures: list[object], project: Project, k: float) -> float | None:
    """The design thickness estimated from the measures scaled by k (the unit guess); None when there are none."""
    from slotfit.detect.measures import Measure
    from slotfit.detect.thickness import estimate

    ms = [m for m in measures if isinstance(m, Measure)]
    if not ms:
        return None
    if project.detect.design > 0:
        return project.detect.design * k
    bare = project.model_copy(update={"groups": []})
    scaled = [Measure(m.value * k, m.kind, m.part, m.contour, m.index) for m in ms]
    est = estimate(scaled, bare, project.tolerances.resolved(), [])
    return est.groups[0].design if est.groups else 0.0
