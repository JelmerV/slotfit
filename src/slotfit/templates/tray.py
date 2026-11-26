"""``tray``: an open finger box with a grid of dividers (SPEC §4.6)."""

from __future__ import annotations

from slotfit.geom import Contour
from slotfit.settings import TraySettings, fmt_g
from slotfit.templates.box import box_panels, outside_size, trace_box_panel
from slotfit.templates.build import EdgeSpec, Piece, TemplateResult, TFeature, TPart, assemble, rect_hole, trace_panel

WALLS = ("front", "back", "left", "right", "bottom")


def divider_centres(inner_face: float, span: float, k: int, t: float) -> list[float]:
    """Centre lines of k − 1 dividers that cut an inner span into k equal compartments (SPEC §4.6)."""
    c = (span - (k - 1) * t) / k
    return [inner_face + j * c + (j - 0.5) * t for j in range(1, k)]


class Tray:
    key = "tray"
    label = "Tray with dividers"
    Settings = TraySettings

    def generate(self, s: TraySettings) -> TemplateResult:
        t = s.thickness
        inside = s.sizes == "inside"
        length, width, height = outside_size(s.size.length, s.size.width, s.size.height, t, inside, False, t)
        panels, features = box_panels(length, width, height, t, inside, s.finger_width, 0, False, True, t)
        hd = s.divider_height if s.divider_height > 0 else height - t
        xs = divider_centres(t, length - 2 * t, s.columns, t)  # dividers along W, at these x
        ys = divider_centres(t, width - 2 * t, s.rows, t)  # dividers along L, at these y
        m_lo, m_hi = t + hd / 4, t + 3 * hd / 4  # mortise height on the walls (centred hd/2 above the bottom's top face)

        holes: dict[str, list[Contour]] = {name: [] for name in WALLS}
        for i, x in enumerate(xs):
            for wall in ("front", "back"):
                name = f"m:{wall}:w{i}"
                holes[wall].append(
                    rect_hole(x - t / 2, m_lo, x + t / 2, m_hi, (f"{name}:end", f"{name}:wall", f"{name}:end", f"{name}:wall"))
                )
                features.append(
                    _mortise(name, wall, len(holes[wall]), t, hd / 2, [f"w{i}:{'left' if wall == 'front' else 'right'}"])
                )
        for i, y in enumerate(ys):
            for wall in ("left", "right"):
                name = f"m:{wall}:l{i}"
                holes[wall].append(
                    rect_hole(y - t / 2, m_lo, y + t / 2, m_hi, (f"{name}:end", f"{name}:wall", f"{name}:end", f"{name}:wall"))
                )
                features.append(
                    _mortise(name, wall, len(holes[wall]), t, hd / 2, [f"l{i}:{'left' if wall == 'left' else 'right'}"])
                )

        parts: list[TPart] = []
        for name in WALLS:
            parts.append(TPart(name=name, outer=trace_box_panel(panels[name], t), holes=holes[name]))
        # Dividers along W (ends at front and back), slotted from the bottom where dividers along L cross.
        for i in range(len(xs)):
            name = f"w{i}"
            slots = [(y, f"{name}:s{j}") for j, y in enumerate(ys)]
            parts.append(TPart(name=f"divider_w{i + 1}", outer=_divider(name, width, hd, t, slots, "bottom")))
            features += _divider_features(name, f"divider_w{i + 1}", t, hd, width, len(ys), [f"m:front:w{i}"], [f"m:back:w{i}"])
            for j in range(len(ys)):
                features.append(_slot(f"{name}:s{j}", f"divider_w{i + 1}", t, hd / 2, f"l{j}:s{i}", (0.0, 1.0)))
        for j in range(len(ys)):
            name = f"l{j}"
            slots = [(x, f"{name}:s{i}") for i, x in enumerate(xs)]
            parts.append(TPart(name=f"divider_l{j + 1}", outer=_divider(name, length, hd, t, slots, "top")))
            features += _divider_features(
                name, f"divider_l{j + 1}", t, hd, length, len(xs), [f"m:left:l{j}"], [f"m:right:l{j}"]
            )
            for i in range(len(xs)):
                features.append(_slot(f"{name}:s{i}", f"divider_l{j + 1}", t, hd / 2, f"w{i}:s{j}", (0.0, -1.0)))
        return assemble(parts, features, s.part_spacing, t, f"{fmt_g(t)} mm sheet")


def _divider(name: str, extent: float, hd: float, t: float, slots: list[tuple[float, str]], side: str) -> Contour:
    """A divider strip [0, extent] × [0, hd]: body between t and extent − t, a tab t deep at each end, cross-lap slots."""
    tab_lo, tab_hi = hd / 4, 3 * hd / 4
    end_pieces = [Piece(0.0, tab_lo, t, "{e}:inner"), Piece(tab_hi, hd, t, "{e}:inner")]
    edges: dict[str, EdgeSpec] = {}
    for e in ("left", "right"):
        tag = f"{name}:{e}"
        edges[e] = EdgeSpec([Piece(p.lo, p.hi, p.depth, p.tag.format(e=tag)) for p in end_pieces], base_tag=f"{tag}:outer")
    slot_pieces = [Piece(c - t / 2, c + t / 2, hd / 2, f"{tag}:bottom") for c, tag in slots]
    other = "top" if side == "bottom" else "bottom"
    edges[side] = EdgeSpec(slot_pieces, base_tag=f"{name}:{side}:plain")
    edges[other] = EdgeSpec([], base_tag=f"{name}:{other}:plain")
    return trace_panel(extent, hd, edges)


def _divider_features(
    name: str, part: str, t: float, hd: float, extent: float, slots: int, left_mates: list[str], right_mates: list[str]
) -> list[TFeature]:
    out = []
    for e, mates in (("left", left_mates), ("right", right_mates)):
        tag = f"{name}:{e}"
        out.append(
            TFeature(
                name=tag,
                kind="tab",
                part=part,
                contour=0,
                roles={"outer": [f"{tag}:outer"], "inner": [f"{tag}:inner"], "connectors": [f"{tag}:inner:step"]},
                measured=t,
                length=hd / 2,
                count=1,
                mates=mates,
            )
        )
    _ = (extent, slots)
    return out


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


def _mortise(name: str, wall: str, hole_index: int, t: float, length: float, mates: list[str]) -> TFeature:
    return TFeature(
        name=name,
        kind="mortise",
        part=wall,
        contour=hole_index,
        roles={"walls": [f"{name}:wall"], "connectors": [f"{name}:end"]},
        measured=t,
        length=length,
        mates=mates,
    )
