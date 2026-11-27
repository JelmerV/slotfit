"""The unit guess (SPEC §4.1.7): offered only when the file's own units make the thickness or the size implausible."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from slotfit.importers.base import UNIT_MM
from slotfit.model import Offer
from slotfit.settings import fmt_g, is_near_stock

UNIT_WORDS = {
    "mm": "millimetres",
    "cm": "centimetres",
    "in": "inches",
    "px96": "pixels at 96 dpi",
    "px90": "pixels at 90 dpi (old Inkscape)",
    "px72": "pixels at 72 dpi (points)",
}


@dataclass
class UnitGuess:
    offer: Offer | None = None
    warnings: list[str] = field(default_factory=list)
    stock_note: str = ""


ThicknessAt = Callable[[float], float | None]  # design thickness when the drawing is scaled by k; None = no measures


def plausible(t0_at: ThicknessAt, longest: float, factor: float, stock: list[float], size_min: float, size_max: float) -> bool:
    t0 = t0_at(factor)
    thickness_ok = t0 is None or (t0 > 0 and bool(is_near_stock(t0, stock)))
    return thickness_ok and size_min <= longest * factor <= size_max


def scale_text(k: float) -> str:
    return f"×{fmt_g(round(k, 6))}" if k >= 1 else f"÷{fmt_g(round(1 / k, 6))}"


def guess(
    read_in: str, explicit: bool, t0_at: ThicknessAt, longest: float, stock: list[float], size_min: float, size_max: float
) -> UnitGuess:
    """read_in: the unit the coordinates were read in; explicit: the format's units are explicit (STEP/IGES).

    The thickness test is skipped only for a drawing without any measure; otherwise the design thickness is estimated
    again at each candidate scale (a file in inches read as mm has its thickness below the plausible range).
    """
    out = UnitGuess()
    t0 = t0_at(1.0) or 0.0
    near = is_near_stock(t0, stock) if t0 > 0 else []
    if near:
        out.stock_note = " or ".join(f"{fmt_g(s)} mm" for s in sorted(near[:2]))
    if explicit:
        return out
    base = read_in if read_in in UNIT_MM else "mm"
    if plausible(t0_at, longest, 1.0, stock, size_min, size_max):
        return out
    choices = []
    for unit, mm in UNIT_MM.items():
        if unit == base:
            continue
        k = mm / UNIT_MM[base]
        if plausible(t0_at, longest, k, stock, size_min, size_max):
            choices.append((unit, k))
    if len(choices) == 1:
        unit, k = choices[0]
        out.offer = Offer(
            kind="units",
            message=f"This file is probably in {UNIT_WORDS[unit]}: scale {scale_text(k)}?",
            choices=[unit],
            value=k,
        )
    elif choices:
        text = ", ".join(f"{UNIT_WORDS[u]} ({scale_text(k)})" for u, k in choices)
        out.offer = Offer(
            kind="units", message=f"The units of this file look wrong; it may be in {text}", choices=[u for u, _ in choices]
        )
    else:
        if not size_min <= longest <= size_max:
            out.warnings.append(f"this design is {_length(longest)} wide")
        if t0 > 0 and not near:
            out.warnings.append(f"{fmt_g(round(t0, 3))} mm matches no stock thickness")
        elif t0_at(1.0) == 0:
            out.warnings.append("no plausible sheet thickness was found in this drawing")
    return out


def _length(mm: float) -> str:
    if mm >= 1000:
        return f"{fmt_g(round(mm / 1000, 1))} m"
    return f"{fmt_g(round(mm, 2))} mm"
