"""Draw the illustrations of docs/CHOICES.md as SVG files in docs/img/.

Pure Python, no dependencies: `python docs/diagrams/make_diagrams.py`. The relief shapes are computed with the
formulas of SPEC.md §7.4, so the pictures are the geometry slotfit will write, not sketches of it. Every drawing is
in millimetres, mapped to pixels by a Frame (y up, as in DXF).
"""

import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "img"

# Colours: one meaning each, the same in every drawing (see the legend in CHOICES.md).
INK = "#1f2937"
MUTED = "#6b7280"
MAT = "#ecd5ab"  # material of the part
MAT_EDGE = "#7c5a2a"
VOID = "#ffffff"
MATE = "#3b82f6"  # the mating part
NEW = "#ea580c"  # what slotfit moved or added
OLD = "#9ca3af"  # the original, dashed
BAD = "#dc2626"  # material left in a corner (the mating corner hits it)
OK = "#16a34a"
FONT = "font-family='Inter, Segoe UI, Helvetica, Arial, sans-serif'"

Pt = tuple[float, float]


def fmt(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


class Canvas:
    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.items: list[str] = []
        self.defs: list[str] = [
            f"<marker id='arr' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
            f"<path d='M0,0 L10,5 L0,10 z' fill='{INK}'/></marker>",
            f"<marker id='arrn' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'>"
            f"<path d='M0,0 L10,5 L0,10 z' fill='{NEW}'/></marker>",
        ]
        self.clips = 0

    def add(self, item: str) -> None:
        self.items.append(item)

    def text(
        self, x: float, y: float, s: str, size: int = 14, anchor: str = "middle", color: str = INK, weight: str = "normal"
    ) -> None:
        s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.add(
            f"<text x='{fmt(x)}' y='{fmt(y)}' font-size='{size}' text-anchor='{anchor}' fill='{color}' font-weight='{weight}' xml:space='preserve' {FONT}>{s}</text>"
        )

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: str,
        stroke: str = "none",
        rx: float = 0,
        width: float = 1.2,
        dash: str = "",
    ) -> None:
        d = f" stroke-dasharray='{dash}'" if dash else ""
        self.add(
            f"<rect x='{fmt(x)}' y='{fmt(y)}' width='{fmt(w)}' height='{fmt(h)}' rx='{fmt(rx)}' fill='{fill}' stroke='{stroke}' stroke-width='{width}'{d}/>"
        )

    def line(self, a: Pt, b: Pt, color: str = INK, width: float = 1.2, dash: str = "", arrow: str = "") -> None:
        d = f" stroke-dasharray='{dash}'" if dash else ""
        m = ""
        if arrow:
            mk = "arrn" if color == NEW else "arr"
            if arrow in ("end", "both"):
                m += f" marker-end='url(#{mk})'"
            if arrow in ("start", "both"):
                m += f" marker-start='url(#{mk})'"
        self.add(
            f"<line x1='{fmt(a[0])}' y1='{fmt(a[1])}' x2='{fmt(b[0])}' y2='{fmt(b[1])}' stroke='{color}' stroke-width='{width}'{d}{m}/>"
        )

    def clip(self, points: list[Pt]) -> str:
        self.clips += 1
        cid = f"c{self.clips}"
        self.defs.append(f"<clipPath id='{cid}'><path d='{path_d(points, True)}'/></clipPath>")
        return cid

    def save(self, name: str) -> None:
        OUT.mkdir(parents=True, exist_ok=True)
        body = "\n".join(self.items)
        svg = (
            f"<svg xmlns='http://www.w3.org/2000/svg' width='{self.width}' height='{self.height}' viewBox='0 0 {self.width} {self.height}'>\n"
            f"<defs>{''.join(self.defs)}</defs>\n"
            f"<rect width='100%' height='100%' fill='#ffffff'/>\n{body}\n</svg>\n"
        )
        (OUT / name).write_text(svg, encoding="utf-8")


def path_d(points: list[Pt], closed: bool) -> str:
    d = "M" + " L".join(f"{fmt(x)},{fmt(y)}" for x, y in points)
    return d + (" Z" if closed else "")


class Frame:
    """Millimetres to pixels: (ox, oy) is where the mm origin lands, k pixels per mm, y up."""

    def __init__(self, canvas: Canvas, ox: float, oy: float, k: float) -> None:
        self.c, self.ox, self.oy, self.k = canvas, ox, oy, k

    def p(self, pt: Pt) -> Pt:
        return (self.ox + pt[0] * self.k, self.oy - pt[1] * self.k)

    def poly(
        self,
        pts: list[Pt],
        closed: bool = True,
        fill: str = "none",
        stroke: str = INK,
        width: float = 1.4,
        dash: str = "",
        opacity: float = 1.0,
        clip: str = "",
    ) -> None:
        d = f" stroke-dasharray='{dash}'" if dash else ""
        cl = f" clip-path='url(#{clip})'" if clip else ""
        op = f" fill-opacity='{opacity}'" if opacity < 1 else ""
        self.c.add(
            f"<path d='{path_d([self.p(q) for q in pts], closed)}' fill='{fill}'{op} stroke='{stroke}' stroke-width='{width}' stroke-linejoin='round'{d}{cl}/>"
        )

    def box(self, x0: float, y0: float, x1: float, y1: float, **kw: object) -> None:
        self.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True, **kw)  # type: ignore[arg-type]

    def line(self, a: Pt, b: Pt, **kw: object) -> None:
        self.c.line(self.p(a), self.p(b), **kw)  # type: ignore[arg-type]

    def text(self, pt: Pt, s: str, dy: float = 0, **kw: object) -> None:
        x, y = self.p(pt)
        self.c.text(x, y + dy, s, **kw)  # type: ignore[arg-type]

    def dim(
        self, a: Pt, b: Pt, label: str, side: float = 0, color: str = INK, size: int = 12, tdx: float = 0, tdy: float = -5
    ) -> None:
        """A dimension line from a to b with arrows both ends and a label at the middle."""
        self.line(a, b, color=color, width=1, arrow="both")
        mx, my = self.p(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        self.c.text(mx + tdx, my + tdy + side, label, size=size, color=color)

    def clip_box(self, x0: float, y0: float, x1: float, y1: float) -> str:
        return self.c.clip([self.p(q) for q in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]])


# ---------------------------------------------------------------------------------------------------------------------
# Corner relief geometry (SPEC §7.4). Local frame: the vertex at the origin, the opening in the first quadrant, the wall
# the boundary arrives along is x = 0 (coming down), the wall it leaves along is y = 0 (going right).


