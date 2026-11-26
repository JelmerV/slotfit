"""Messy and hand-drawn versions of template outputs (SPEC §13 Messiness, Hand-drawn), written as DXF.

Every corruption is deterministic (fixed seeds).
"""

from __future__ import annotations

import io
import itertools
import math
import random
from collections.abc import Callable
from dataclasses import dataclass

import ezdxf

from slotfit.geom import Arc, Line, Pt, Segment, lerp, rotate
from slotfit.model import Drawing
from slotfit.settings import EggCrateSettings, FingerBoxSettings, LayerRule, Project, Size, TabBoxSettings, TraySettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult

SEED = 20261126


def clean(key: str) -> TemplateResult:
    settings = {
        "finger_box": FingerBoxSettings(size=Size.of("160x120x80"), thickness=3.0, finger_count=5),
        "tray": TraySettings(size=Size.of("200x150x60"), thickness=3.0, rows=2, columns=2, finger_width=12.0),
        "egg_crate": EggCrateSettings(size=Size.of("200x150x50"), thickness=3.0, cells_l=2, cells_w=2),
        "tab_box": TabBoxSettings(size=Size.of("160x120x80"), thickness=3.0, fastening="M3", tabs_per_edge=2, finger_count=5),
    }[key]
    return TEMPLATES.get(key).generate(settings)


def _doc(units: int = 4) -> ezdxf.document.Drawing:
    ezdxf.options.write_fixed_meta_data_for_testing = True
    doc = ezdxf.new("R2010", setup=False)
    doc.header["$INSUNITS"] = units
    return doc


