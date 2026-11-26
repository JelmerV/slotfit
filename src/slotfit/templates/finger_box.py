"""``finger_box``: a closed or open box with finger joints (SPEC §4.6)."""

from __future__ import annotations

from slotfit.settings import FingerBoxSettings, fmt_g
from slotfit.templates.box import box_panels, outside_size, trace_box_panel
from slotfit.templates.build import TemplateResult, TPart, assemble, label_strokes

ORDER = ("front", "back", "left", "right", "bottom", "top")


class FingerBox:
    key = "finger_box"
    label = "Finger box"
    Settings = FingerBoxSettings

    def generate(self, s: FingerBoxSettings) -> TemplateResult:
        t = s.thickness
        closed = s.top == "closed"
        inside = s.sizes == "inside"
        length, width, height = outside_size(s.size.length, s.size.width, s.size.height, t, inside, closed, t)
        panels, features = box_panels(length, width, height, t, inside, s.finger_width, s.finger_count, closed, True, t)
        parts: list[TPart] = []
        for name in ORDER:
            if name not in panels:
                continue
            panel = panels[name]
            outer = trace_box_panel(panel, t)
            engrave = label_strokes(name, (panel.width / 2, panel.height / 2)) if s.labels else []
            parts.append(TPart(name=name, outer=outer, engrave=engrave))
        return assemble(parts, features, s.part_spacing, t, f"{fmt_g(t)} mm sheet")
