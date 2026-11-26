"""Feature ids and keys (SPEC §5.6)."""

from __future__ import annotations

from collections import defaultdict

from slotfit.model import DETECTOR_ORDER, Drawing, Feature, Part, feature_key, segments_points


def feature_segments_points(part: Part, f: Feature) -> list[tuple[float, float]]:
    contour = part.contours[f.contour]
    return segments_points([contour.segs[i] for i in f.roles.all()])


def assign_ids(drawing: Drawing, features: list[Feature]) -> None:
    """Number features per part and kind in (contour, first segment) order, and compute their keys."""
    parts = {p.label: p for p in drawing.parts}
    by_part: dict[str, list[Feature]] = defaultdict(list)
    for f in features:
        by_part[f.part].append(f)
    kind_rank = {k: i for i, k in enumerate(DETECTOR_ORDER)}
    for label, feats in by_part.items():
        part = parts[label]
        feats.sort(
            key=lambda f: (f.contour, min(f.roles.all(), default=0), max(f.roles.all(), default=0), kind_rank.get(f.kind, 99))
        )
        counters: dict[str, int] = defaultdict(int)
        for f in feats:
            counters[f.kind] += 1
            f.id = f"{label}.{f.kind}.{counters[f.kind]}"
            f.key = feature_key(f.kind, part, feature_segments_points(part, f))
