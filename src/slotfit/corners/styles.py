"""Corner styles (SPEC §7.4): relief geometry with the corner allowance, and the matchers of §4.4.

A concave corner of the material at vertex V joins an arriving wall (direction ``da``) and a leaving wall (``db``).
The opening (the empty wedge the cutter sits in) is spanned by e1 = −da (back along the arriving wall) and e2 = db.
A relief replaces the corner by: the arriving wall up to P1, an arc of the cutter's circle, the leaving wall from P2
on. ``Relief`` gives P1 and P2 as distances from V along e1 and e2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

from slotfit.geom import Arc, Line, Pt, add, angle_of, cross, dot, line_intersection, mul, sub, unit

Cut = Literal["arrive", "leave", ""]

RADIUS_MIN = 0.5  # [mm] existing reliefs are matched with radii in [0.5, 8] mm (SPEC §4.4)
RADIUS_MAX = 8.0
MATCH_TOL = 0.01  # [mm] geometric tolerance of the matchers
EPS = 1e-9  # [mm]


@dataclass(frozen=True)
class Corner:
    v: Pt
    da: Pt  # arriving wall direction (unit)
    db: Pt  # leaving wall direction (unit)

    @property
    def e1(self) -> Pt:
        return (-self.da[0], -self.da[1])

    @property
    def e2(self) -> Pt:
        return self.db

    @property
    def theta(self) -> float:
        """Opening angle between e1 and e2 [rad]."""
        return math.acos(max(-1.0, min(1.0, dot(self.e1, self.e2))))

    @property
    def bisector(self) -> Pt:
        return unit(add(self.e1, self.e2))


@dataclass(frozen=True)
class Relief:
    d1: float  # P1 is d1 from V along e1 (on the arriving wall)
    d2: float  # P2 is d2 from V along e2 (on the leaving wall)
    arc: Arc  # from P1 to P2
    style: str


def _arc_containing(p1: Pt, p2: Pt, centre: Pt, through: Pt) -> Arc:
    """The arc of the circle from p1 to p2 that passes the direction of ``through`` from the centre."""
    ang = angle_of(sub(through, centre))
    for ccw in (True, False):
        a = Arc(p1, p2, centre, ccw)
        if a.contains_angle(ang):
            return a
    return Arc(p1, p2, centre, True)


def dogbone(c: Corner, r: float, u: float) -> Relief | None:
    """Circle centred on the bisector at s = r + u from the vertex; None when g ≤ 0 (the cutter's own round corner
    is within the allowance)."""
    s = r + u
    half = c.theta / 2
    h = s * math.sin(half)  # distance from the centre to each wall
    if h >= r:
        return None
    reach = s * math.cos(half) + math.sqrt(r * r - h * h)  # the far crossing of each wall, from V
    centre = add(c.v, mul(c.bisector, s))
    p1 = add(c.v, mul(c.e1, reach))
    p2 = add(c.v, mul(c.e2, reach))
    return Relief(reach, reach, _arc_containing(p1, p2, centre, add(centre, mul(c.bisector, -r))), "dogbone")


def _towards(d: Pt, side: Pt) -> Pt:
    """The unit normal of direction d on the side of ``side``."""
    n = (-d[1], d[0])
    return n if dot(n, side) > 0 else (d[1], -d[0])


def tbone(c: Corner, r: float, u: float, cut: Cut) -> Relief | None:
    """Circle tangent to the kept wall K (centre r from K) and e = √(2ru + u²) back from the cut wall W; None when
    e ≥ r or the corner is too open for a tangent circle."""
    e = math.sqrt(2 * r * u + u * u)
    if e >= r:
        return None
    k_dir, w_dir = (c.e1, c.e2) if cut == "leave" else (c.e2, c.e1)
    nk = _towards(k_dir, w_dir)  # into the opening, from K
    nw = _towards(w_dir, k_dir)  # into the opening, from W
    centre = line_intersection(add(c.v, mul(nk, r)), k_dir, add(c.v, mul(nw, e)), w_dir)
    if centre is None:
        return None
    tangent = add(centre, mul(nk, -r))
    d_k = dot(sub(tangent, c.v), k_dir)
    if d_k < -EPS:  # u = 0 puts the tangent point on the vertex itself
        return None
    d_k = max(d_k, 0.0)
    d_w = dot(sub(centre, c.v), w_dir) + math.sqrt(r * r - e * e)
    p_w = add(c.v, mul(w_dir, d_w))
    deepest = add(centre, mul(nw, -r))
    if cut == "leave":
        return Relief(d_k, d_w, _arc_containing(tangent, p_w, centre, deepest), "tbone")
    return Relief(d_w, d_k, _arc_containing(p_w, tangent, centre, deepest), "tbone")


def fillet(c: Corner, r: float) -> Relief | None:
    """The corner rounded with radius r (not a relief: the mating corner will not seat)."""
    half = c.theta / 2
    if half <= 1e-9 or half >= math.pi / 2 - 1e-9:
        return None
    t = r / math.tan(half)
    centre = add(c.v, mul(c.bisector, r / math.sin(half)))
    p1 = add(c.v, mul(c.e1, t))
    p2 = add(c.v, mul(c.e2, t))
    return Relief(t, t, _arc_containing(p1, p2, centre, c.v), "fillet")


def visible_gap(r: float, u: float, theta: float = math.pi / 2) -> float:
    """The dogbone's gap beside the mating part: g = r − s·sin(θ/2), s = r + u (≤ 0: no relief is cut)."""
    return r - (r + u) * math.sin(theta / 2)


