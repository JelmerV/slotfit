"""The template oracle (SPEC §13), the main test.

For each template and random sizes and thicknesses: generate at t1 with explicit values, export to DXF and SVG, open the
file again, detect, re-fit to t2 (keep_outside with outside sizes, keep_inside with inside sizes) and compare with the
template's own output at t2: the same segments within 1e-6 mm, the same features by kind and count, the same position
links. Tray: walls and bottom exactly except the divider mortises; dividers, their mortises and cross-laps within
|t2 − t1|.

Ranges (DECISIONS.md): thicknesses are multiples of 0.1 mm in [2, 6]; every finger, tab, gap and web is at least
2 × max(t1, t2) long; sizes are whole multiples of the finger segments so every coordinate survives SVG's 4 decimals.
"""

from __future__ import annotations

from collections import Counter

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from slotfit.exporters import PRESETS, write
from slotfit.geom import Segment
from slotfit.model import Feature, Part
from slotfit.pipeline import Analysis, analyse, apply
from slotfit.settings import EggCrateSettings, FingerBoxSettings, Group, Machine, Project, Size, TabBoxSettings, TraySettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult
from tests.helpers import unmatched

EXACT = 1e-6
SETTINGS = settings(max_examples=30, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])
thickness = st.integers(20, 60).map(lambda v: v / 10)


def pair() -> st.SearchStrategy[tuple[float, float]]:
    return st.tuples(thickness, thickness).filter(lambda p: abs(p[0] - p[1]) >= 0.2)


def norm(p: Part, contours: list[int] | None = None) -> list[Segment]:
    x0, y0, _, _ = p.bbox()
    idx = range(len(p.contours)) if contours is None else contours
    return [s.translated((-x0, -y0)) for i in idx for s in p.contours[i].segs]


def links(features: list[Feature]) -> Counter[tuple[str, str, float]]:
    return Counter((f.kind, f.position.reference, f.position.k) for f in features if f.position is not None and f.position.on)


def refit(r1: TemplateResult, t2: float, fmt: str, anchor: str) -> tuple[Analysis, list[Part]]:
    data = write(r1.drawing, fmt, PRESETS["simple"])
    a = analyse(data, f"template.{fmt}", Project())
    assert a.groups, "no thickness detected"
    project = Project(
        groups=[Group(name=a.groups[0].name, target=t2, fit="custom", clearance=0.0, depth_anchor=anchor)],
        machine=Machine(process="none"),
    )
    result = apply(a, project)
    rolled = [p.message for p in result.problems if p.code == "rolled_back"]
    assert not rolled, rolled
    assert not [p for p in result.problems if p.severity == "error"], [p.message for p in result.problems]
    return a, result.drawing.parts


def compare(r1: TemplateResult, r2: TemplateResult, t1: float, t2: float, anchor: str, loose: set[str] | None = None) -> None:
    """``loose``: template part names compared within |t2 − t1| (tray dividers); their holes too for walls."""
    loose = loose or set()
    for fmt in ("dxf", "svg"):
        a, parts = refit(r1, t2, fmt, anchor)
        assert a.groups[0].design == t1 or abs(a.groups[0].design - t1) < 1e-9
        assert Counter(f.kind for f in a.features) == Counter(f.kind for f in r2.features), fmt
        assert links(a.features) == links(r2.features), fmt
        got = {r1.names[p.label]: p for p in parts}
        for want in r2.drawing.parts:
            name = r2.names[want.label]
            have = got[name]
            near = abs(t2 - t1) + EXACT  # every coordinate within |t2 − t1|
            if name in loose:
                missing, extra = unmatched(norm(want), norm(have), near, per_coordinate=True)
            elif loose and len(want.contours) > 1:  # a tray wall: exact outline, its divider mortises within |t2 − t1|
                missing, extra = unmatched(norm(want, [0]), norm(have, [0]), EXACT)
                holes_w, holes_h = list(range(1, len(want.contours))), list(range(1, len(have.contours)))
                m2, e2 = unmatched(norm(want, holes_w), norm(have, holes_h), near, per_coordinate=True)
                missing, extra = missing + m2, extra + e2
            else:
                missing, extra = unmatched(norm(want), norm(have), EXACT)
            assert not missing and not extra, (
                f"{fmt} {name}: {len(missing)} missing {missing[:2]}, {len(extra)} extra {extra[:2]}"
            )


