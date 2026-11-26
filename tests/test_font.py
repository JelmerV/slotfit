"""The built-in single-stroke font (SPEC §7.7)."""

from __future__ import annotations

import string

import pytest

from slotfit.font import GLYPHS, text_segments, text_width
from slotfit.geom import Line, seg_bbox


def test_every_required_character_has_a_glyph() -> None:
    for ch in string.ascii_uppercase + string.digits + "+-.=/_:":
        assert GLYPHS[ch], ch


def test_text_is_lines_at_the_cap_height() -> None:
    segs = text_segments("AB+3", (0, 0), 6.0)
    assert segs and all(isinstance(s, Line) for s in segs)
    x0, y0, x1, y1 = seg_bbox(segs)
    assert (y0, y1) == (0, 6)
    assert x1 - x0 <= text_width("AB+3", 6.0) + 1e-9


def test_lowercase_is_drawn_as_uppercase_and_unknown_characters_are_gaps() -> None:
    assert text_segments("abc", (0, 0), 3) == text_segments("ABC", (0, 0), 3)
    with_gap = text_segments("A?B", (0, 0), 3)
    assert len(with_gap) == len(text_segments("AB", (0, 0), 3))


def test_centre_anchor() -> None:
    x0, y0, x1, y1 = seg_bbox(text_segments("HI", (10, 20), 5.0, anchor="centre"))
    assert (y0 + y1) / 2 == pytest.approx(20)
    assert (x0 + x1) / 2 == pytest.approx(10, abs=0.5)
