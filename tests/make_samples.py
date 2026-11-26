"""Write the two shipped samples (SPEC §4.7), deliberately messy; re-run when the templates change.

    uv run python tests/make_samples.py

* ``box-3mm.svg``: a ``finger_box`` 160 × 120 × 80, outside, 3 mm, finger count 5, as SVG;
* ``egg-crate-3mm.dxf``: an ``egg_crate`` 240 × 160 × 50, 3 × 2 cells, as DXF.

Both are made messy the same way: every closed contour is split into separate lines, three lines are doubled, and two
lines are shortened to leave gaps of 0.02 and 0.04 mm — all within the ``normal`` join tolerance (0.05 mm).
"""

from __future__ import annotations

import sys
from pathlib import Path

import ezdxf

from slotfit.exporters.dxf import dxf_bytes
from slotfit.geom import Line, Segment, dist, lerp
from slotfit.settings import EggCrateSettings, FingerBoxSettings, Size
from slotfit.templates.build import TemplateResult
from slotfit.templates.egg_crate import EggCrate
from slotfit.templates.finger_box import FingerBox

SAMPLES = Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples"
DOUBLED = (5, 17, 40)  # indices of the lines written twice
GAPS = ((10, 0.02, "end"), (30, 0.04, "start"))  # (line index, gap [mm], which end is pulled back)


def box_sample() -> TemplateResult:
    return FingerBox().generate(FingerBoxSettings(size=Size.of("160x120x80"), sizes="outside", thickness=3.0, finger_count=5))


def egg_crate_sample() -> TemplateResult:
    return EggCrate().generate(EggCrateSettings(size=Size.of("240x160x50"), thickness=3.0, cells_l=3, cells_w=2))


def messy_lines(result: TemplateResult) -> list[Segment]:
    """All contour segments as separate lines, with the doubles and gaps applied."""
    lines: list[Segment] = [s for p in result.drawing.parts for c in p.contours for s in c.segs]
    out: list[Segment] = []
    for i, s in enumerate(lines):
        assert isinstance(s, Line)
        for index, gap, end in GAPS:
            if i == index:
                t = gap / dist(s.a, s.b)
                s = Line(s.a, lerp(s.a, s.b, 1 - t)) if end == "end" else Line(lerp(s.a, s.b, t), s.b)
        out.append(s)
        if i in DOUBLED:
            out.append(s.reversed())
    return out


def num(v: float) -> str:
    s = f"{v:.4f}"
    return "0.0000" if s == "-0.0000" else s


def box_svg() -> bytes:
    result = box_sample()
    x0, y0, x1, y1 = result.drawing.bbox()
    w, h = x1 - x0, y1 - y0
    rows = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        f'version="1.1" width="{num(w)}mm" height="{num(h)}mm" viewBox="0 0 {num(w)} {num(h)}">',
        '  <g inkscape:groupmode="layer" inkscape:label="Cut" id="layer1" stroke="#ff0000" stroke-width="0.1" fill="none">',
    ]
    for s in messy_lines(result):
        rows.append(
            f'    <line x1="{num(s.a[0] - x0)}" y1="{num(y1 - s.a[1])}" x2="{num(s.b[0] - x0)}" y2="{num(y1 - s.b[1])}"/>'
        )
    rows += ["  </g>", "</svg>"]
    return ("\n".join(rows) + "\n").encode("utf-8")


def egg_crate_dxf() -> bytes:
    ezdxf.options.write_fixed_meta_data_for_testing = True
    result = egg_crate_sample()
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = 4
    doc.layers.add("CUT").color = 1
    msp = doc.modelspace()
    for s in messy_lines(result):
        msp.add_line(s.a, s.b, dxfattribs={"layer": "CUT"})
    return dxf_bytes(doc)


def sample_bytes() -> dict[str, bytes]:
    return {"box-3mm.svg": box_svg(), "egg-crate-3mm.dxf": egg_crate_dxf()}


def main() -> int:
    for name, data in sample_bytes().items():
        (SAMPLES / name).write_bytes(data)
        sys.stdout.write(f"wrote {SAMPLES / name}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