@SETTINGS
@given(
    pair(),
    st.sampled_from([5, 7]),
    st.integers(14, 24),
    st.integers(14, 24),
    st.integers(14, 24),
    st.sampled_from(["outside", "inside"]),
    st.sampled_from(["closed", "open"]),
)
def test_oracle_finger_box(ts: tuple[float, float], n: int, sl: int, sw: int, sh: int, sizes: str, top: str) -> None:
    t1, t2 = ts

    def make(t: float) -> FingerBoxSettings:
        return FingerBoxSettings(
            size=Size(length=n * sl, width=n * sw, height=n * sh), sizes=sizes, thickness=t, finger_count=n, top=top
        )

    gen = TEMPLATES.get("finger_box")
    compare(gen.generate(make(t1)), gen.generate(make(t2)), t1, t2, "keep_inside" if sizes == "inside" else "keep_outside")


@SETTINGS
@given(pair(), st.integers(1, 3), st.integers(1, 3), st.integers(20, 40), st.integers(20, 40), st.integers(20, 40))
def test_oracle_egg_crate(ts: tuple[float, float], cl: int, cw: int, sl: int, sw: int, h2: int) -> None:
    t1, t2 = ts
    overhang = 25.0

    def make(t: float) -> EggCrateSettings:
        return EggCrateSettings(
            size=Size(length=2 * overhang + cl * sl, width=2 * overhang + cw * sw, height=2 * h2),
            thickness=t,
            cells_l=cl,
            cells_w=cw,
            overhang=overhang,
        )

    gen = TEMPLATES.get("egg_crate")
    compare(gen.generate(make(t1)), gen.generate(make(t2)), t1, t2, "keep_outside")


@SETTINGS
@given(
    pair(),
    st.sampled_from([5, 7]),
    st.integers(14, 24),
    st.sampled_from([2, 3]),
    st.integers(12, 20),
    st.integers(17, 30),
    st.integers(0, 1),
    st.sampled_from(["outside", "inside"]),
    st.sampled_from(["none", "M3"]),
)
def test_oracle_tab_box(
    ts: tuple[float, float], n: int, sh: int, tabs: int, tw: int, gap: int, odd: int, sizes: str, fastening: str
) -> None:
    t1, t2 = ts
    pitch = tw + gap
    # end shoulders ≥ 2 × max t (12 mm) at the thickest sheet and, at the thinnest, still shorter than the gaps
    # between tabs (≤ 16 < 17 mm): the nut stays in a gap between tabs, which does not move with t (§4.6)
    shoulder = 12
    body = (tabs - 1) * pitch + tw + 2 * shoulder
    other = body + 2 * odd  # the other bottom edge, a little longer or the same

    def make(t: float) -> TabBoxSettings:
        if sizes == "inside":
            size = Size(length=body, width=other, height=n * sh)
        else:
            size = Size(length=body + 12, width=other + 12, height=n * sh)
        return TabBoxSettings(
            size=size,
            sizes=sizes,
            thickness=t,
            tabs_per_edge=tabs,
            tab_width=tw,
            tab_pitch=pitch,
            finger_count=n,
            fastening=fastening,
        )

    gen = TEMPLATES.get("tab_box")
    compare(gen.generate(make(t1)), gen.generate(make(t2)), t1, t2, "keep_inside" if sizes == "inside" else "keep_outside")


@SETTINGS
@given(
    pair(),
    st.sampled_from([2, 3]),
    st.sampled_from([2, 3]),
    st.integers(16, 20),
    st.sampled_from([5, 7]),
    st.sampled_from([5, 7]),
    st.sampled_from([5, 7]),
    st.sampled_from(["outside", "inside"]),
)
def test_oracle_tray(ts: tuple[float, float], rows: int, cols: int, s: int, nl: int, nw: int, nh: int, sizes: str) -> None:
    t1, t2 = ts
    if nl * s < cols * 32 or nw * s < rows * 32:
        nl, nw = 7, 7  # room for compartments wider than 3 × max t (no stray position links)

    def make(t: float) -> TraySettings:
        return TraySettings(
            size=Size(length=nl * s, width=nw * s, height=nh * s),
            sizes=sizes,
            thickness=t,
            rows=rows,
            columns=cols,
            finger_width=s,
        )

    gen = TEMPLATES.get("tray")
    r1, r2 = gen.generate(make(t1)), gen.generate(make(t2))
    dividers = {n for n in r2.names.values() if n.startswith("divider")}
    compare(r1, r2, t1, t2, "keep_inside" if sizes == "inside" else "keep_outside", loose=dividers)
