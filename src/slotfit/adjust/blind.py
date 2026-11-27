"""Blind housings (SPEC §6.6): a mortise becomes a pocket of the chosen depth; a slot becomes a stopped housing open
at the edge (the outline is closed across its mouth and the slot becomes a pocket). Runs in the part's chunk, after
regeneration and before corners."""

from __future__ import annotations

from slotfit.geom import Contour, Line, Segment
from slotfit.model import Feature, Part, PositionLink, Roles

ROLE_NAMES = ("walls", "bottom", "mouth", "outer", "inner", "connectors", "nut", "screw", "rigid")


def _remap(roles: Roles, index: dict[int, int]) -> Roles:
    return Roles(**{name: sorted({index[k] for k in getattr(roles, name) if k in index}) for name in ROLE_NAMES})


def convert(part: Part, features: list[Feature], blind: dict[str, float]) -> tuple[Part, list[Feature]]:
    """The part with its blind features made pockets, and its features (copies) with kinds, contours and roles to
    match."""
    if not blind:
        return part, features
    contours = list(part.contours)
    feats = [f.model_copy(deep=True) for f in features]
    for f in feats:
        depth = blind.get(f.id)
        if depth is None:
            continue
        if f.kind == "mortise":
            c = contours[f.contour]
            contours[f.contour] = Contour(c.segs, kind="pocket", depth=depth, layer=c.layer)
            f.kind = "housing"
            f.depth = depth
        elif f.kind == "slot" and f.contour == 0:
            _stop_slot(contours, feats, f, depth)
    return Part(part.label, contours, part.valid, part.invalid_reason, part.invalid_at, part.body, part.thickness), feats


def _stop_slot(contours: list[Contour], feats: list[Feature], f: Feature, depth: float) -> None:
    outer = contours[0]
    segs = outer.segs
    n = len(segs)
    own = set(f.roles.own())
    mouth_a = next(m for m in f.roles.mouth if (m + 1) % n in own)
    mouth_b = next(m for m in f.roles.mouth if (m - 1) % n in own)
    run: list[int] = []
    k = (mouth_a + 1) % n
    while k != mouth_b:
        run.append(k)
        k = (k + 1) % n
    start, end = segs[mouth_a].b, segs[mouth_b].a
    new_outer: list[Segment] = []
    index: dict[int, int] = {}
    for k in range(n):
        if k in run:
            if k == run[0]:
                closing = len(new_outer)
                new_outer.append(Line(start, end))
            continue
        index[k] = len(new_outer)
        new_outer.append(segs[k])
    contours[0] = Contour(new_outer, kind=outer.kind, depth=outer.depth, layer=outer.layer)
    pocket_segs: list[Segment] = [segs[k] for k in run] + [Line(end, start)]
    pocket_index = {k: i for i, k in enumerate(run)}
    contours.append(Contour(pocket_segs, kind="pocket", depth=depth, layer=outer.layer))
    for g in feats:
        if g is f or g.contour != 0:
            continue
        g.roles = _remap(g.roles, index)
        if g.position is not None:
            g.position = _moved_link(g.position, index)
    roles = _remap(f.roles, pocket_index)
    roles.mouth = [len(pocket_segs) - 1]
    roles.connectors = list(roles.bottom)  # the stopped end is the housing's end wall (hidden T-bones, §7.5)
    f.roles = roles
    f.kind = "housing"
    f.contour = len(contours) - 1
    f.depth = depth
    if f.position is not None:
        f.position = _moved_link(f.position, index)
    _ = closing


def _moved_link(p: PositionLink, index: dict[int, int]) -> PositionLink | None:
    if p.edge not in index:
        return None
    return p.model_copy(update={"edge": index[p.edge]})
