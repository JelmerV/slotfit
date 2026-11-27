"""The viewer element: the server-rendered SVG with pan/zoom, hover and click (SPEC §9.3)."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from nicegui import background_tasks, ui

VIEWER_CSS = """
.slotfit-viewer svg .feature:hover, .slotfit-viewer svg .feature.mate { stroke-width: 1.4; }
.slotfit-viewer svg .feature.mate { stroke-opacity: 0.8; }
.slotfit-viewer svg .edge { cursor: pointer; }
.slotfit-viewer svg .edge:hover { stroke-opacity: 0.45; }
.slotfit-viewer svg .edge.picked { stroke-opacity: 0.9; stroke: #f59e0b; }
.slotfit-viewer svg .corner { cursor: pointer; }
.slotfit-viewer svg .corner:hover { fill: #b91c1c; }
.slotfit-viewer svg .feature { cursor: pointer; }
"""


class Viewer(ui.element, component="viewer.js"):
    def __init__(self, on_hover: Callable[[str], Any] | None = None, on_select: Callable[[str], Any] | None = None) -> None:
        super().__init__()
        self._props["svg"] = ""
        self._props["tooltips"] = {}
        self._props["mates"] = {}
        self._props["picked"] = []
        self._props["fit_token"] = 0
        self._props["focus"] = []
        self.hovered = ""
        self._on_select = on_select
        self._on_hover = on_hover
        self.on("hover", self._hover)
        self.on("select", self._select)

    def _arg(self, e: Any) -> str:
        args = e.args
        if isinstance(args, list):
            args = args[0] if args else ""
        return str(args or "")

    def _call(self, handler: Callable[[str], Any] | None, value: str) -> None:
        if handler is None:
            return
        result = handler(value)
        if inspect.isawaitable(result):
            background_tasks.create(result, name="viewer event")

    def _hover(self, e: Any) -> None:
        self.hovered = self._arg(e)
        self._call(self._on_hover, self.hovered)

    def _select(self, e: Any) -> None:
        self._call(self._on_select, self._arg(e))

    def show(self, svg: str, tooltips: dict[str, str], mates: dict[str, list[str]], picked: list[str]) -> None:
        """Replace the drawing; the browser keeps its pan and zoom."""
        self._props["svg"] = svg
        self._props["tooltips"] = tooltips
        self._props["mates"] = mates
        self._props["picked"] = picked
        self.update()

    def focus(self, box: tuple[float, float, float, float] | None) -> None:
        """Zoom to a box (x, y, w, h in the SVG's coordinates)."""
        if box is None:
            return
        token = (self._props["focus"][4] + 1) if self._props["focus"] else 1
        self._props["focus"] = [*box, token]
        self.update()

    def fit(self) -> None:
        self._props["fit_token"] = int(self._props["fit_token"]) + 1
        self.update()
