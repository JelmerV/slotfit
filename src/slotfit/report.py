"""report.md (SPEC §8.2): input, units, repairs, groups, settings, every feature before/after, legend, problems."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from slotfit.exporters import collect_layers, legend
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, RepairRecord
from slotfit.settings import CustomLayers, fmt_g

if TYPE_CHECKING:
    from slotfit.adjust import After
    from slotfit.pipeline import Analysis, Result


def _mm(v: float) -> str:
    return f"{v:.2f}"


def analysis_report(a: Analysis) -> str:
    """The report of ``slotfit inspect``: what was read, repaired and detected."""
    lines = [f"# slotfit inspect — {a.name}", ""]
    lines += _input_section(a)
    lines += _groups_section(a)
    lines += ["## Features", ""]
    if a.features:
        lines += [
            "| feature | kind | group | measured | confidence | enabled | position link |",
            "|---|---|---|---|---|---|---|",
        ]
        for f in a.features:
            link = f"{f.position.reference} {fmt_g(f.position.k)}·t ({'on' if f.position.on else 'off'})" if f.position else ""
            lines.append(
                f"| {f.id} | {f.kind} | {f.group} | {_mm(f.measured.value)} | {f.confidence:.2f} "
                f"| {'yes' if f.enabled else 'no'} | {link} |"
            )
    else:
        lines.append("No thickness features were found: type the design thickness (`--design`) or tag features in the GUI.")
    lines.append("")
    lines += _problems_section(a.problems, a.warnings)
    return "\n".join(lines) + "\n"


def _input_section(a: Analysis, repairs: Sequence[RepairRecord] | None = None) -> list[str]:
    out = ["## Input", ""]
    raw = a.raw
    if a.template:
        out.append(f"- template: `{a.template}`")
    else:
        out.append(f"- file: `{a.name}`" + (f" ({raw.format})" if raw else ""))
        if raw is not None:
            unit = raw.units if raw.units != "explicit" else "explicit units"
            out.append(f"- read in: {unit}" + (" (the file declares no unit)" if raw.unitless else ""))
            if raw.pages > 1:
                out.append(f"- pages: {raw.pages}")
            for b in raw.bodies:
                out.append(
                    f"- body `{b.name}`: "
                    + (f"skipped — {b.skipped}" if b.skipped else f"{fmt_g(round(b.thickness, 3))} mm thick")
                )
            for what, n in sorted(raw.counts.items()):
                out.append(f"- {n} {what}")
    counts = Counter(c.kind for p in a.drawing.parts for c in p.contours[1:])
    out.append(
        f"- {len(a.drawing.parts)} parts, {counts.get('through', 0)} holes, "
        f"{counts.get('pocket', 0) + counts.get('pocket_back', 0)} pockets, {len(a.drawing.loose)} loose chains"
    )
    out.append("")
    records = list(a.repairs if repairs is None else repairs)
    if records:
        out += ["## Repairs", ""] + [f"- {r.message}" for r in records] + [""]
    if a.offers:
        out += ["## Offers", ""] + [f"- {o.message}" for o in a.offers] + [""]
    return out


def _groups_section(a: Analysis) -> list[str]:
    out = ["## Thickness groups", ""]
    if not a.groups:
        out.append("No design thickness was detected.")
    for g in a.groups:
        gap = f", slots {_mm(g.design_gap)} mm" if abs(g.design_gap - g.design) > 1e-9 else ""
        out.append(f"- **{g.name}**: design {_mm(g.design)} mm{gap}")
    out += [f"- {s}" for s in a.summary]
    out.append("")
    return out


def _problems_section(problems: Sequence[object], warnings: list[str]) -> list[str]:
    out = ["## Problems", ""]
    rows = [p for p in problems if hasattr(p, "severity")]
    if not rows and not warnings:
        out.append("None.")
    for p in rows:
        sev = getattr(p, "severity", "warning").upper()
        out.append(f"- **{sev}** {getattr(p, 'message', '')}")
    for w in warnings:
        out.append(f"- **WARNING** {w}")
    out.append("")
    return out


def result_report(r: Result, names: CustomLayers) -> str:
    """The report written next to a fitted design (SPEC §8.2)."""
    a = r.analysis
    p = r.project
    lines = [f"# slotfit — {a.name}", ""]
    if r.errors:
        lines += ["**This result has errors (see Problems); it was written anyway.**", ""]
    lines += _input_section(a, r.repairs)
    lines += ["## Thickness groups and settings", ""]
    for g in r.groups:
        target = g.target_or_design()
        clearance = g.clearance_for(p.machine.process)
        lines.append(
            f"- **{g.name}**: design {_mm(g.design)} mm → target {_mm(target)} mm; fit {g.fit} ({clearance:+.2f} mm); "
            f"{g.depth_anchor.replace('_', ' ')}; width anchor {g.width_anchor}"
        )
    m = p.machine
    lines.append(
        f"- process: {m.process}"
        + (
            f", tool {fmt_g(m.tool_diameter)} mm, corners {m.corners_style()}, allowance {fmt_g(m.allowance())} mm"
            if m.process == "router"
            else ""
        )
    )
    if m.process == "laser" and m.kerf > 0:
        lines.append(f"- kerf compensation: {fmt_g(m.kerf)} mm")
    lines.append("")
    lines += ["## Features", "", "| feature | kind | before | after | | position | status |", "|---|---|---|---|---|---|---|"]
    for f in r.features:
        after = cast("After | None", r.after.get(f.id))
        what = "wide" if f.kind in WIDTH_KINDS or f.kind == "hole" else ("deep" if f.kind in DEPTH_KINDS else "")
        link = f"{f.position.reference} {fmt_g(f.position.k)}·t" if f.position and f.position.on else ""
        status = after.status if after else ""
        value = _mm(after.value) if after else ""
        lines.append(f"| {f.id} | {f.kind} | {_mm(f.measured.value)} | {value} | {what} | {link} | {status} |")
    lines.append("")
    if r.reliefs:
        styles = Counter(ap.style for _, ap in r.reliefs)
        what = ", ".join(f"{n} {style}{'s' if n != 1 else ''}" for style, n in sorted(styles.items()))
        lines += ["## Corners", "", f"- reliefs: {what} (radius {_mm(m.tool_diameter / 2 + m.relief_extra)} mm)", ""]
    skipped = [f.id for f in r.features if getattr(r.after.get(f.id), "status", "") in ("skipped", "rolled back")]
    if skipped:
        lines += ["## Skipped features", ""] + [f"- {fid}" for fid in skipped] + [""]
    if r.notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in r.notes] + [""]
    lines += ["## Layers and colours", "", "| colour | layer | meaning |", "|---|---|---|"]
    for colour, layer, meaning in legend(collect_layers(r.drawing, names)):
        lines.append(f"| `{colour}` | {layer} | {meaning} |")
    lines.append("")
    lines += _problems_section(list(r.problems), a.warnings)
    return "\n".join(lines) + "\n"
