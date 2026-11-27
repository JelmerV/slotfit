"""The segment graph: a node index with a grid hash, chains, and faces (closed contours) of the planar graph."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from slotfit.geom import Arc, Line, Pt, Segment, angle_of, cross, sub

NODE_TOLERANCE = 1e-6  # [mm] end points closer than this are the same node


class NodeIndex:
    """Points merged within a tolerance, found through a grid hash (no pairwise search)."""

    def __init__(self, tol: float = NODE_TOLERANCE) -> None:
        self.tol = tol
        self.cell = max(tol * 4.0, 1e-9)
        self.points: list[Pt] = []
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.exact: dict[Pt, int] = {}

    def _key(self, p: Pt) -> tuple[int, int]:
        return (math.floor(p[0] / self.cell), math.floor(p[1] / self.cell))

    def find(self, p: Pt) -> int:
        hit = self.exact.get(p)
        if hit is not None:
            return hit
        kx, ky = self._key(p)
        best = -1
        best_d = self.tol
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for i in self.grid.get((kx + dx, ky + dy), ()):
                    q = self.points[i]
                    d = max(abs(q[0] - p[0]), abs(q[1] - p[1]))
                    if d <= best_d:
                        best, best_d = i, d
        return best

    def add(self, p: Pt) -> int:
        i = self.find(p)
        if i >= 0:
            self.exact.setdefault(p, i)
            return i
        self.points.append(p)
        self.grid[self._key(p)].append(len(self.points) - 1)
        self.exact[p] = len(self.points) - 1
        return len(self.points) - 1


class PointGrid:
    """A grid hash of points for radius queries."""

    def __init__(self, cell: float) -> None:
        self.cell = max(cell, 1e-9)
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)
        self.points: list[Pt] = []

    def add(self, p: Pt) -> int:
        self.points.append(p)
        self.grid[(math.floor(p[0] / self.cell), math.floor(p[1] / self.cell))].append(len(self.points) - 1)
        return len(self.points) - 1

    def near(self, p: Pt, radius: float) -> list[int]:
        r = math.ceil(radius / self.cell)
        kx, ky = math.floor(p[0] / self.cell), math.floor(p[1] / self.cell)
        out = []
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                for i in self.grid.get((kx + dx, ky + dy), ()):
                    q = self.points[i]
                    if math.hypot(q[0] - p[0], q[1] - p[1]) <= radius:
                        out.append(i)
        return out


class BoxGrid:
    """A grid hash of bounding boxes (spatial index for segments)."""

    def __init__(self, cell: float) -> None:
        self.cell = max(cell, 1e-6)
        self.grid: dict[tuple[int, int], list[int]] = defaultdict(list)

    def add(self, i: int, box: tuple[float, float, float, float]) -> None:
        for key in self._keys(box):
            self.grid[key].append(i)

    def _keys(self, box: tuple[float, float, float, float]) -> list[tuple[int, int]]:
        x0, y0, x1, y1 = box
        kx0, ky0 = math.floor(x0 / self.cell), math.floor(y0 / self.cell)
        kx1, ky1 = math.floor(x1 / self.cell), math.floor(y1 / self.cell)
        if (kx1 - kx0 + 1) * (ky1 - ky0 + 1) > 4096:  # very long segments: coarse fallback keys along the box edges
            keys = {(kx, ky0) for kx in range(kx0, kx1 + 1)} | {(kx, ky1) for kx in range(kx0, kx1 + 1)}
            keys |= {(kx0, ky) for ky in range(ky0, ky1 + 1)} | {(kx1, ky) for ky in range(ky0, ky1 + 1)}
            return sorted(keys)
        return [(kx, ky) for kx in range(kx0, kx1 + 1) for ky in range(ky0, ky1 + 1)]

    def query(self, box: tuple[float, float, float, float]) -> set[int]:
        out: set[int] = set()
        for key in self._keys(box):
            out.update(self.grid.get(key, ()))
        return out


@dataclass
class Graph:
    segs: list[Segment]
    ends: list[tuple[int, int]]  # node ids of each segment's start and end
    nodes: NodeIndex
    incident: dict[int, list[int]]  # node -> half-edges leaving it (2i: forward, 2i + 1: backward)

    def degree(self, node: int) -> int:
        return len(self.incident.get(node, ()))


def build_graph(segs: list[Segment], tol: float = NODE_TOLERANCE) -> Graph:
    nodes = NodeIndex(tol)
    ends: list[tuple[int, int]] = []
    incident: dict[int, list[int]] = defaultdict(list)
    for i, s in enumerate(segs):
        a = nodes.add(s.a)
        b = nodes.add(s.b)
        ends.append((a, b))
        incident[a].append(2 * i)
        incident[b].append(2 * i + 1)
    return Graph(segs, ends, nodes, incident)


def half_segment(g: Graph, h: int) -> Segment:
    s = g.segs[h // 2]
    return s if h % 2 == 0 else s.reversed()


def half_from(g: Graph, h: int) -> int:
    a, b = g.ends[h // 2]
    return a if h % 2 == 0 else b


def half_to(g: Graph, h: int) -> int:
    a, b = g.ends[h // 2]
    return b if h % 2 == 0 else a


def _leave_key(s: Segment) -> tuple[float, float]:
    """Sort key of a half-edge leaving its start node: the tangent angle, then the curvature (left turns first)."""
    t = s.start_tangent()
    curvature = 0.0
    if isinstance(s, Arc):
        r = s.radius
        curvature = (1.0 / r if s.ccw else -1.0 / r) if r > 0 else 0.0
    return (angle_of(t), curvature)


def faces(g: Graph, active: set[int]) -> list[list[int]]:
    """Face cycles of the planar graph formed by the active segments; each a list of half-edges, face on the left."""
    order: dict[int, list[int]] = {}
    for node, hs in g.incident.items():
        live = [h for h in hs if h // 2 in active]
        if live:
            order[node] = sorted(live, key=lambda h: _leave_key(half_segment(g, h)))
    position: dict[int, int] = {}
    for hs in order.values():
        for k, h in enumerate(hs):
            position[h] = k
    seen: set[int] = set()
    cycles: list[list[int]] = []
    for i in sorted(active):
        for start in (2 * i, 2 * i + 1):
            if start in seen:
                continue
            cycle = []
            h = start
            guard = 0
            while h not in seen:
                seen.add(h)
                cycle.append(h)
                v = half_to(g, h)
                twin = h ^ 1
                around = order[v]
                k = position[twin]
                h = around[(k - 1) % len(around)]  # next clockwise from the twin: keeps the face on the left
                guard += 1
                if guard > 4 * len(g.segs) + 8:
                    break
            if h == start:
                cycles.append(cycle)
    return cycles


def cycle_area(g: Graph, cycle: list[int]) -> float:
    total = 0.0
    for h in cycle:
        s = half_segment(g, h)
        total += cross(s.a, s.b) / 2.0
        if isinstance(s, Arc):
            sw = s.sweep
            r = s.radius
            total += r * r * (sw - math.sin(sw)) / 2.0
    return total


def prune_dangling(g: Graph, active: set[int]) -> set[int]:
    """Remove segments that end at a node of degree 1 (repeatedly); returns the removed ones."""
    degree: dict[int, int] = defaultdict(int)
    for i in active:
        a, b = g.ends[i]
        degree[a] += 1
        degree[b] += 1
    removed: set[int] = set()
    stack = [n for n, d in degree.items() if d == 1]
    node_segs: dict[int, list[int]] = defaultdict(list)
    for i in active:
        a, b = g.ends[i]
        node_segs[a].append(i)
        node_segs[b].append(i)
    while stack:
        n = stack.pop()
        if degree[n] != 1:
            continue
        for i in node_segs[n]:
            if i in active and i not in removed:
                removed.add(i)
                a, b = g.ends[i]
                for m in (a, b):
                    degree[m] -= 1
                    if degree[m] == 1:
                        stack.append(m)
                break
    active -= removed
    return removed


def open_chains(g: Graph, segs: set[int]) -> list[list[Segment]]:
    """Group segments into chains through nodes where exactly two of them meet."""
    node_segs: dict[int, list[int]] = defaultdict(list)
    for i in segs:
        a, b = g.ends[i]
        node_segs[a].append(i)
        if b != a:
            node_segs[b].append(i)
    used: set[int] = set()
    chains: list[list[Segment]] = []

    def walk(start_node: int, first: int) -> list[Segment]:
        chain: list[Segment] = []
        node, i = start_node, first
        while True:
            used.add(i)
            a, b = g.ends[i]
            s = g.segs[i] if a == node else g.segs[i].reversed()
            chain.append(s)
            node = b if a == node else a
            nxt = [j for j in node_segs[node] if j not in used]
            if len(node_segs[node]) != 2 or not nxt:
                return chain
            i = nxt[0]

    for i in sorted(segs):
        if i in used:
            continue
        a, b = g.ends[i]
        # start from an end of the chain this segment is in
        node = a
        cur = i
        visited = {i}
        while len(node_segs[node]) == 2:
            other = next(j for j in node_segs[node] if j != cur)
            if other in visited:
                break
            visited.add(other)
            oa, ob = g.ends[other]
            node = ob if oa == node else oa
            cur = other
        chains.append(walk(node, cur))
    _ = Line
    _ = sub
    return chains
