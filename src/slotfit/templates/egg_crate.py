"""``egg_crate``: interlocking slotted strips (SPEC §4.6)."""

from __future__ import annotations

from slotfit.geom import Contour
from slotfit.settings import EggCrateSettings, fmt_g
from slotfit.templates.build import EdgeSpec, Piece, TemplateResult, TFeature, TPart, assemble, trace_panel


def crossings(extent: float, overhang: float, cells: int) -> list[float]:
    """Crossing centre lines: overhang + j · (extent − 2 · overhang) / cells, j = 0 … cells."""
    return [overhang + j * (extent - 2 * overhang) / cells for j in range(cells + 1)]


class EggCrate:
    key = "egg_crate"
    label = "Egg-crate"
    Settings = EggCrateSettings

    def generate(self, s: EggCrateSettings) -> TemplateResult:
        t = s.thickness
        length, width, height = s.size.length, s.size.width, s.size.height
        xs = crossings(length, s.overhang, s.cells_l)  # where strips along W cross a strip along L
        ys = crossings(width, s.overhang, s.cells_w)  # where strips along L cross a strip along W
        parts: list[TPart] = []
        features: list[TFeature] = []
        for i in range(len(ys)):  # strips along L, slotted from the top
            name = f"L{i}"
            parts.append(TPart(name=f"strip_l{i + 1}", outer=_strip(name, length, height, t, xs, "top")))
            for j in range(len(xs)):
                features.append(_slot(f"{name}:s{j}", f"strip_l{i + 1}", t, height / 2, f"W{j}:s{i}", (0.0, -1.0)))
        for j in range(len(xs)):  # strips along W, slotted from the bottom
            name = f"W{j}"
            parts.append(TPart(name=f"strip_w{j + 1}", outer=_strip(name, width, height, t, ys, "bottom")))
            for i in range(len(ys)):
                features.append(_slot(f"{name}:s{i}", f"strip_w{j + 1}", t, height / 2, f"L{i}:s{j}", (0.0, 1.0)))
        return assemble(parts, features, s.part_spacing, t, f"{fmt_g(t)} mm sheet")


def _strip(name: str, extent: float, height: float, t: float, centres: list[float], side: str) -> Contour:
    edges = {
        side: EdgeSpec(
            [Piece(c - t / 2, c + t / 2, height / 2, f"{name}:s{k}:bottom") for k, c in enumerate(centres)], f"{name}:{side}"
        ),
    }
    return trace_panel(extent, height, edges)


def _slot(name: str, part: str, t: float, depth: float, mate: str, direction: tuple[float, float]) -> TFeature:
    return TFeature(
        name=name,
        kind="slot",
        part=part,
        contour=0,
        roles={"walls": [f"{name}:bottom:step"], "bottom": [f"{name}:bottom"]},
        measured=t,
        length=depth,
        mates=[mate],
        direction=direction,
    )