def arc(c: Pt, r: float, a0: float, a1: float, n: int = 48) -> list[Pt]:
    return [(c[0] + r * math.cos(a0 + (a1 - a0) * i / n), c[1] + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def corner_sharp(r: float, u: float) -> list[Pt]:
    return [(0.0, 0.0)]


def corner_round(r: float, u: float) -> list[Pt]:
    """No relief: the cutter leaves its own radius."""
    return arc((r, r), r, math.pi, 1.5 * math.pi)


def corner_dogbone(r: float, u: float) -> list[Pt]:
    s = r + u
    cx = cy = s / math.sqrt(2)
    if cx >= r:  # the cutter's own corner is within the allowance
        return corner_round(r, u)
    y_hi = cy + math.sqrt(r * r - cx * cx)
    x_hi = cx + math.sqrt(r * r - cy * cy)
    a1 = math.atan2(y_hi - cy, -cx)
    a2 = math.atan2(-cy, x_hi - cx) + 2 * math.pi
    return arc((cx, cy), r, a1, a2)


def corner_tbone_leave(r: float, u: float) -> list[Pt]:
    """T-bone into the wall the boundary leaves along (y = 0); the arriving wall stays straight."""
    e = math.sqrt(2 * r * u + u * u)
    if e >= r:
        return corner_round(r, u)
    a2 = math.atan2(-e, math.sqrt(r * r - e * e)) + 2 * math.pi
    return arc((r, e), r, math.pi, a2)


def corner_tbone_arrive(r: float, u: float) -> list[Pt]:
    """T-bone into the wall the boundary arrives along (x = 0): the mirror image of corner_tbone_leave."""
    return [(y, x) for x, y in reversed(corner_tbone_leave(r, u))]


def leftover(style: str, r: float, u: float) -> list[Pt]:
    """The material a cutter leaves in the corner (red in the drawings), or [] when there is none."""
    if style == "round":
        return [(0, 0), *arc((r, r), r, math.pi, 1.5 * math.pi)]
    if style == "dogbone":
        s = r + u
        c = s / math.sqrt(2)
        if c >= r:
            return leftover("round", r, u)
        if u <= 0:
            return []
        y_lo = c - math.sqrt(r * r - c * c)
        a1 = math.atan2(y_lo - c, -c)
        a2 = math.atan2(-c, y_lo - c)
        return [(0, 0), *arc((c, c), r, a1, a2)]
    if style in ("tbone_leave", "tbone_arrive"):
        e = math.sqrt(2 * r * u + u * u)
        if u <= 0:
            return []
        a2 = math.atan2(-e, -math.sqrt(r * r - e * e)) + 2 * math.pi
        pts = [(0, 0), *arc((r, e), r, math.pi, a2)]
        return pts if style == "tbone_leave" else [(y, x) for x, y in pts]
    return []


STYLES = {
    "sharp": corner_sharp,
    "round": corner_round,
    "dogbone": corner_dogbone,
    "tbone_leave": corner_tbone_leave,
    "tbone_arrive": corner_tbone_arrive,
}


def place(local: list[Pt], v: Pt, ex: Pt, ey: Pt) -> list[Pt]:
    return [(v[0] + x * ex[0] + y * ey[0], v[1] + x * ex[1] + y * ey[1]) for x, y in local]


def opening(x0: float, y0: float, x1: float, y1: float, corners: dict[str, str], r: float, u: float) -> list[Pt]:
    """A rectangular opening (counter-clockwise) with a relief style per corner: keys bl, br, tr, tl.

    At each corner the boundary arrives along one wall and leaves along the next; `ex` points along the wall it leaves,
    `ey` back along the wall it arrived on, so every corner uses the same local frame.
    """
    spec = [
        ("bl", (x0, y0), (1, 0), (0, 1)),
        ("br", (x1, y0), (0, 1), (-1, 0)),
        ("tr", (x1, y1), (-1, 0), (0, -1)),
        ("tl", (x0, y1), (0, -1), (1, 0)),
    ]
    pts: list[Pt] = []
    for key, v, ex, ey in spec:
        pts += place(STYLES[corners.get(key, "sharp")](r, u), v, ex, ey)
    return pts


def leftovers(fr: Frame, x0: float, y0: float, x1: float, y1: float, corners: dict[str, str], r: float, u: float) -> None:
    spec = {
        "bl": ((x0, y0), (1, 0), (0, 1)),
        "br": ((x1, y0), (0, 1), (-1, 0)),
        "tr": ((x1, y1), (-1, 0), (0, -1)),
        "tl": ((x0, y1), (0, -1), (1, 0)),
    }
    for key, style in corners.items():
        pts = leftover(style, r, u)
        if pts:
            v, ex, ey = spec[key]
            fr.poly(place(pts, v, ex, ey), fill=BAD, stroke="none", opacity=0.85)


def part(fr: Frame, x0: float, y0: float, x1: float, y1: float, holes: list[list[Pt]], open_edges: bool = True) -> None:
    """A part: a material rectangle with openings cut out (clipped to the part), outlined."""
    fr.box(x0, y0, x1, y1, fill=MAT, stroke="none")
    cid = fr.clip_box(x0, y0, x1, y1)
    for h in holes:
        fr.poly(h, fill=VOID, stroke="none", clip=cid)
    # outline: the part edge, then the openings' edges inside the part
    fr.box(x0, y0, x1, y1, fill="none", stroke=MAT_EDGE, width=1.6)
    for h in holes:
        fr.poly(h, fill=VOID, stroke="none", clip=cid)
        fr.poly(h, fill="none", stroke=MAT_EDGE, width=1.6, clip=cid)


def legend(c: Canvas, x: float, y: float, items: list[tuple[str, str]]) -> None:
    for label, kind in items:
        if kind == "mat":
            c.rect(x, y - 11, 22, 14, MAT, MAT_EDGE)
        elif kind == "mate":
            c.add(f"<rect x='{x}' y='{y - 11}' width='22' height='14' fill='{MATE}' fill-opacity='0.25' stroke='{MATE}'/>")
        elif kind == "old":
            c.line((x, y - 4), (x + 22, y - 4), OLD, 2, "5 4")
        elif kind == "new":
            c.line((x, y - 4), (x + 22, y - 4), NEW, 2.4)
        elif kind == "gap":
            c.rect(x, y - 11, 22, 14, MATE)
        elif kind == "step":
            c.rect(x, y - 11, 22, 14, NEW)
        elif kind == "bad":
            c.rect(x, y - 11, 22, 14, BAD)
        c.text(x + 30, y, label, 13, "start", MUTED)
        x += 40 + 7.2 * len(label)


# ---------------------------------------------------------------------------------------------------------------------
# The drawings


def pipeline() -> None:
    c = Canvas(1180, 250)
    steps = [
        ("Import", "DXF, SVG, PDF, …;\nunits, layers, depths"),
        ("Repair", "gaps, double lines,\nsplines, shared edges"),
        ("Parts", "closed contours,\nholes, pockets"),
        ("Detect", "thickness t₀,\nfeatures, links, mates"),
        ("Adjust", "thickness, fit,\nanchor, position"),
        ("Corners", "relief style,\nallowance, auto"),
        ("Check", "cutter fits, webs,\ncollisions"),
        ("Export", "DXF / SVG, layers,\nreport, project"),
    ]
    w, gap, y = 122, 22, 70
    for i, (name, sub) in enumerate(steps):
        x = 20 + i * (w + gap)
        user = name in ("Adjust", "Corners")
        c.rect(x, y, w, 92, "#fff7ed" if user else "#f3f4f6", NEW if user else "#d1d5db", 10, 1.6)
        c.text(x + w / 2, y + 28, name, 16, weight="bold", color=NEW if user else INK)
        for j, s in enumerate(sub.split("\n")):
            c.text(x + w / 2, y + 52 + j * 17, s, 12, color=MUTED)
        if i < len(steps) - 1:
            c.line((x + w + 2, y + 46), (x + w + gap - 2, y + 46), INK, 1.4, arrow="end")
    c.rect(20, 190, 3 * (w + gap) - gap, 36, "#eff6ff", MATE, 8)
    c.text(
        20 + (3 * (w + gap) - gap) / 2,
        213,
        "Template (box, tray, egg-crate, tab box): features known exactly, detection skipped",
        13,
        color="#1d4ed8",
    )
    c.line((20 + 3 * (w + gap) - gap + 2, 208), (20 + 4 * (w + gap) + w / 2, y + 94), "#1d4ed8", 1.4, arrow="end")
    c.text(590, 36, "slotfit pipeline — the orange steps are what the user sets in the form", 15, color=INK, weight="bold")
    c.save("pipeline.svg")


def measures() -> None:
    c = Canvas(1100, 330)
    t = 6.0
    k = 7.0
    # slot: gap measure
    fr = Frame(c, 40, 250, k)
    part(fr, 0, 0, 34, 26, [opening(14, 12, 14 + t, 40, {}, 0, 0)])
    fr.dim((14, 20), (20, 20), "≈ t", tdy=-8, color=NEW)
    fr.text((17, 0), "slot: gap ≈ t (width)", dy=28, size=14)
    # mortise: gap measure
    fr = Frame(c, 330, 250, k)
    part(fr, 0, 0, 40, 26, [opening(8, 10, 32, 10 + t, {}, 0, 0)])
    fr.dim((34, 10), (34, 16), "", color=NEW)
    fr.text((36.5, 13), "≈ t", dy=5, size=12, color=NEW)
    fr.text((20, 0), "mortise: short side ≈ t", dy=28, size=14)
    # finger edge: step measure
    fr = Frame(c, 650, 250, k)
    outline = [(0, t), (8, t), (8, 0), (16, 0), (16, t), (24, t), (24, 0), (32, 0), (32, t), (40, t), (40, 26), (0, 26)]
    fr.poly(outline, fill=MAT, stroke=MAT_EDGE, width=1.6)
    fr.dim((44, 0), (44, t), "", color=NEW)
    fr.text((46.5, 3), "≈ t", dy=5, size=12, color=NEW)
    fr.line((0, 0), (40, 0), color=OLD, dash="4 4")
    fr.text((20, 0), "finger edge: step ≈ t (depth)", dy=28, size=14)
    c.text(
        550, 30, "What detection looks for: another sheet of thickness t passes through or sits in this one", 15, weight="bold"
    )
    c.text(
        550,
        52,
        "Gap measures set widths, step measures set depths; a distance of k·t to an edge is a position link (k = ½, 1, 1½, 2)",
        13,
        color=MUTED,
    )
    c.save("measures.svg")


def thickness_histogram() -> None:
    c = Canvas(900, 330)
    x0, y0, w, _h = 70, 270, 780, 190
    c.line((x0, y0), (x0 + w, y0), INK)
    lo, hi = 1.0, 8.0

    def X(v: float) -> float:
        return x0 + (v - lo) / (hi - lo) * w

    data = {  # value: (gap measures, step measures)  — an illustration, not real data
        1.6: (0, 2),
        2.2: (1, 0),
        2.85: (22, 0),
        3.0: (0, 24),
        4.5: (1, 1),
        6.0: (4, 0),
        7.2: (0, 1),
    }
    scale = 6.2
    for v, (g, s) in data.items():
        bx = X(v) - 9
        c.rect(bx, y0 - g * scale, 18, g * scale, MATE)
        c.rect(bx, y0 - (g + s) * scale, 18, s * scale, NEW)
    for v in range(1, 9):
        c.line((X(v), y0), (X(v), y0 + 5), INK)
        c.text(X(v), y0 + 22, f"{v} mm", 12, color=MUTED)
    c.rect(X(2.7), 40, X(3.15) - X(2.7), y0 - 40, "none", OK, 6, 1.6, "6 4")
    c.text(X(3.25), 70, "cluster t₀ = 3.0 mm: 46 measures,", 13, "start", OK, "bold")
    c.text(X(3.25), 88, "slots (2.85) and fingers (3.00) together", 13, "start", OK)
    c.text(X(3.25), 106, "→ built-in fit −0.15 mm reported", 13, "start", OK)
    c.text(X(6.0), y0 - 40, "6 mm: 4 — offered as an alternative", 12, "middle", MUTED)
    c.text(450, 24, "Design thickness estimate (illustration)", 15, weight="bold")
    legend(c, x0, 312, [("gap measures (widths)", "gap"), ("step measures (depths)", "step")])
    c.save("thickness-estimate.svg")


def repair() -> None:
    c = Canvas(1000, 370)
    k = 4.0
    fl = Frame(c, 50, 270, k)
    # messy: a box part drawn as loose lines with a gap, a doubled line, a polygonised arc and a shared edge
    fl.poly([(0, 0), (48, 0)], closed=False, stroke=INK)
    fl.poly([(48.0, 0.6), (48, 40)], closed=False, stroke=INK)  # gap of 0.6 at the corner
    fl.poly([(48, 40), (0, 40)], closed=False, stroke=INK)
    fl.poly([(48, 40.4), (20, 40.4)], closed=False, stroke=BAD, width=1.2)  # double line, slightly off
    fl.poly([(0, 40), (0, 0)], closed=False, stroke=INK)
    pts = [(24 + 8 * math.cos(a * math.pi / 8), 20 + 8 * math.sin(a * math.pi / 8)) for a in range(17)]
    fl.poly(pts, closed=False, stroke=INK)  # polygonised circle
    fl.poly([(48, 0), (96, 0), (96, 40), (48, 40)], closed=False, stroke=INK)  # second part sharing the edge x = 48
    for q in [(48, 0), (48, 0.6)]:
        x, y = fl.p(q)
        c.add(f"<circle cx='{fmt(x)}' cy='{fmt(y)}' r='4' fill='none' stroke='{BAD}' stroke-width='1.6'/>")
    fl.text((24, 40), "double line", dy=-12, size=12, color=BAD)
    fl.text((60, 0), "gap 0.6 mm", dy=22, size=12, color=BAD)
    fl.text((24, 12), "16 short lines", dy=14, size=11, color=MUTED)
    fl.text((72, 20), "shared edge", dy=4, size=12, color=MUTED)
    fl.text((48, 40), "As downloaded", dy=-40, size=15, weight="bold")
    c.line((470, 190), (530, 190), INK, 2, arrow="end")
    fr = Frame(c, 560, 270, k)
    fr.box(0, 0, 46, 40, fill=MAT, stroke=MAT_EDGE, width=1.6)
    fr.poly(
        [(22 + 8 * math.cos(a * math.pi / 32), 20 + 8 * math.sin(a * math.pi / 32)) for a in range(65)],
        fill=VOID,
        stroke=MAT_EDGE,
        width=1.6,
    )
    fr.box(50, 0, 96, 40, fill=MAT, stroke=MAT_EDGE, width=1.6)
    fr.text((23, 0), "P1", dy=-8, size=12, color=MUTED)
    fr.text((73, 0), "P2", dy=-8, size=12, color=MUTED)
    fr.text((48, 40), "After repair (each fix listed)", dy=-40, size=15, weight="bold")
    for j, s in enumerate(
        [
            "✓ 0.6 mm gap closed (offered: above the join tolerance)",
            "✓ double line removed",
            "✓ 16 lines → 1 arc",
            "✓ shared edge split: P1 and P2 each closed",
        ]
    ):
        c.text(560, 296 + j * 17, s, 12, "start", OK)
    c.save("repair.svg")


def width_anchor() -> None:
    c = Canvas(1000, 340)
    t0, _t, k = 3.0, 4.1, 14.0
    cases = [("centre (default)", -0.55, 0.55), ("left wall fixed", 0.0, 1.1), ("right wall fixed", -1.1, 0.0)]
    for i, (name, dl, dr) in enumerate(cases):
        fr = Frame(c, 60 + i * 320, 260, k)
        x0 = 8.0
        part(fr, 0, 0, 19, 14, [opening(x0 + dl, 4, x0 + t0 + dr, 30, {}, 0, 0)])
        fr.line((x0, 4), (x0, 14), color=OLD, dash="5 4", width=1.6)
        fr.line((x0 + t0, 4), (x0 + t0, 14), color=OLD, dash="5 4", width=1.6)
        fr.line((x0, 4), (x0 + t0, 4), color=OLD, dash="5 4", width=1.6)
        for xx, d in ((x0 + dl, dl), (x0 + t0 + dr, dr)):
            if abs(d) > 1e-9:
                fr.line((xx, 4), (xx, 14), color=NEW, width=2.4)
                fr.line((xx - d, 9), (xx, 9), color=NEW, width=1.3, arrow="end")
        fr.dim((x0 + dl, 2.5), (x0 + t0 + dr, 2.5), "4.1", tdy=18, size=12)
        fr.text((9.5, 0), name, dy=40, size=15, weight="bold")
        fr.text(
            (9.5, 0),
            {0: "the slot's centre line stays", 1: "the left wall stays", 2: "the right wall stays"}[i],
            dy=60,
            size=13,
            color=MUTED,
        )
    c.text(500, 30, "Width anchor: a 3.0 mm slot becomes 4.1 mm (4.0 sheet + 0.1 snug clearance)", 15, weight="bold")
    legend(c, 300, 56, [("drawn (3.0)", "old"), ("moved wall", "new")])
    c.save("width-anchor.svg")


def depth_anchor() -> None:
    c = Canvas(1000, 480)
    t0, t, k = 6.0, 9.0, 3.2
    for i, (name, outer) in enumerate([("keep_outside (default)", True), ("keep_inside", False)]):
        fr = Frame(c, 90 + i * 470, 330, k)
        size0 = 70.0
        if outer:
            o0, o1 = 0.0, size0
            in_old = (t0, size0 - t0)
            in_new = (t, size0 - t)
        else:
            o0, o1 = -(t - t0), size0 + (t - t0)
            in_old = (t0, size0 - t0)
            in_new = in_old
        fr.box(o0, o0, o1, o1, fill=MAT, stroke=MAT_EDGE, width=1.6)
        fr.box(in_new[0], in_new[0], in_new[1], in_new[1], fill=VOID, stroke=MAT_EDGE, width=1.6)
        fr.box(0, 0, size0, size0, fill="none", stroke=OLD, dash="5 4", width=1.4)
        fr.box(in_old[0], in_old[0], in_old[1], in_old[1], fill="none", stroke=OLD, dash="5 4", width=1.4)
        fr.dim((o0, -6), (o1, -6), f"outside {fmt(o1 - o0)}", tdy=20, size=12, color=NEW if not outer else INK)
        fr.dim((in_new[0], 35), (in_new[1], 35), f"inside {fmt(in_new[1] - in_new[0])}", size=12, color=NEW if outer else INK)
        fr.text((35, size0), name, dy=-40, size=15, weight="bold")
        fr.text(
            (35, size0),
            "box outside stays, inside shrinks" if outer else "box inside stays, parts grow",
            dy=-20,
            size=13,
            color=MUTED,
        )
        # a finger edge below: the panel's material above, fingers pointing down (tips = outer line)
        fe = Frame(c, 90 + i * 470, 450, k)
        tip_old, base_old = 0.0, t0
        tip_new, base_new = (0.0, t) if outer else (t0 - t, t0)

        def profile(tip: float, base: float) -> list[Pt]:
            pts: list[Pt] = []
            for j in range(4):
                x = j * 18.0
                pts += [(x, tip), (x + 9, tip), (x + 9, base), (x + 18, base)]
            return pts

        fe.poly([*profile(tip_new, base_new), (72, 16), (0, 16)], fill=MAT, stroke="none")
        fe.poly(profile(tip_old, base_old), closed=False, stroke=OLD, dash="5 4", width=1.4)
        fe.poly(profile(tip_new, base_new), closed=False, stroke=NEW, width=2.2)
        fe.text(
            (80, 4),
            "tips stay, base moves in" if outer else "base stays, tips move out",
            dy=4,
            size=12,
            anchor="start",
            color=MUTED,
        )
    c.text(500, 28, "Depth anchor: the sheet goes from 6 to 9 mm (box section above, a finger edge below)", 15, weight="bold")
    legend(c, 330, 54, [("drawn", "old"), ("result", "new")])
    c.save("depth-anchor.svg")


def position_link() -> None:
    c = Canvas(1000, 380)
    t0, t, k = 6.0, 9.0, 5.0
    d = t - t0
    for i, (name, outside) in enumerate([("keep_outside", True), ("keep_inside", False)]):
        fr = Frame(c, 80 + i * 470, 300, k)
        edge = 0.0 if outside else -2 * d
        near = edge + t
        far = near + t
        holes = [opening(10, near, 60, far, {}, 0, 0)]
        part(fr, 0, edge, 70, 40, holes)
        fr.box(10, t0, 60, 2 * t0, fill="none", stroke=OLD, dash="5 4", width=1.4)
        fr.line((-3, 0), (73, 0), color=OLD, dash="5 4", width=1.2)
        fr.dim((64, edge), (64, near), "k·t = 9", tdx=34, tdy=6, size=12, color=NEW)
        fr.dim((-4, near), (-4, far), "t", tdx=-12, tdy=6, size=12)
        fr.text(
            (35, 40),
            f"{name}: " + ("edge stays, mortise moves in" if outside else "far wall stays, edge moves out 2Δ"),
            dy=-14,
            size=14,
            weight="bold",
        )
    c.text(
        500,
        30,
        "Position link: a base plate with a mortise one thickness (k = 1) in from its edge; 6 → 9 mm",
        15,
        weight="bold",
    )
    legend(c, 350, 58, [("drawn", "old"), ("link", "new")])
    c.save("position-link.svg")


def corner_styles() -> None:
    c = Canvas(1160, 400)
    r, W, D = 1.5, 6.0, 7.0  # a 3 mm cutter in a 6 mm slot
    k = 16.0
    cases = [
        ("no relief", "round", 0.0, "corner stays round (r 1.5):", "the sheet does not seat"),
        ("dogbone, u = 0", "dogbone", 0.0, "", ""),
        ("dogbone, u = 0.3", "dogbone", 0.3, "", ""),
        ("T-bone, u = 0", "tbone_leave", 0.0, "", ""),
        ("T-bone, u = 0.3", "tbone_leave", 0.3, "", ""),
    ]
    for i, (name, style, u, l1, l2) in enumerate(cases):
        fr = Frame(c, 50 + i * 225, 250, k)
        corners = {"bl": style, "br": style if style != "tbone_leave" else "tbone_arrive"}
        if style == "tbone_leave":  # cut into the slot bottom on both sides
            corners = {"bl": "tbone_leave", "br": "tbone_arrive"}
        hole = opening(2, 3, 2 + W, 30, corners, r, u)
        part(fr, 0, 0, 2 * 2 + W, D + 3, [hole])
        leftovers(fr, 2, 3, 2 + W, 30, corners, r, u)
        fr.box(2, 3, 2 + W, D + 3, fill=MATE, stroke=MATE, opacity=0.18, width=1)
        if style == "dogbone":
            s = r + u
            g = r - s * math.sin(math.pi / 4)
            l1, l2 = f"visible gap {g:.2f} mm", "beside the sheet, both walls"
        elif style == "tbone_leave":
            e = math.sqrt(2 * r * u + u * u)
            l1, l2 = f"cuts {r - e:.2f} mm into the bottom", "side walls stay straight"
        fr.text((5, 0), name, dy=34, size=14, weight="bold")
        fr.text((5, 0), l1, dy=54, size=12, color=MUTED)
        fr.text((5, 0), l2, dy=70, size=12, color=MUTED)
    c.text(
        580,
        30,
        "Relief shapes and the corner allowance u (3 mm cutter, 6 mm slot, the blue sheet sits in it)",
        15,
        weight="bold",
    )
    c.text(
        580,
        52,
        "u: how far the cut may stay short of the true corner (red: material left there)",
        12,
        color=MUTED,
    )
    legend(c, 330, 380, [("material", "mat"), ("entering sheet", "mate"), ("left in the corner", "bad")])
    c.save("corner-styles.svg")


def auto_relief() -> None:
    c = Canvas(1160, 440)
    r, u, t = 1.5, 0.2, 6.0
    k = 6.0
    # (a) egg-crate slot: T-bones into the bottom, the crossing sheet covers them
    fr = Frame(c, 40, 320, k)
    corners = {"bl": "tbone_leave", "br": "tbone_arrive"}
    part(fr, 0, 0, 44, 34, [opening(19, 17, 19 + t, 60, corners, r, u)])
    fr.box(19, -2, 19 + t, 36, fill=MATE, stroke=MATE, opacity=0.25, width=1)
    fr.text((22, 0), "slot: T-bones into the bottom", dy=40, size=14, weight="bold")
    fr.text((22, 0), "hidden by the crossing sheet", dy=58, size=12, color=MUTED)
    # (b) through mortise: T-bones into the end walls, under the tab's shoulders
    fr = Frame(c, 420, 320, k)
    corners = {"bl": "tbone_arrive", "br": "tbone_leave", "tr": "tbone_arrive", "tl": "tbone_leave"}
    part(fr, 0, 0, 50, 34, [opening(12, 14, 38, 14 + t, corners, r, u)])
    fr.box(5, 14, 45, 14 + t, fill=MATE, stroke=MATE, opacity=0.25, width=1)
    fr.line((5, 14 + t + 2.5), (12, 14 + t + 2.5), color=MATE, arrow="both", width=1)
    fr.text((8.5, 14 + t + 2.5), "shoulder", dy=-8, size=11, color="#1d4ed8")
    fr.text((25, 0), "mortise: T-bones into the end walls", dy=40, size=14, weight="bold")
    fr.text((25, 0), "under the shoulders on the entry face", dy=58, size=12, color=MUTED)
    # (c) finger edge: dogbones with allowance
    fr = Frame(c, 820, 320, k)
    corners = {"tl": "dogbone", "tr": "dogbone"}
    holes = [opening(8, -5, 8 + 10, t, corners, r, u), opening(28, -5, 28 + 10, t, corners, r, u)]
    part(fr, 0, 0, 46, 34, holes)
    for x in (8, 28):
        fr.box(x, -4, x + 10, t, fill=MATE, stroke=MATE, opacity=0.25, width=1)
    fr.text((23, 0), "finger edge: dogbones, allowance", dy=40, size=14, weight="bold")
    fr.text((23, 0), "nothing covers them; u keeps the gap small", dy=58, size=12, color=MUTED)
    c.text(580, 30, "corners: auto — each relief goes where the mating part (blue) covers it", 15, weight="bold")
    c.text(580, 52, "3 mm cutter, 6 mm sheet, allowance 0.2 mm, seen face-on", 12, color=MUTED)
    c.save("auto-relief.svg")


def blind_housing() -> None:
    c = Canvas(1160, 450)
    r, u, t, depth = 3.0, 0.2, 12.0, 6.0  # a 6 mm cutter, 12 mm sheets, pocket half deep
    k = 5.2
    # top view
    fr = Frame(c, 50, 340, k)
    corners = {"bl": "tbone_arrive", "br": "tbone_leave", "tr": "tbone_arrive", "tl": "tbone_leave"}
    pocket = opening(20, 18, 70, 18 + t, corners, r, u)
    fr.box(0, 0, 90, 48, fill=MAT, stroke=MAT_EDGE, width=1.6)
    fr.poly(pocket, fill="#d6b98a", stroke=MAT_EDGE, width=1.6)
    fr.box(10, 18, 80, 18 + t, fill=MATE, stroke=MATE, opacity=0.25, width=1)
    fr.text((45, 48), "Top view of A: a pocket, 6 mm deep", dy=-14, size=14, weight="bold")
    fr.text((45, 0), "end-wall T-bones at pocket depth, under B's shoulders", dy=22, size=12, color=MUTED)
    fr.text((45, 0), "(the blue band is B standing on A)", dy=40, size=12, color=MUTED)
    # section along the pocket
    fs = Frame(c, 620, 360, k)
    e = math.sqrt(2 * r * u + u * u)
    lobe = r - e
    a_top = 12.0
    fs.box(0, 0, 90, a_top, fill=MAT, stroke="none")
    pocket_sec = [(20 - lobe, a_top), (20 - lobe, a_top - depth), (70 + lobe, a_top - depth), (70 + lobe, a_top)]
    fs.poly(pocket_sec, fill=VOID, stroke="none")
    fs.poly(
        [
            (0, a_top),
            (20 - lobe, a_top),
            (20 - lobe, a_top - depth),
            (70 + lobe, a_top - depth),
            (70 + lobe, a_top),
            (90, a_top),
            (90, 0),
            (0, 0),
        ],
        fill="none",
        stroke=MAT_EDGE,
        width=1.6,
    )
    fs.line((20, a_top), (20, a_top - depth), color=OLD, dash="4 3")
    fs.line((70, a_top), (70, a_top - depth), color=OLD, dash="4 3")
    tab_len = depth - 0.2
    b = [
        (10, a_top + 24),
        (10, a_top),
        (20, a_top),
        (20, a_top - tab_len),
        (70, a_top - tab_len),
        (70, a_top),
        (80, a_top),
        (80, a_top + 24),
    ]
    fs.poly(b, closed=False, fill=MATE, stroke=MATE, opacity=0.25, width=1.4)
    fs.text((45, a_top + 14), "B", size=16, color="#1d4ed8", weight="bold")
    fs.text((45, 0), "A", dy=-14, size=16, color=MAT_EDGE, weight="bold")
    fs.dim((94, a_top), (94, a_top - depth), "6", tdx=12, tdy=5, size=12)
    fs.line((70 + lobe + 3, a_top - depth + 0.1), (82, a_top - depth - 2.5), color=NEW, width=1)
    fs.text((83, a_top - depth - 2.5), "tab 5.8 (0.2 short)", dy=4, size=12, anchor="start", color=NEW)
    fs.text((45, a_top + 24), "Section along the housing", dy=-14, size=14, weight="bold")
    fs.text((45, 0), f"lobes {lobe:.1f} mm past each end: covered by B's shoulders", dy=22, size=12, color=MUTED)
    fs.text((45, 0), "nothing shows on A's top face or its back", dy=40, size=12, color=MUTED)
    c.text(
        580, 30, "Blind housing with invisible reliefs (router; 12 mm sheets, 6 mm cutter, allowance 0.2 mm)", 15, weight="bold"
    )
    c.save("blind-housing.svg")


def captive_nut() -> None:
    c = Canvas(1000, 450)
    k = 9.0
    screw_len, nut_t, nut_w, clear = 16.0, 2.4, 5.5, 3.4
    for i, (t, name) in enumerate([(4.0, "drawn for 4 mm"), (6.0, "re-fitted for 6 mm")]):
        fr = Frame(c, 110 + i * 470, 370, k)
        edge = 24.0  # A's edge; B lies on it, the screw comes down through B into A
        nut_y = edge - (screw_len - t - 2)  # SPEC §4.6: nut centre screw_length − t − 2 from the mouth
        slot = opening(15 - clear / 2, nut_y - 3, 15 + clear / 2, 40, {}, 0, 0)
        cross = opening(15 - nut_w / 2 - 0.1, nut_y - nut_t / 2 - 0.1, 15 + nut_w / 2 + 0.1, nut_y + nut_t / 2 + 0.1, {}, 0, 0)
        part(fr, 0, 0, 30, edge, [slot, cross])
        fr.box(0, edge, 30, edge + t, fill=MATE, stroke=MATE, opacity=0.25, width=1.2)
        fr.box(15 - nut_w / 2, nut_y - nut_t / 2, 15 + nut_w / 2, nut_y + nut_t / 2, fill="#6b7280", stroke=INK, width=1)
        fr.box(15 - 1.5, edge + t - screw_len, 15 + 1.5, edge + t, fill="#d1d5db", stroke=INK, width=1)
        fr.box(15 - 2.8, edge + t, 15 + 2.8, edge + t + 1.8, fill="#d1d5db", stroke=INK, width=1)
        fr.text((32, edge + t / 2), f"B, {fmt(t)} mm", dy=5, size=12, anchor="start", color="#1d4ed8")
        fr.text((32, nut_y), "nut", dy=5, size=12, anchor="start", color=INK)
        fr.text((32, 4), "A", dy=5, size=14, anchor="start", color=MAT_EDGE, weight="bold")
        if i == 1:
            old_y = edge - (screw_len - 4.0 - 2)
            fr.box(
                15 - nut_w / 2 - 0.1,
                old_y - nut_t / 2 - 0.1,
                15 + nut_w / 2 + 0.1,
                old_y + nut_t / 2 + 0.1,
                fill="none",
                stroke=OLD,
                dash="4 3",
                width=1.4,
            )
            fr.line((21, old_y), (21, nut_y), color=NEW, width=1.4, arrow="end")
            fr.text((22, (old_y + nut_y) / 2), "+2", dy=4, size=12, anchor="start", color=NEW)
        fr.text((15, 0), name, dy=28, size=14, weight="bold")
    c.text(500, 30, "Captive nut: the same M3 × 16 screw still reaches the nut (keep: screw_length)", 15, weight="bold")
    c.text(500, 52, "B gets 2 mm thicker, so the nut's cross-cut in A moves 2 mm toward A's edge", 12, color=MUTED)
    c.save("captive-nut.svg")


def fit_kerf() -> None:
    c = Canvas(1000, 370)
    k = 14.0
    fr = Frame(c, 80, 300, k)
    t, cl = 4.0, 0.3  # clearance exaggerated so it shows
    part(fr, 0, 0, 16, 12, [opening(6, 4, 6 + t + cl, 30, {}, 0, 0)])
    fr.box(6 + cl / 2, 4, 6 + cl / 2 + t, 14, fill=MATE, stroke=MATE, opacity=0.3, width=1)
    fr.dim((6, 2.5), (6 + t + cl, 2.5), "w = t + clearance", tdy=20, size=12)
    fr.text((8, 12), "fit: press / snug / slip / loose", dy=-56, size=14, weight="bold")
    fr.text((8, 12), "clearance per process (SPEC §6.5)", dy=-38, size=12, color=MUTED)
    fk = Frame(c, 560, 300, k)
    fk.box(0, 0, 22, 12, fill=MAT, stroke=OLD, dash="5 4", width=1.4)
    fk.box(-0.6, -0.6, 22.6, 12.6, fill="none", stroke=NEW, width=2)
    fk.box(8, 4, 14, 8, fill=VOID, stroke=OLD, dash="5 4", width=1.4)
    fk.box(8.6, 4.6, 13.4, 7.4, fill="none", stroke=NEW, width=2)
    fk.text((11, 12), "kerf: outlines grow, holes shrink by kerf/2", dy=-56, size=14, weight="bold")
    fk.text((11, 12), "laser only, when its software does not compensate", dy=-38, size=12, color=MUTED)
    c.text(500, 30, "Fit and kerf (exaggerated)", 15, weight="bold")
    legend(c, 360, 356, [("drawn", "old"), ("written", "new")])
    c.save("fit-kerf.svg")


def ui_layout() -> None:
    c = Canvas(1100, 560)
    c.rect(10, 10, 1080, 540, "#ffffff", "#9ca3af", 10, 1.4)
    c.rect(10, 10, 1080, 46, "#f3f4f6", "#9ca3af", 10, 1.0)
    c.text(30, 39, "slotfit", 17, "start", INK, "bold")
    c.text(110, 39, "box-3mm.svg ▾    [Open]   [New from template ▾]   [Save project]", 13, "start", MUTED)
    c.text(1070, 39, "[Coupon]   [Export ▾]", 13, "end", NEW)
    # left steps
    c.rect(10, 56, 260, 494, "#fafafa", "#e5e7eb", 0, 1.0)
    steps = [
        ("① File", ["6 parts · mm · Drawing quality normal ▾", "Cleaned: 37 double lines,", "4 gaps ≤ 0.08 mm"]),
        ("② Design thickness", ["3.0 mm (48 features)  ✓", "also 6.0 mm (4)"]),
        ("③ Your sheet", ["Thickness   4.0 mm", "Fit   snug ▾", "Keep   outer size ▾"]),
        ("④ Machine", ["Router ▾   Ø 6 mm", "Corners   auto ▾", "Allowance 0.2 → gap 0.75", "▸ Advanced"]),
    ]
    y = 86
    for title, lines in steps:
        user = title.startswith(("③", "④"))
        c.text(26, y, title, 14, "start", NEW if user else INK, "bold")
        y += 20
        for s in lines:
            c.text(40, y, s, 12, "start", MUTED)
            y += 18
        y += 18
    # viewer
    c.rect(270, 56, 820, 330, "#ffffff", "#e5e7eb", 0, 1.0)
    fr = Frame(c, 330, 330, 3.0)
    holes = [
        opening(10, -2, 20, 6, {"tl": "dogbone", "tr": "dogbone"}, 1.5, 0.2),
        opening(30, -2, 40, 6, {"tl": "dogbone", "tr": "dogbone"}, 1.5, 0.2),
    ]
    part(fr, 0, 0, 60, 50, holes)
    fr.text((30, 50), "P1", dy=-6, size=12, color=MUTED)
    fr.box(10, 0, 40, 6, fill="none", stroke=NEW, width=2.0, dash="")
    fr2 = Frame(c, 560, 330, 3.0)
    holes2 = [
        opening(15, 30, 19, 60, {"bl": "tbone_leave", "br": "tbone_arrive"}, 1.5, 0.2),
        opening(45, 30, 49, 60, {"bl": "tbone_leave", "br": "tbone_arrive"}, 1.5, 0.2),
    ]
    part(fr2, 0, 0, 64, 50, holes2)
    fr2.box(15, 30, 19, 50, fill=MATE, stroke=MATE, opacity=0.3, width=1.5)
    fr2.text((32, 50), "P2", dy=-6, size=12, color=MUTED)
    c.rect(780, 100, 290, 56, "#111827", "none", 6)
    c.text(792, 122, "Slot · 3.02 → 4.10 mm wide · 22 deep", 12, "start", "#ffffff")
    c.text(792, 142, "centre · confidence 0.95 · mate P5.slot.1", 12, "start", "#d1d5db")
    c.text(290, 374, "☐ original   ☑ features   ☑ reliefs   ☑ problems   ☐ dimensions      ✎ tag   ⤢ fit", 12, "start", MUTED)
    # lists
    c.rect(270, 386, 820, 164, "#ffffff", "#e5e7eb", 0, 1.0)
    c.text(290, 412, "Features (48)    Problems (1)    Repairs (41)", 13, "start", INK, "bold")
    rows = [
        "✓ P1.finger_edge.1    3.00 → 4.00 deep    keep outside    0.98",
        "✓ P2.slot.1           3.02 → 4.10 wide    centre          0.95",
        "✓ P3.mortise.2        3.00 → 4.10 wide    1·t from edge   0.90",
        "⚠ P4.slot.3           3.00 → 4.10 wide    web 1.2 mm to edge",
    ]
    for j, s in enumerate(rows):
        c.add(
            f"<text x='290' y='{440 + j * 24}' font-size='12' fill='{BAD if s.startswith('⚠') else INK}' font-family='Menlo, Consolas, monospace' xml:space='preserve'>{s}</text>"
        )
    c.save("ui-layout.svg")


def templates() -> None:
    c = Canvas(1160, 300)
    t, k = 4.0, 2.2
    # finger box: a side panel with finger edges on all four sides (schematic)
    fr = Frame(c, 40, 230, k)
    pts: list[Pt] = []
    L, H, n = 80.0, 50.0, 5
    for j in range(n):  # bottom edge
        x = j * L / n
        pts += [(x, 0 if j % 2 == 0 else t), (x + L / n, 0 if j % 2 == 0 else t)]
    for j in range(3):  # right edge
        y = j * H / 3
        pts += [(L - (0 if j % 2 == 0 else t), y), (L - (0 if j % 2 == 0 else t), y + H / 3)]
    for j in range(n):  # top edge
        x = L - j * L / n
        pts += [(x, H - (0 if j % 2 == 0 else t)), (x - L / n, H - (0 if j % 2 == 0 else t))]
    for j in range(3):  # left edge
        y = H - j * H / 3
        pts += [((0 if j % 2 == 0 else t), y), ((0 if j % 2 == 0 else t), y - H / 3)]
    fr.poly(pts, fill=MAT, stroke=MAT_EDGE, width=1.4)
    fr.text((40, 0), "finger_box", dy=26, size=14, weight="bold")
    fr.text((40, 0), "size, outside/inside, t, finger width, top", dy=44, size=11, color=MUTED)
    # tray with dividers
    fr = Frame(c, 320, 230, k)
    part(fr, 0, 0, 90, 30, [opening(29, 15, 29 + t, 40, {}, 0, 0), opening(59, 15, 59 + t, 40, {}, 0, 0)])
    fr.text((45, 0), "tray", dy=26, size=14, weight="bold")
    fr.text((45, 0), "size, outside/inside, t, rows, columns", dy=44, size=11, color=MUTED)
    fr.text((45, 30), "divider with slots", dy=-8, size=11, color=MUTED)
    # egg crate
    fr = Frame(c, 620, 230, k)
    part(fr, 0, 0, 90, 40, [opening(x, 20, x + t, 60, {}, 0, 0) for x in (16, 43, 70)])
    fr.text((45, 0), "egg_crate", dy=26, size=14, weight="bold")
    fr.text((45, 0), "size, t, cells along L, cells along W", dy=44, size=11, color=MUTED)
    # tab box
    fr = Frame(c, 920, 230, k)
    # a wall: finger edges at both vertical corners, a row of mortises one thickness up for the raised bottom
    wall: list[Pt] = []
    for j in range(5):  # right edge, bottom to top: even segments notched (the wall is the lower rank here)
        x = 90 - t if j % 2 == 0 else 90.0
        wall += [(x, j * 10.0), (x, (j + 1) * 10.0)]
    for j in range(5):  # left edge, top to bottom
        x = t if j % 2 == 0 else 0.0
        wall += [(x, 50 - j * 10.0), (x, 50 - (j + 1) * 10.0)]
    fr.poly(wall, fill=MAT, stroke=MAT_EDGE, width=1.4)
    for x in (18, 52):
        fr.box(x, t, x + 20, 2 * t, fill=VOID, stroke=MAT_EDGE, width=1.4)
    fr.text((45, 2 * t), "mortises for the raised bottom", dy=-8, size=11, color=MUTED)
    fr.text((45, 0), "tab_box", dy=26, size=14, weight="bold")
    fr.text((45, 0), "size, outside/inside, t, tabs, fastening", dy=44, size=11, color=MUTED)
    c.text(580, 30, "Templates: at most six visible fields each; the rest is Advanced", 15, weight="bold")
    c.save("templates.svg")


def straighten() -> None:
    c = Canvas(1100, 400)
    k = 4.6

    def wobble(a: Pt, b: Pt, seed: float, amp: float, n: int = 14) -> list[Pt]:
        """A hand-drawn line from a to b: points wander off it (deterministic, no random module)."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        nx, ny = -dy / length, dx / length
        pts = []
        for i in range(n + 1):
            f = i / n
            off = amp * (math.sin(seed + 7.3 * f) * 0.7 + math.sin(seed * 1.9 + 17.1 * f) * 0.3) * math.sin(math.pi * f) ** 0.5
            pts.append((a[0] + dx * f + nx * off, a[1] + dy * f + ny * off))
        return pts

    # the intended part: a 60 x 40 plate with a slot 4 wide, 18 deep from the top, rotated 12 degrees
    rot = math.radians(12)

    def R(q: Pt) -> Pt:
        return (q[0] * math.cos(rot) - q[1] * math.sin(rot) + 6, q[0] * math.sin(rot) + q[1] * math.cos(rot))

    clean = [(0, 0), (60, 0), (60, 40), (32, 40), (32, 22), (28, 22), (28, 40), (0, 40)]
    left = Frame(c, 60, 320, k)
    # hand-drawn: each edge wobbles, slot walls lean, corners over- and undershoot
    drawn = [(0, 0), (60.6, -0.8), (59.4, 40.7), (32.3, 39.6), (32.9, 22.4), (27.6, 21.7), (28.4, 40.9), (-0.5, 39.2)]
    for i in range(len(drawn)):
        a, b = drawn[i], drawn[(i + 1) % len(drawn)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        over = 1.2 if i % 3 == 0 else -0.8  # overshoot or stop short
        b2 = (b[0] + dx / length * over, b[1] + dy / length * over)
        left.poly(
            [R(q) for q in wobble(a, b2, i * 1.7 + 0.4, 0.9 if length > 10 else 0.35)], closed=False, stroke=INK, width=1.5
        )
    left.text(R((30, 40)), "As drawn (by hand, at an angle)", dy=-34, size=15, weight="bold")
    left.text(R((30, 0)), "wobbly lines, overshoots and gaps, leaning slot walls", dy=36, size=12, color=MUTED)
    c.line((530, 200), (590, 200), INK, 2, arrow="end")
    c.text(560, 186, "hand_drawn", 12, color=NEW)
    right = Frame(c, 620, 320, k)
    right.poly([R(q) for q in clean], fill=MAT, stroke=MAT_EDGE, width=1.6)
    for i in range(len(drawn)):
        a, b = drawn[i], drawn[(i + 1) % len(drawn)]
        right.poly([R(q) for q in wobble(a, b, i * 1.7 + 0.4, 0.9)], closed=False, stroke=OLD, width=1, dash="3 3")
    right.text(R((30, 40)), "After repair", dy=-34, size=15, weight="bold")
    right.text(R((30, 0)), "straight lines, square to the part's own directions,", dy=36, size=12, color=MUTED)
    right.text(R((30, 0)), "corners met, slot walls exactly parallel (original ghosted)", dy=52, size=12, color=MUTED)
    c.text(550, 30, "Drawing quality: a traced or hand-drawn file straightened so it can be re-fitted", 15, weight="bold")
    c.save("straighten.svg")


def step_flatten() -> None:
    c = Canvas(1100, 420)
    # an oblique view of a flat body: 70 x 44 plate, 12 thick, a 30 x 12 pocket 6 deep, a round through hole
    ox, oy, k = 70.0, 300.0, 4.2
    L, W, T = 70.0, 44.0, 12.0

    def P(x: float, y: float, z: float) -> Pt:
        return (ox + (x + 0.55 * y) * k, oy - (0.35 * y + z) * k)

    def face(pts: list[tuple[float, float, float]], fill: str) -> None:
        q = [P(*p) for p in pts]
        c.add(f"<path d='{path_d(q, True)}' fill='{fill}' stroke='{MAT_EDGE}' stroke-width='1.4' stroke-linejoin='round'/>")

    face([(0, 0, 0), (L, 0, 0), (L, 0, T), (0, 0, T)], "#dcc08f")
    face([(L, 0, 0), (L, W, 0), (L, W, T), (L, 0, T)], "#cfb07a")
    face([(0, 0, T), (L, 0, T), (L, W, T), (0, W, T)], MAT)
    px0, px1, py0, py1, d = 12.0, 42.0, 16.0, 28.0, 6.0
    face([(px0, py0, T), (px1, py0, T), (px1, py1, T), (px0, py1, T)], "#c9a46a")
    face([(px0, py1, T - d), (px1, py1, T - d), (px1, py1, T), (px0, py1, T)], "#b8945c")
    face([(px0, py0, T - d), (px0, py1, T - d), (px0, py1, T), (px0, py0, T)], "#b08a52")
    face([(px0, py0, T - d), (px1, py0, T - d), (px1, py1, T - d), (px0, py1, T - d)], "#c09a60")
    hole = [P(56 + 4 * math.cos(a * math.pi / 24), 22 + 4 * math.sin(a * math.pi / 24), T) for a in range(49)]
    c.add(f"<path d='{path_d(hole, True)}' fill='#ffffff' stroke='{MAT_EDGE}' stroke-width='1.4'/>")
    c.text(ox + 55 * k * 0.6, 70, "STEP body (12 mm, flat)", 15, weight="bold")
    c.text(ox + 55 * k * 0.6, 92, "every face is parallel or perpendicular to one direction", 12, color=MUTED)
    c.line((500, 210), (560, 210), INK, 2, arrow="end")
    fr = Frame(c, 600, 320, 4.2)
    fr.box(0, 0, L, W, fill=MAT, stroke="#ff0000", width=1.6)
    fr.box(px0, py0, px1, py1, fill="#00a000", stroke="#00a000", opacity=0.35, width=1.6)
    fr.poly(
        [(56 + 4 * math.cos(a * math.pi / 24), 22 + 4 * math.sin(a * math.pi / 24)) for a in range(49)],
        fill=VOID,
        stroke="#ff0000",
        width=1.6,
    )
    fr.text((27, 22), "POCKET_Z6", dy=4, size=12, color="#006000", weight="bold")
    fr.text((35, W), "Part P1 — thickness 12 mm known", dy=-30, size=15, weight="bold")
    fr.text((35, 0), "outline and hole on OUTLINE / CUT_IN, the pocket with its depth", dy=24, size=12, color=MUTED)
    fr.text((35, 0), "chamfered or curved bodies: listed and skipped", dy=42, size=12, color=MUTED)
    c.text(550, 30, "STEP / IGES: each flat body becomes a part, seen from its machined face", 15, weight="bold")
    c.save("step-flatten.svg")


def main() -> None:
    for draw in (
        pipeline,
        measures,
        thickness_histogram,
        repair,
        width_anchor,
        depth_anchor,
        position_link,
        corner_styles,
        auto_relief,
        blind_housing,
        captive_nut,
        fit_kerf,
        ui_layout,
        templates,
        straighten,
        step_flatten,
    ):
        draw()
    print(f"wrote {len(list(OUT.glob('*.svg')))} drawings to {OUT}")


if __name__ == "__main__":
    main()
