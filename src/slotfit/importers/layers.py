"""Layer rules, default classification and pocket depths from layer names (SPEC §4.1.7)."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass

from slotfit.importers.base import RawSegment
from slotfit.settings import LayerRule

DEFAULT_GLOBS: tuple[tuple[str, str], ...] = (
    ("*ENGRAV*", "engrave"),
    ("*ETCH*", "engrave"),
    ("*SCORE*", "engrave"),
    ("*MARK*", "engrave"),
    ("*TEXT*", "engrave"),
    ("DIM*", "ignore"),
    ("DEFPOINTS", "ignore"),
    ("*CONSTRUCT*", "ignore"),
    ("*HIDDEN*", "ignore"),
)
ENGRAVE_COLOUR = "#0000ff"
POCKET_WORDS = ("POCKET", "DADO", "HOUSING")
BACK_WORD = "BACK"
_NUM = r"(\d+(?:[.,]\d+)?)"
DEPTH_PATTERNS = (re.compile(r"Z" + _NUM, re.I), re.compile(_NUM + r"\s*MM", re.I), re.compile(r"[_-]" + _NUM))


@dataclass(frozen=True)
class Classified:
    as_: str  # cut | pocket | pocket_back | engrave | ignore
    depth: float  # pocket depth, 0 = unknown
    rule: str  # what decided: "rule 2", "format", "default *ENGRAV*", "pocket name", "fallthrough"


def pocket_depth(name: str) -> float:
    """The first number in a layer name written as ``Z6``, ``6MM``, ``_6`` or ``-6``; 0 when there is none."""
    best: tuple[int, float] | None = None
    for pattern in DEPTH_PATTERNS:
        for m in pattern.finditer(name):
            value = float(m.group(1).replace(",", "."))
            start = m.start(1)
            if best is None or start < best[0]:
                best = (start, value)
    return best[1] if best else 0.0


def rule_matches(rule: LayerRule, seg: RawSegment) -> bool:
    match = rule.match.strip()
    if not match:
        return False
    low = match.lower()
    if low.startswith("#"):
        return seg.colour.lower() == low
    if low.startswith("aci:"):
        try:
            return seg.aci == int(low[4:])
        except ValueError:
            return False
    return fnmatch.fnmatchcase(seg.layer.lower(), low)


def classify(seg: RawSegment, rules: list[LayerRule]) -> Classified:
    """User rules first, then the format's own hint, then the defaults; everything else is cut."""
    for i, rule in enumerate(rules):
        if rule_matches(rule, seg):
            if rule.as_ == "pocket":
                depth = rule.depth if rule.depth > 0 else pocket_depth(seg.layer)
                return Classified("pocket", depth, f"rule {i + 1}")
            return Classified(rule.as_, 0.0, f"rule {i + 1}")
    if seg.kind_hint:
        return Classified(seg.kind_hint, seg.depth_hint, "format")
    upper = seg.layer.upper()
    if any(w in upper for w in POCKET_WORDS):
        kind = "pocket_back" if BACK_WORD in upper else "pocket"
        return Classified(kind, pocket_depth(seg.layer), "pocket name")
    for glob, kind in DEFAULT_GLOBS:
        if fnmatch.fnmatchcase(upper, glob):
            return Classified(kind, 0.0, f"default {glob}")
    if seg.colour.lower() == ENGRAVE_COLOUR:
        return Classified("engrave", 0.0, f"default stroke {ENGRAVE_COLOUR}")
    return Classified("cut", 0.0, "fallthrough")