def _bytes(doc: ezdxf.document.Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def _add(msp: object, s: Segment, layer: str = "CUT", k: float = 1.0, colour: tuple[int, int, int] | None = None) -> None:
    attribs: dict[str, object] = {"layer": layer}
    if colour is not None:
        attribs["true_color"] = ezdxf.rgb2int(colour)
    if isinstance(s, Line):
        msp.add_line((s.a[0] * k, s.a[1] * k), (s.b[0] * k, s.b[1] * k), dxfattribs=attribs)  # type: ignore[attr-defined]
    else:
        a0, a1 = math.degrees(s.start_angle), math.degrees(s.end_angle)
        if not s.ccw:
            a0, a1 = a1, a0
        msp.add_arc((s.c[0] * k, s.c[1] * k), s.radius * k, a0, a1, dxfattribs=attribs)  # type: ignore[attr-defined]


def segments(d: Drawing) -> list[Segment]:
    return [s for p in d.parts for c in p.contours for s in c.segs]


@dataclass
class Messy:
    name: str
    template: str
    data: bytes
    project: Project
    expect_gaps_offered: bool = False


def split_lines(res: TemplateResult) -> bytes:
    rng = random.Random(SEED)
    doc = _doc()
    msp = doc.modelspace()
    for s in segments(res.drawing):
        if isinstance(s, Line) and s.length > 2:
            n = rng.randint(2, 3)
            cuts = sorted(rng.uniform(0.2, 0.8) for _ in range(n - 1))
            pts = [s.a] + [lerp(s.a, s.b, c) for c in cuts] + [s.b]
            for a, b in itertools.pairwise(pts):
                _add(msp, Line(a, b))
        else:
            _add(msp, s)
    return _bytes(doc)


def doubled_lines(res: TemplateResult) -> bytes:
    rng = random.Random(SEED + 1)
    doc = _doc()
    msp = doc.modelspace()
    for i, s in enumerate(segments(res.drawing)):
        _add(msp, s)
        if i % 3 == 0:
            _add(msp, s.reversed())
        elif i % 3 == 1 and isinstance(s, Line) and s.length > 2:
            a, b = sorted((rng.uniform(0.0, 0.5), rng.uniform(0.5, 1.0)))
            _add(msp, Line(lerp(s.a, s.b, a), lerp(s.a, s.b, b)))  # a partial overlap
    return _bytes(doc)


def gaps(res: TemplateResult) -> bytes:
    """Corner gaps up to 0.3 mm: lines pulled back from one end."""
    rng = random.Random(SEED + 2)
    doc = _doc()
    msp = doc.modelspace()
    for i, s in enumerate(segments(res.drawing)):
        if isinstance(s, Line) and i % 4 == 0 and s.length > 2:
            g = rng.uniform(0.01, 0.3)
            t = g / s.length
            s = Line(s.a, lerp(s.a, s.b, 1 - t)) if i % 8 == 0 else Line(lerp(s.a, s.b, t), s.b)
        _add(msp, s)
    return _bytes(doc)


def polygonised_arcs(res: TemplateResult, n: int = 24) -> bytes:
    doc = _doc()
    msp = doc.modelspace()
    for s in segments(res.drawing):
        if isinstance(s, Arc):
            pts = s.points(10.0)  # end points only; build our own polygon
            a0, sw = s.start_angle, s.sweep
            k = max(2, round(n * abs(sw) / (2 * math.pi)))
            pts = [s.point_at_angle(a0 + sw * j / k) for j in range(k + 1)]
            pts[0], pts[-1] = s.a, s.b
            for a, b in itertools.pairwise(pts):
                _add(msp, Line(a, b))
        else:
            _add(msp, s)
    return _bytes(doc)


def splines(res: TemplateResult) -> bytes:
    """Arcs as exact rational splines (as CAD programs often export circles)."""
    from ezdxf.math import rational_bspline_from_arc

    doc = _doc()
    msp = doc.modelspace()
    for s in segments(res.drawing):
        if isinstance(s, Arc):
            a0, a1 = math.degrees(s.start_angle), math.degrees(s.end_angle)
            if not s.ccw:
                a0, a1 = a1, a0
            bs = rational_bspline_from_arc(center=(s.c[0], s.c[1]), radius=s.radius, start_angle=a0, end_angle=a1)
            msp.add_rational_spline(
                bs.control_points, bs.weights(), degree=bs.degree, knots=bs.knots(), dxfattribs={"layer": "CUT"}
            )
        else:
            _add(msp, s)
    return _bytes(doc)


def blocks(res: TemplateResult) -> bytes:
    """Each part in its own block; every second part inserted mirrored (its block holds the mirror image)."""
    doc = _doc()
    msp = doc.modelspace()
    for n, part in enumerate(res.drawing.parts):
        x0, y0, _, _ = part.bbox()
        block = doc.blocks.new(f"PART{n}")
        mirrored = n % 2 == 1
        for c in part.contours:
            for s in c.segs:
                local = s.translated((-x0, -y0))
                if mirrored:  # store the mirror image about x = 0, insert with xscale = -1 at the right edge
                    local = _mirror(local)
                _add(block, local)
        if mirrored:
            msp.add_blockref(f"PART{n}", (x0, y0), dxfattribs={"xscale": -1, "layer": "CUT"})
        else:
            msp.add_blockref(f"PART{n}", (x0, y0), dxfattribs={"layer": "CUT"})
    return _bytes(doc)


def _mirror(s: Segment) -> Segment:
    def m(p: Pt) -> Pt:
        return (-p[0], p[1])

    if isinstance(s, Line):
        return Line(m(s.a), m(s.b))
    return Arc(m(s.a), m(s.b), m(s.c), not s.ccw)


def inches(res: TemplateResult) -> bytes:
    """Numbers in inches in a file that declares no unit."""
    doc = _doc(units=0)
    msp = doc.modelspace()
    for s in segments(res.drawing):
        _add(msp, s, k=1 / 25.4)
    return _bytes(doc)


def shared_edges() -> tuple[TemplateResult, bytes]:
    """Egg-crate strips laid out touching (spacing 0): each common end edge drawn once."""
    res = TEMPLATES.get("egg_crate").generate(
        EggCrateSettings(size=Size.of("200x150x50"), thickness=3.0, cells_l=2, cells_w=2, part_spacing=0.0)
    )
    doc = _doc()
    msp = doc.modelspace()
    seen: set[tuple[object, ...]] = set()
    from slotfit.geom import segment_key

    for s in segments(res.drawing):
        k = segment_key(s, 6)
        if k in seen:
            continue
        seen.add(k)
        _add(msp, s)
    return res, _bytes(doc)


def colour_pockets(res: TemplateResult) -> bytes:
    """The holes of every part on a green layer: with the rule {match: '#00ff00', as: pocket, depth: 6} they are pockets."""
    doc = _doc()
    msp = doc.modelspace()
    for p in res.drawing.parts:
        for i, c in enumerate(p.contours):
            for s in c.segs:
                if i == 0:
                    _add(msp, s)
                else:
                    _add(msp, s, layer="GREEN", colour=(0, 255, 0))
    return _bytes(doc)


POCKET_RULE = LayerRule.model_validate({"match": "#00ff00", "as": "pocket", "depth": 6})


def messy_cases() -> list[tuple[str, TemplateResult, bytes, Project]]:
    gapped = Project()
    gapped.repair.close_offered_gaps = True
    inch = Project(units="in")
    pockets = Project(layers=[POCKET_RULE])
    cases: list[tuple[str, TemplateResult, bytes, Project]] = []
    builders: list[tuple[str, str, Callable[[TemplateResult], bytes], Project]] = [
        ("split", "finger_box", split_lines, Project()),
        ("split", "tab_box", split_lines, Project()),
        ("doubled", "tray", doubled_lines, Project()),
        ("doubled", "tab_box", doubled_lines, Project()),
        ("gaps", "finger_box", gaps, gapped),
        ("gaps", "egg_crate", gaps, gapped),
        ("polygonised", "tab_box", polygonised_arcs, Project()),
        ("splines", "tab_box", splines, Project()),
        ("blocks", "tab_box", blocks, Project()),
        ("blocks", "finger_box", blocks, Project()),
        ("inches", "tray", inches, inch),
        ("pockets", "tab_box", colour_pockets, pockets),
    ]
    for name, key, build, project in builders:
        res = clean(key)
        cases.append((f"{name}-{key}", res, build(res), project))
    res, data = shared_edges()
    cases.append(("shared-egg_crate", res, data, Project()))
    return cases


# --------------------------------------------------------------------------------------------------------------------
# Hand-drawn

HAND = {  # quality -> (wobble, tilt [°], corner overshoot/gap)
    "rough": (0.1, 1.5, 0.25),
    "hand_drawn": (0.4, 4.0, 0.9),
}
HAND_ROTATION = 17.0  # [°]
POINT_SPACING = 4.0  # [mm] between wobbly points


def hand_template(quality: str) -> TemplateResult:
    if quality == "rough":
        return TEMPLATES.get("egg_crate").generate(
            EggCrateSettings(size=Size.of("200x150x60"), thickness=4.0, cells_l=2, cells_w=2, overhang=20)
        )
    return TEMPLATES.get("egg_crate").generate(
        EggCrateSettings(size=Size.of("240x160x80"), thickness=6.0, cells_l=2, cells_w=2, overhang=30)
    )


def rotated(d: Drawing, degrees: float) -> list[list[Segment]]:
    """Each part's outline, the whole layout rotated about the origin (so the parts stay apart)."""
    a = math.radians(degrees)
    return [[Line(rotate(s.a, a), rotate(s.b, a)) for s in p.outer.segs] for p in d.parts]


def hand_drawn(quality: str) -> tuple[TemplateResult, list[list[Segment]], bytes]:
    """(clean template, its outlines rotated by 17°, the hand-drawn DXF)."""
    wobble, tilt, overshoot = HAND[quality]
    rng = random.Random(SEED + (7 if quality == "rough" else 11))
    res = hand_template(quality)
    outlines = rotated(res.drawing, HAND_ROTATION)
    doc = _doc()
    msp = doc.modelspace()
    for n, outline in enumerate(outlines):
        bezier = n == 0  # one outline traced as wobbly Béziers (splines)
        for s in outline:
            assert isinstance(s, Line)
            m = s.midpoint()
            # the direction is off by up to `tilt`, but never so much that an end moves sideways by more than half the
            # corner budget: the corners stay within the join tolerance, as SPEC §13 asks
            cap = math.degrees(math.asin(min(1.0, (overshoot / 2) / (s.length / 2))))
            angle = math.radians(rng.uniform(-min(tilt, cap), min(tilt, cap)))
            a, b = rotate(s.a, angle, m), rotate(s.b, angle, m)
            d = (b[0] - a[0], b[1] - a[1])
            length = math.hypot(*d)
            u = (d[0] / length, d[1] / length)
            e0, e1 = rng.uniform(-overshoot, overshoot), rng.uniform(-overshoot, overshoot)
            a = (a[0] - u[0] * e0, a[1] - u[1] * e0)
            b = (b[0] + u[0] * e1, b[1] + u[1] * e1)
            n_in = max(1, int(length // POINT_SPACING))
            pts = [a]
            for k in range(1, n_in + 1):
                p = lerp(a, b, k / (n_in + 1))
                off = rng.uniform(-wobble, wobble)
                pts.append((p[0] - u[1] * off, p[1] + u[0] * off))
            pts.append(b)
            if bezier and len(pts) >= 3:
                msp.add_spline(pts, dxfattribs={"layer": "CUT"})
            else:
                for p, q in itertools.pairwise(pts):
                    _add(msp, Line(p, q))
    return res, outlines, _bytes(doc)
