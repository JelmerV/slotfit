"""The built-in single-stroke font (SPEC §7.7): A–Z, 0–9 and ``+ - . = / _ :`` as lines on the engrave layer.

Glyphs are polylines on a grid 4 units wide and 6 units high (the cap height). Unsupported characters are gaps.
"""

from __future__ import annotations

from typing import Literal

from slotfit.geom import Line, Pt, Segment

CAP_UNITS = 6.0  # grid units of the cap height
ADVANCE_UNITS = 5.0  # glyph width 4 plus 1 unit of spacing
GLYPH_UNITS = 4.0

Stroke = list[tuple[float, float]]

_O: Stroke = [(1, 0), (0, 1), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0)]
_P: Stroke = [(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)]

GLYPHS: dict[str, list[Stroke]] = {
    "A": [[(0, 0), (0, 4), (2, 6), (4, 4), (4, 0)], [(0, 3), (4, 3)]],
    "B": [[(0, 0), (0, 6), (3, 6), (4, 5), (4, 4), (3, 3), (0, 3)], [(3, 3), (4, 2), (4, 1), (3, 0), (0, 0)]],
    "C": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1)]],
    "D": [[(0, 0), (0, 6), (2, 6), (4, 4), (4, 2), (2, 0), (0, 0)]],
    "E": [[(4, 6), (0, 6), (0, 0), (4, 0)], [(0, 3), (3, 3)]],
    "F": [[(4, 6), (0, 6), (0, 0)], [(0, 3), (3, 3)]],
    "G": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 3), (2, 3)]],
    "H": [[(0, 0), (0, 6)], [(4, 0), (4, 6)], [(0, 3), (4, 3)]],
    "I": [[(1, 6), (3, 6)], [(2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "J": [[(4, 6), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "K": [[(0, 0), (0, 6)], [(4, 6), (0, 2)], [(1, 3), (4, 0)]],
    "L": [[(0, 6), (0, 0), (4, 0)]],
    "M": [[(0, 0), (0, 6), (2, 3), (4, 6), (4, 0)]],
    "N": [[(0, 0), (0, 6), (4, 0), (4, 6)]],
    "O": [_O],
    "P": [_P],
    "Q": [_O, [(2, 2), (4, 0)]],
    "R": [_P, [(2, 3), (4, 0)]],
    "S": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 4), (1, 3), (3, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "T": [[(0, 6), (4, 6)], [(2, 6), (2, 0)]],
    "U": [[(0, 6), (0, 1), (1, 0), (3, 0), (4, 1), (4, 6)]],
    "V": [[(0, 6), (2, 0), (4, 6)]],
    "W": [[(0, 6), (1, 0), (2, 3), (3, 0), (4, 6)]],
    "X": [[(0, 0), (4, 6)], [(0, 6), (4, 0)]],
    "Y": [[(0, 6), (2, 3), (4, 6)], [(2, 3), (2, 0)]],
    "Z": [[(0, 6), (4, 6), (0, 0), (4, 0)]],
    "0": [_O, [(0, 1), (4, 5)]],
    "1": [[(1, 5), (2, 6), (2, 0)], [(1, 0), (3, 0)]],
    "2": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (0, 0), (4, 0)]],
    "3": [[(0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (1, 3)], [(3, 3), (4, 2), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "4": [[(3, 0), (3, 6), (0, 2), (4, 2)]],
    "5": [[(4, 6), (0, 6), (0, 3), (3, 3), (4, 2), (4, 1), (3, 0), (0, 0)]],
    "6": [[(4, 5), (3, 6), (1, 6), (0, 5), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3), (0, 3)]],
    "7": [[(0, 6), (4, 6), (1, 0)]],
    "8": [
        [(1, 3), (0, 4), (0, 5), (1, 6), (3, 6), (4, 5), (4, 4), (3, 3), (1, 3)],
        [(1, 3), (0, 2), (0, 1), (1, 0), (3, 0), (4, 1), (4, 2), (3, 3)],
    ],
    "9": [[(4, 3), (1, 3), (0, 4), (0, 5), (1, 6), (3, 6), (4, 5), (4, 1), (3, 0), (1, 0), (0, 1)]],
    "+": [[(0, 3), (4, 3)], [(2, 1), (2, 5)]],
    "-": [[(0, 3), (4, 3)]],
    ".": [[(1.5, 0), (2.5, 0), (2.5, 1), (1.5, 1), (1.5, 0)]],
    "=": [[(0, 2), (4, 2)], [(0, 4), (4, 4)]],
    "/": [[(0, 0), (4, 6)]],
    "_": [[(0, 0), (4, 0)]],
    ":": [[(2, 1), (2, 2)], [(2, 4), (2, 5)]],
}


def text_width(text: str, height: float) -> float:
    if not text:
        return 0.0
    k = height / CAP_UNITS
    return ((len(text) - 1) * ADVANCE_UNITS + GLYPH_UNITS) * k


def text_segments(
    text: str, origin: Pt, height: float, anchor: Literal["left", "centre", "top-centre"] = "left"
) -> list[Segment]:
    """Lines spelling ``text`` with cap height ``height``.

    ``left``: origin is the baseline start; ``centre``: origin is the middle of the text box; ``top-centre``: origin
    is the middle of the top edge.
    """
    k = height / CAP_UNITS
    w = text_width(text, height)
    if anchor == "centre":
        x0, y0 = origin[0] - w / 2.0, origin[1] - height / 2.0
    elif anchor == "top-centre":
        x0, y0 = origin[0] - w / 2.0, origin[1] - height
    else:
        x0, y0 = origin
    out: list[Segment] = []
    for i, ch in enumerate(text.upper()):
        strokes = GLYPHS.get(ch)
        if not strokes:
            continue
        gx = x0 + i * ADVANCE_UNITS * k
        for stroke in strokes:
            pts = [(gx + x * k, y0 + y * k) for x, y in stroke]
            out.extend(Line(pts[j], pts[j + 1]) for j in range(len(pts) - 1))
    return out
