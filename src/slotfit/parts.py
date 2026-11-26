"""Contours → parts with holes and pockets; numbering; validity (SPEC §4.3)."""

from __future__ import annotations

import math

from slotfit.geom import Contour
from slotfit.model import Part

NUMBER_ROW_MM = 10.0  # [mm] bounding-box centre Y is rounded down to a multiple of this when numbering


def _order_key(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    x0, y0, _, y1 = bbox
    cy = (y0 + y1) / 2.0
    row = math.floor(cy / NUMBER_ROW_MM + 1e-9) * NUMBER_ROW_MM
    return (-row, x0)


def number_parts(parts: list[Part]) -> list[str]:
    """Labels P1, P2, … in reading order: centre Y rounded down to 10 mm (highest first), then min X."""
    order = sorted(range(len(parts)), key=lambda i: _order_key(parts[i].bbox()))
    labels = [""] * len(parts)
    for n, i in enumerate(order, start=1):
        labels[i] = f"P{n}"
    return labels


def order_contours(contours: list[Contour]) -> list[int]:
    """Indices of a part's holes and pockets in numbering order (SPEC §5.6)."""
    return sorted(range(len(contours)), key=lambda i: _order_key(contours[i].bbox()))