def tbone_depth(r: float, u: float) -> float:
    """How far a T-bone reaches into the cut wall: r − e, e = √(2ru + u²) (≤ 0: no relief is cut)."""
    return r - math.sqrt(2 * r * u + u * u)


# --------------------------------------------------------------------------------------------------------------------
# Matchers (§4.4): an arc between two lines that relieves or rounds the corner where the lines meet


@dataclass(frozen=True)
class Match:
    style: str
    radius: float
    allowance: float  # u (negative when the circle bites past the vertex)
    cut: Cut


def _line_distance(p: Pt, v: Pt, d: Pt) -> float:
    return abs(cross(sub(p, v), d))


def match_dogbone(c: Corner, arc: Arc, tol: float) -> Match | None:
    r = arc.radius
    ha = _line_distance(arc.c, c.v, c.da)
    hb = _line_distance(arc.c, c.v, c.db)
    if abs(ha - hb) > tol or ha >= r - tol or dot(sub(arc.c, c.v), c.bisector) <= 0:
        return None
    s = math.hypot(arc.c[0] - c.v[0], arc.c[1] - c.v[1])
    rel = dogbone(c, r, s - r)
    if rel is None or not _same_ends(c, rel, arc, tol):
        return None
    return Match("dogbone", r, s - r, "")


def match_tbone(c: Corner, arc: Arc, tol: float) -> Match | None:
    r = arc.radius
    ha = _line_distance(arc.c, c.v, c.da)
    hb = _line_distance(arc.c, c.v, c.db)
    for cut, h_k, h_w in (("leave", ha, hb), ("arrive", hb, ha)):
        if abs(h_k - r) > tol or h_w >= r - tol:
            continue
        e = h_w
        u = math.sqrt(r * r + e * e) - r  # e² = 2ru + u²
        rel = tbone(c, r, u, cut)  # type: ignore[arg-type]
        if rel is not None and _same_ends(c, rel, arc, tol):
            return Match("tbone", r, u, cut)  # type: ignore[arg-type]
    return None


def match_fillet(c: Corner, arc: Arc, tol: float) -> Match | None:
    r = arc.radius
    rel = fillet(c, r)
    if rel is None or not _same_ends(c, rel, arc, tol) or abs(dist2(rel.arc.c, arc.c)) > tol:
        return None
    return Match("fillet", r, 0.0, "")


def dist2(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _same_ends(c: Corner, rel: Relief, arc: Arc, tol: float) -> bool:
    return dist2(rel.arc.a, arc.a) <= tol and dist2(rel.arc.b, arc.b) <= tol and rel.arc.ccw == arc.ccw


def corner_of(a: Line, b: Line) -> Corner | None:
    """The corner where the lines of a and b meet, or None when they are parallel."""
    da, db = a.direction, b.direction
    v = line_intersection(a.a, da, b.a, db)
    if v is None or abs(cross(da, db)) < 1e-9:
        return None
    return Corner(v, da, db)


# --------------------------------------------------------------------------------------------------------------------
# The registry's plugin shape (SPEC §12.3): a key, a label, a Settings model and one method each


class StyleSettings(BaseModel):
    """Built-in styles take their settings from `machine` (tool, corner allowance)."""


class CornerStyle(Protocol):
    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...
    @property
    def Settings(self) -> type[BaseModel]: ...

    def relief(self, c: Corner, r: float, u: float, cut: Cut) -> Relief | None: ...

    def match(self, c: Corner, arc: Arc, tol: float) -> Match | None: ...


class Dogbone:
    key = "dogbone"
    label = "Dogbone"
    Settings = StyleSettings

    def relief(self, c: Corner, r: float, u: float, cut: Cut) -> Relief | None:
        return dogbone(c, r, u)

    def match(self, c: Corner, arc: Arc, tol: float) -> Match | None:
        return match_dogbone(c, arc, tol)


class Tbone:
    key = "tbone"
    label = "T-bone"
    Settings = StyleSettings

    def relief(self, c: Corner, r: float, u: float, cut: Cut) -> Relief | None:
        return tbone(c, r, u, cut or "leave")

    def match(self, c: Corner, arc: Arc, tol: float) -> Match | None:
        return match_tbone(c, arc, tol)


class Fillet:
    key = "fillet"
    label = "Fillet"
    Settings = StyleSettings

    def relief(self, c: Corner, r: float, u: float, cut: Cut) -> Relief | None:
        return fillet(c, r)

    def match(self, c: Corner, arc: Arc, tol: float) -> Match | None:
        return match_fillet(c, arc, tol)


class NoRelief:
    key = "none"
    label = "None (sharp in the file)"
    Settings = StyleSettings

    def relief(self, c: Corner, r: float, u: float, cut: Cut) -> Relief | None:
        return None

    def match(self, c: Corner, arc: Arc, tol: float) -> Match | None:
        return None
