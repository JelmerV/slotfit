"""Exporters (SPEC §8.1): DXF and SVG, with layer-name templates and one colour per layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from slotfit.geom import Segment
from slotfit.model import Drawing, PassThrough
from slotfit.registry import Registry
from slotfit.settings import CustomLayers, ExportSettings, fmt_g

LayerKind = Literal["outline", "cut_inner", "pocket", "pocket_back", "engrave", "loose", "source"]

PRESETS: dict[str, CustomLayers] = {
    "cam": CustomLayers(),
    "simple": CustomLayers(
        outline="CUT",
        cut_inner="CUT",
        pocket="POCKET_{depth}MM",
        pocket_back="BACK_POCKET_{depth}MM",
        engrave="ENGRAVE",
        loose="LOOSE",
    ),
}
CUT_COLOUR = "#ff0000"
ENGRAVE_COLOUR = "#0000ff"
LOOSE_COLOUR = "#ff00ff"
BACK_POCKET_COLOUR = "#ff8000"
SOURCE_COLOUR = "#000000"
POCKET_COLOURS: tuple[str, ...] = ("#00a000", "#00a0a0", "#a0a000", "#a000a0", "#606060")
STROKE_WIDTH = 0.1  # [mm] SVG stroke


@dataclass
class Item:
    """One thing to draw on a layer: a closed contour, an open chain, or a pass-through text/image."""

    segs: list[Segment]
    closed: bool
    passthrough: PassThrough | None = None


@dataclass
class Layer:
    name: str
    kind: LayerKind
    colour: str
    depth: float = 0.0
    items: list[Item] = field(default_factory=list)


def resolve_preset(settings: ExportSettings, process: str) -> CustomLayers:
    preset = settings.layers
    if preset == "default":
        preset = "cam" if process == "router" else "simple"
    if preset == "custom":
        return settings.custom
    return PRESETS[preset]


def layer_name(template: str, depth: float = 0.0, part: str = "") -> str:
    return template.replace("{depth}", fmt_g(round(depth, 6))).replace("{part}", part)


def collect_layers(drawing: Drawing, names: CustomLayers) -> list[Layer]:
    """Everything in the drawing, grouped into named layers in a fixed order."""
    layers: dict[str, Layer] = {}
    order: list[str] = []

    def put(name: str, kind: LayerKind, colour: str, item: Item, depth: float = 0.0) -> None:
        if name not in layers:
            layers[name] = Layer(name, kind, colour, depth)
            order.append(name)
        layers[name].items.append(item)

    pocket_depths = sorted({c.depth for p in drawing.parts for c in p.contours if c.kind == "pocket"})
    pocket_colour = {d: POCKET_COLOURS[i % len(POCKET_COLOURS)] for i, d in enumerate(pocket_depths)}
    for part in drawing.parts:
        for i, c in enumerate(part.contours):
            item = Item(c.segs, True)
            if c.kind == "pocket":
                put(layer_name(names.pocket, c.depth, part.label), "pocket", pocket_colour[c.depth], item, c.depth)
            elif c.kind == "pocket_back":
                put(layer_name(names.pocket_back, c.depth, part.label), "pocket_back", BACK_POCKET_COLOUR, item, c.depth)
            elif i == 0:
                put(layer_name(names.outline, 0.0, part.label), "outline", CUT_COLOUR, item)
            else:
                put(layer_name(names.cut_inner, 0.0, part.label), "cut_inner", CUT_COLOUR, item)
    for pt in drawing.passthrough:
        if pt.kind == "engrave":
            put(layer_name(names.engrave), "engrave", ENGRAVE_COLOUR, Item(pt.segs, False, pt))
        else:
            put(pt.layer or "0", "source", SOURCE_COLOUR, Item(pt.segs, False, pt))
    for chain in drawing.loose:
        put(layer_name(names.loose), "loose", LOOSE_COLOUR, Item(chain.segs, False))
    kind_rank = {"outline": 0, "cut_inner": 1, "pocket": 2, "pocket_back": 3, "engrave": 4, "loose": 5, "source": 6}
    return sorted((layers[n] for n in order), key=lambda layer: (kind_rank[layer.kind], layer.depth, order.index(layer.name)))


def legend(layers: list[Layer]) -> list[tuple[str, str, str]]:
    """(colour, layer, meaning) rows for the report."""
    rows = []
    for layer in layers:
        meaning = {
            "outline": "outline (through)",
            "cut_inner": "inner cut-outs (through)",
            "pocket": f"pocket {fmt_g(layer.depth)} mm",
            "pocket_back": f"back pocket {fmt_g(layer.depth)} mm (turn the part over)",
            "engrave": "engraving",
            "loose": "loose (open) geometry",
            "source": "pass-through",
        }[layer.kind]
        rows.append((layer.colour, layer.name, meaning))
    return rows


class Exporter(Protocol):
    key: str
    label: str
    suffix: str

    def write(self, drawing: Drawing, names: CustomLayers) -> bytes: ...


EXPORTERS: Registry[Exporter] = Registry("exporter", "slotfit.exporters")


def _register() -> None:
    from slotfit.exporters.dxf import DxfExporter
    from slotfit.exporters.svg import SvgExporter

    for e in (DxfExporter(), SvgExporter()):
        EXPORTERS.add(e.key, e)


_register()


def write(drawing: Drawing, fmt: str, names: CustomLayers) -> bytes:
    return EXPORTERS.get(fmt).write(drawing, names)
