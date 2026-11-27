"""The slotfit page (SPEC §9): a top bar, four numbered steps on the left, the viewer in the centre and the lists below.

The page shows a ``Session`` and forwards edits to it; every valid edit re-runs the pipeline off the event loop (a
worker thread), stale runs are cancelled at their next stage or chunk, and only the newest result is shown.
"""

from __future__ import annotations

import asyncio
import inspect
import io
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nicegui import background_tasks, events, run, ui

from slotfit.files import Files, LocalFiles, SessionFiles
from slotfit.forms.panel import SettingsPanel
from slotfit.forms.storage import SettingsError
from slotfit.gui.session import SAMPLES, Session
from slotfit.gui.viewer import VIEWER_CSS, Viewer
from slotfit.model import Offer
from slotfit.settings import FIT_PRESETS, FeatureOverride, Group, Machine, Project, fmt_g

TEMPLATE_LABELS = {"finger_box": "Finger box", "tray": "Tray", "egg_crate": "Egg-crate", "tab_box": "Tab box"}
FEATURE_COLUMNS: list[dict[str, Any]] = [
    {"name": "id", "label": "Feature", "field": "id", "sortable": True, "align": "left"},
    {"name": "kind", "label": "Kind", "field": "kind", "sortable": True, "align": "left"},
    {"name": "size", "label": "Before → after [mm]", "field": "size", "align": "left"},
    {"name": "position", "label": "Position link", "field": "position", "align": "left"},
    {"name": "status", "label": "Status", "field": "status", "sortable": True, "align": "left"},
    {"name": "mates", "label": "Mates", "field": "mates", "align": "left"},
]
PROBLEM_COLUMNS: list[dict[str, Any]] = [
    {"name": "severity", "label": "Severity", "field": "severity", "sortable": True, "align": "left"},
    {"name": "message", "label": "Problem", "field": "message", "align": "left"},
    {"name": "id", "label": "Where", "field": "id", "align": "left"},
]
REPAIR_COLUMNS: list[dict[str, Any]] = [
    {"name": "kind", "label": "Repair", "field": "kind", "sortable": True, "align": "left"},
    {"name": "count", "label": "Count", "field": "count", "sortable": True, "align": "left"},
    {"name": "distance", "label": "Moved up to [mm]", "field": "distance", "align": "left"},
    {"name": "message", "label": "", "field": "message", "align": "left"},
]
PRIVACY = (
    "Files are processed in memory, deleted when you close this tab (or after an hour), and never logged. Converter "
    "formats (CorelDRAW, EPS, WMF/EMF, DWG) are not available here."
)


@dataclass
class GuiConfig:
    """How a page is served: local (files next to the design) or online (uploads and downloads only)."""

    files: Callable[[], Files] = LocalFiles
    public: bool = False
    debounce: float = 0.3
    max_segments: int = 0
    max_upload: int = 0  # [bytes] 0 = no limit
    open_path: str = ""  # local: a design or project file to open when the page loads
    session_ttl: float = 0.0  # [s] online: the session's files and results are deleted after this (0 = never)
    job_timeout: float = 0.0  # [s] online: a step over this is stopped and reported (0 = no limit)
    max_jobs: int = 0  # pipeline runs at once across all tabs; more wait in a queue (0 = no limit)
    on_session: Callable[[Session], Any] | None = None  # tests and the online server keep a handle
    on_page: Callable[[Page], Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


SESSION_ENDED = "This session has ended — reload to start again"
_queue: dict[int, asyncio.Semaphore] = {}  # max_jobs -> the server's queue (one event loop per server)


def job_queue(max_jobs: int) -> asyncio.Semaphore | None:
    if max_jobs <= 0:
        return None
    if max_jobs not in _queue:
        _queue[max_jobs] = asyncio.Semaphore(max_jobs)
    return _queue[max_jobs]


class Page:
    def __init__(self, config: GuiConfig) -> None:
        self.config = config
        self.session = Session(
            config.files(), public=config.public, max_segments=config.max_segments, job_timeout=config.job_timeout
        )
        if config.on_session is not None:
            config.on_session(self.session)
        self.busy_count = 0
        self.ended = False
        self.shown_source: tuple[str, str, str] = ("", "", "")
        self.timers: dict[str, ui.timer] = {}
        self.feature_panel: SettingsPanel | None = None
        self.build()
        if config.on_page is not None:
            config.on_page(self)
        if config.open_path:
            ui.timer(0.01, lambda: self.open_path(config.open_path), once=True)
        if config.session_ttl > 0:
            ui.timer(config.session_ttl, self.end_session, once=True)
        ui.context.client.on_delete(self.session.clear)  # the tab closed: its files and results go with it

    # ----------------------------------------------------------------------------------------------------------------
    # Layout

    def end_session(self) -> None:
        """After --session-ttl: delete the session's files and results and say so."""
        self.ended = True
        self.session.clear()
        self.header.set_visibility(False)
        self.root.clear()
        with self.root:
            ui.label(SESSION_ENDED).classes("text-xl m-8").mark("ended")

    def build(self) -> None:
        ui.add_css(VIEWER_CSS)
        # a tab whose server restarted: NiceGUI's connection popup says the session ended (nothing was stored)
        ui.add_head_html(
            "<script>window.addEventListener('load', () => { const s = document.querySelector('#popup span');"
            f" if (s) s.textContent = {SESSION_ENDED!r}; }});</script>"
        )
        ui.keyboard(on_key=self.on_key, ignore=["input", "select", "button", "textarea"])
        self._dialogs()
        with ui.header().classes("items-center gap-2 bg-slate-800 py-1") as self.header:
            ui.label("slotfit").classes("text-lg font-bold")
            self.file_label = ui.label("").classes("text-sm text-slate-300 grow").mark("file-name")
            ui.button("Open", icon="folder_open", on_click=self.open_dialog.open).props("flat color=white").mark("open")
            ui.button("New from template", icon="add_box", on_click=self.template_dialog.open).props("flat color=white").mark(
                "new"
            )
            ui.button("Save project", icon="save", on_click=self.save_project).props("flat color=white").mark("save")
            ui.button("Coupon", icon="straighten", on_click=self.coupon_dialog.open).props("flat color=white").mark("coupon")
            ui.button("Export", icon="download", on_click=self.open_export).props("color=orange").mark("export")
        self.root = ui.column().classes("w-full gap-0")
        with self.root, ui.row().classes("w-full no-wrap gap-0").style("height: calc(100vh - 56px)"):
            with ui.column().classes("w-96 shrink-0 h-full overflow-auto p-2 gap-2 bg-slate-50"):
                self.steps_area = ui.column().classes("w-full gap-2")
                self.feature_area = ui.column().classes("w-full")
            with ui.column().classes("grow h-full gap-1 p-1 min-w-0"):
                self.empty_area = ui.column().classes("w-full items-center")
                with ui.element("div").classes("w-full grow relative min-h-0") as self.viewer_box:
                    self.viewer = Viewer(on_hover=lambda _id: None, on_select=self.on_select).classes("w-full h-full")
                    self.viewer.mark("viewer")
                    self.spinner = ui.spinner(size="lg").classes("absolute top-2 right-2")
                    self.spinner.visible = False
                with ui.row().classes("items-center gap-2") as self.busy_row:
                    self.progress_label = ui.label("").classes("text-sm text-slate-600")
                    ui.button("Cancel", on_click=self.cancel_run).props("flat dense").mark("cancel")
                self.busy_row.visible = False
                ui.timer(0.3, self._show_progress)
                self.status = ui.label("").classes("text-sm text-red-700")
                self._toggles()
                self._lists()
        self.refresh(True)

    def _toggles(self) -> None:
        v = self.session.view
        with ui.row().classes("items-center gap-3 text-sm") as self.toggle_row:
            for name, label in (
                ("original", "Original"),
                ("features", "Features"),
                ("reliefs", "Reliefs"),
                ("problems", "Problems"),
                ("dimensions", "Dimensions"),
                ("tag", "✎ Tag mode"),
            ):
                ui.checkbox(label, value=getattr(v, name), on_change=lambda e, n=name: self.set_view(n, e.value)).mark(
                    f"view:{name}"
                )
            ui.button("Fit view", on_click=self.viewer.fit).props("flat dense").mark("view:fit")
            self.tag_bar = ui.row().classes("items-center gap-1")

    def _lists(self) -> None:
        with ui.tabs().classes("w-full") as tabs:
            t_features = ui.tab("Features").mark("tab:features")
            t_problems = ui.tab("Problems").mark("tab:problems")
            t_repairs = ui.tab("Repairs").mark("tab:repairs")
        with ui.tab_panels(tabs, value=t_features).classes("w-full").style("height: 30vh"):
            with ui.tab_panel(t_features).classes("p-0"):
                self.features_table = ui.table(
                    columns=FEATURE_COLUMNS, rows=[], row_key="id", selection="single", on_select=self.on_table_select
                ).classes("w-full")
                self.features_table.props("dense flat virtual-scroll").style("max-height: 28vh")
                self.features_table.mark("features")
                self.features_table.on("rowClick", self.on_row)
            with ui.tab_panel(t_problems).classes("p-0"):
                self.problems_table = ui.table(columns=PROBLEM_COLUMNS, rows=[], row_key="message").classes("w-full")
                self.problems_table.props("dense flat").style("max-height: 28vh").mark("problems")
                self.problems_table.on("rowClick", self.on_problem_row)
            with ui.tab_panel(t_repairs).classes("p-0"):
                self.repairs_table = ui.table(columns=REPAIR_COLUMNS, rows=[], row_key="kind").classes("w-full")
                self.repairs_table.props("dense flat").style("max-height: 28vh").mark("repairs")

    # ----------------------------------------------------------------------------------------------------------------
    # The steps (rebuilt after an analysis; step ④ keeps its form)

    def _steps(self) -> None:
        s = self.session
        self.steps_area.clear()
        with self.steps_area:
            if self.config.public:
                ui.label(PRIVACY).classes("text-xs text-slate-500").mark("privacy")
            if not s.opened:
                ui.label("Open a design, start from a template, or try a sample.").classes("text-sm")
                self._machine_step()
                return
            self._file_step()
            if not s.template:
                self._thickness_step()
            self._sheet_step()
            self._machine_step()

    def _card(self, number: int, title: str, accent: bool = False) -> ui.card:
        card = ui.card().classes("w-full p-2 gap-1" + (" border-l-4 border-orange-500" if accent else ""))
        with card:
            ui.label(f"{'①②③④'[number - 1]} {title}").classes("font-semibold")
        return card

    def _file_step(self) -> None:
        s = self.session
        a = s.analysis
        with self._card(1, "Template" if s.template else "File"):
            if s.offered_project:
                with ui.row().classes("items-center gap-1 bg-amber-100 p-1 rounded w-full"):
                    ui.label(f"A project file {s.stem}.slotfit.yaml is next to this design.").classes("text-sm grow")
                    ui.button("Apply", on_click=self.apply_offered_project).props("dense").mark("offer:project")
            if s.template:
                settings = s.project.template_settings()
                SettingsPanel(settings, self.on_template, debounce=self.config.debounce, name="template")
                return
            if a is None:
                ui.label(s.error or "reading …").classes("text-sm")
                return
            for offer in a.offers:
                self._offer(offer)
            units = a.raw.units if a.raw is not None else "mm"
            ui.label(f"{len(a.drawing.parts)} parts · units {units} · {len(a.repairs)} kinds of repair").classes("text-sm")
            for line in a.summary:
                ui.label(line).classes("text-xs text-slate-600")
            ui.select(
                ["precise", "normal", "rough", "hand_drawn"],
                label="Drawing quality",
                value=s.project.tolerances.quality,
                on_change=lambda e: self.set_quality(e.value),
            ).classes("w-full").mark("quality")
            if a.raw is not None and a.raw.pages > 1:
                ui.number("Page", value=s.project.import_.page, min=1, max=a.raw.pages, step=1, on_change=self.set_page).mark(
                    "page"
                )
            skipped = [b for b in (a.raw.bodies if a.raw is not None else []) if b.skipped]
            for b in skipped:
                ui.label(f"skipped body {b.name}: {b.skipped}").classes("text-xs text-amber-700")

    def _offer(self, offer: Offer) -> None:
        with ui.row().classes("items-center gap-1 bg-amber-100 p-1 rounded w-full"):
            ui.label(offer.message).classes("text-sm grow")
            if offer.choices:
                for choice in offer.choices:
                    ui.button(choice, on_click=lambda _e, o=offer, c=choice: self.accept(o, c)).props("dense").mark(
                        f"offer:{offer.kind}:{choice}"
                    )
            else:
                ui.button("Apply", on_click=lambda _e, o=offer: self.accept(o, "")).props("dense").mark(f"offer:{offer.kind}")

    def _thickness_step(self) -> None:
        s = self.session
        a = s.analysis
        with self._card(2, "Design thickness"):
            if a is None:
                return
            if not a.groups:
                ui.label("No thickness features found: type the design thickness or tag features.").classes("text-sm")
            for g in a.groups:
                gap = f" (slots {fmt_g(round(g.design_gap, 3))})" if abs(g.design_gap - g.design) > 1e-9 else ""
                ui.label(f"{g.name}: {fmt_g(round(g.design, 3))} mm{gap}").classes("text-sm")
            ui.number(
                "Design thickness (0 = detect)",
                value=s.project.detect.design,
                min=0,
                format="%g",
                on_change=lambda e: self.debounced("design", lambda: self.set_design(e.value)),
            ).props('suffix="mm"').classes("w-full").mark("design")

    def _sheet_step(self) -> None:
        s = self.session
        groups = s.analysis.groups if s.analysis is not None else []
        with self._card(3, "Your sheet", accent=True):
            for i, g in enumerate(groups):
                pg = next((x for x in s.project.groups if x.name == g.name), Group(name=g.name))
                ui.label(g.name).classes("text-sm font-medium")
                ui.number(
                    "Target thickness",
                    value=pg.target if pg.target > 0 else g.design,
                    min=0,
                    format="%g",
                    on_change=lambda e, n=g.name: self.debounced(f"target:{n}", lambda: self.set_group(n, target=e.value)),
                ).props('suffix="mm"').classes("w-full").mark(f"group:{i}:target")
                fits = [*FIT_PRESETS["laser"].keys(), "custom"]
                ui.select(
                    fits, label="Fit", value=pg.fit, on_change=lambda e, n=g.name: self.set_group(n, fit=e.value)
                ).classes("w-full").mark(f"group:{i}:fit")
                ui.radio(
                    {"keep_outside": "keep outer size", "keep_inside": "keep inner size"},
                    value=pg.depth_anchor,
                    on_change=lambda e, n=g.name: self.set_group(n, depth_anchor=e.value, anchor_asked=True),
                ).props("inline dense").mark(f"group:{i}:anchor")

    def _machine_step(self) -> None:
        s = self.session
        with self._card(4, "Machine", accent=True):
            router = lambda v: v.get("process") == "router"  # noqa: E731 - §1.3: tool, corners, allowance for routers
            self.machine_panel = SettingsPanel(
                s.project.machine,
                self.on_machine,
                debounce=self.config.debounce,
                name="machine",
                shown_when={
                    "tool_diameter": router,
                    "corners": router,
                    "corner_allowance": router,
                    "kerf": lambda v: v.get("process") == "laser",
                },
            )
            self.gap_label = ui.label(self._gap_text()).classes("text-xs text-slate-600").mark("visible-gap")

    def _gap_text(self) -> str:
        from slotfit.corners import tbone_depth, visible_gap

        m = self.session.project.machine
        if m.process != "router":
            return ""
        r = m.tool_diameter / 2 + m.relief_extra
        gap = max(visible_gap(r, m.allowance()), 0.0)
        return f"visible gap {gap:.2f} mm (dogbone) · T-bone {max(tbone_depth(r, m.allowance()), 0.0):.2f} mm into the end wall"

    def _feature_form(self) -> None:
        s = self.session
        self.feature_area.clear()
        f = s.feature(s.selected)
        if f is None:
            return
        with self.feature_area, ui.card().classes("w-full p-2"):
            ui.label(f"{f.id} · {f.kind.replace('_', ' ')}").classes("font-semibold").mark("feature:title")
            self.feature_panel = SettingsPanel(
                s.feature_override(f.id), self.on_feature, debounce=self.config.debounce, name="feature"
            )
            ui.button("Reset to group", on_click=lambda: self.reset_feature(f.id)).props("flat dense").mark("feature:reset")

    # ----------------------------------------------------------------------------------------------------------------
    # Dialogs

    def _dialogs(self) -> None:
        s = self.session
        with ui.dialog() as self.open_dialog, ui.card().classes("w-[32rem]"):
            ui.label("Open a design").classes("font-semibold")
            upload = ui.upload(on_upload=self.on_upload, auto_upload=True, label="Drop a file or click to choose")
            if self.config.max_upload:
                upload.props(f"max-file-size={self.config.max_upload}")
                upload.on("rejected", lambda: ui.notify("That file is larger than this server accepts.", type="negative"))
            upload.classes("w-full").mark("open:upload")
            if s.files.local:
                with ui.row().classes("w-full items-center"):
                    self.path_input = ui.input("…or a path on this computer").classes("grow").mark("open:path")
                    self.path_input.on("keydown.enter", lambda: self.open_path(self.path_input.value))
                    ui.button("Open", on_click=lambda: self.open_path(self.path_input.value)).mark("open:go")
            with ui.row():
                for key, name in SAMPLES.items():
                    ui.button(f"Sample: {name}", on_click=lambda _e, k=key: self.open_sample(k)).props("flat").mark(
                        f"open:sample:{key}"
                    )
        with ui.dialog() as self.template_dialog, ui.card():
            ui.label("New from template").classes("font-semibold")
            with ui.row():
                for key, label in TEMPLATE_LABELS.items():
                    ui.button(label, on_click=lambda _e, k=key: self.open_template(k)).mark(f"template:{key}")
        with ui.dialog() as self.coupon_dialog, ui.card().classes("w-96"):
            ui.label("Test coupon").classes("font-semibold")
            self.coupon_t = ui.number("Thickness", value=3.0, min=0.5, format="%g").props('suffix="mm"').mark("coupon:t")
            ui.label("Process, tool, corners and material come from step ④.").classes("text-xs text-slate-500")
            ui.button("Write coupon", on_click=self.write_coupon).mark("coupon:write")
        with ui.dialog() as self.export_dialog, ui.card().classes("w-[30rem]"):
            ui.label("Export").classes("font-semibold")
            self.export_format = ui.select(["same", "dxf", "svg"], label="Format", value="same").classes("w-full")
            self.export_layers = ui.select(["default", "cam", "simple"], label="Layers", value="default").classes("w-full")
            self.export_stem = ui.input("File name").classes("w-full").mark("export:stem")
            with ui.row():
                self.inc = {
                    name: ui.checkbox(name, value=True).mark(f"export:{name}")
                    for name in ("design", "report", "compare", "project")
                }
            self.export_problems = ui.column().classes("w-full")
            with ui.row():
                self.export_button = ui.button("Export", on_click=self.do_export).props("color=orange").mark("export:confirm")
                ui.button("Cancel", on_click=self.export_dialog.close).props("flat")

    # ----------------------------------------------------------------------------------------------------------------
    # Showing the session

    def refresh(self, analysed: bool) -> None:
        s = self.session
        self.file_label.text = s.name or (TEMPLATE_LABELS.get(s.template, "") if s.template else "")
        if analysed:
            self._steps()
            self._empty_state()
        if s.result is not None:
            self.viewer.show(s.svg(), s.tooltips(), s.mates(), list(s.tag_edges))
        else:
            self.viewer.show("", {}, {}, [])
        source = (s.name, s.template, s.project.source.sha256)
        if source != self.shown_source and s.result is not None:
            self.shown_source = source
            self.viewer.fit()  # another design: show all of it
        self.features_table.rows = s.feature_rows()
        self.problems_table.rows = s.problem_rows()
        self.repairs_table.rows = s.repair_rows()
        self.features_table.selected = [r for r in self.features_table.rows if r["id"] == s.selected]
        self.features_table.update()
        self.problems_table.update()
        self.repairs_table.update()
        self.status.text = s.error
        if hasattr(self, "gap_label"):
            self.gap_label.text = self._gap_text()
        self._feature_form()
        self._tag_bar()

    def _empty_state(self) -> None:
        s = self.session
        self.empty_area.clear()
        self.viewer_box.set_visibility(s.opened)
        if s.opened:
            return
        with self.empty_area, ui.card().classes("w-[36rem] items-center mt-8 gap-2"):
            ui.label("Drop a design here").classes("text-lg")
            ui.upload(on_upload=self.on_upload, auto_upload=True, label="DXF, SVG, PDF, LightBurn, STEP, …").classes(
                "w-full"
            ).mark("drop")
            with ui.row():
                ui.button("New from template", on_click=self.template_dialog.open).props("flat")
                for key, name in SAMPLES.items():
                    ui.button(f"Sample: {name}", on_click=lambda _e, k=key: self.open_sample(k)).mark(f"sample:{key}")

    def _tag_bar(self) -> None:
        s = self.session
        self.tag_bar.clear()
        if not s.view.tag:
            return
        with self.tag_bar:
            if s.tag_corner:
                ui.label("This corner:").classes("text-xs")
                for mode, label in (("none", "no relief (non-mating)"), ("fillet", "fillet"), ("relief", "force a relief")):
                    ui.button(label, on_click=lambda _e, m=mode: self.mark_corner(m)).props("dense").mark(f"corner:{mode}")
                return
            kinds = s.tag_kinds()
            if not s.tag_edges:
                ui.label("Click two edges of a part, or a corner.").classes("text-xs")
            elif not kinds:
                ui.label(f"{len(s.tag_edges)} edge(s) picked").classes("text-xs")
            for kind in kinds:
                ui.button(f"Tag as {kind}", on_click=lambda _e, k=kind: self.tag(k)).props("dense").mark(f"tag:{kind}")

    def busy(self, on: bool) -> None:
        self.busy_count += 1 if on else -1
        self.spinner.visible = self.busy_count > 0
        self.busy_row.visible = self.busy_count > 0

    def _show_progress(self) -> None:
        if self.busy_count > 0:
            self.progress_label.text = self.session.progress or "working …"

    def cancel_run(self) -> None:
        """Stop the running job (a STEP read or a conversion ends its worker; other stages stop at their next step)."""
        self.session.cancel.set()
        ui.notify("cancelled")

    # ----------------------------------------------------------------------------------------------------------------
    # Running the pipeline

    async def recompute(self, project: Project, analysis: bool | None = None) -> None:
        with self.header:  # notifications and refreshes belong to this page, whoever called
            await self._recompute(project, analysis)

    async def _recompute(self, project: Project, analysis: bool | None) -> None:
        s = self.session
        need = s.needs_analysis(s.project, project) if analysis is None else analysis
        s.project = project
        cancel, generation = s.start()
        self.busy(True)
        queue = job_queue(self.config.max_jobs)
        try:
            if queue is not None and queue.locked():
                ui.notify("The server is busy: your job waits for a free worker.")
            if queue is not None:
                async with queue:
                    if generation == s.generation:
                        await run.io_bound(s.compute, need, project, cancel, generation)
            else:
                await run.io_bound(s.compute, need, project, cancel, generation)
        except (SettingsError, ValueError, OSError, RuntimeError) as exc:
            if generation == s.generation:
                s.error = str(exc)
                ui.notify(str(exc), type="negative", multi_line=True)
        except Exception as exc:  # background errors are shown, never swallowed
            if generation == s.generation:
                s.error = f"{type(exc).__name__}: {exc}"
                ui.notify(s.error, type="negative", multi_line=True)
        finally:
            self.busy(False)
            if generation == s.generation and not self.ended:
                self.refresh(need)

    def debounced(self, key: str, action: Callable[[], Any]) -> None:
        old = self.timers.pop(key, None)
        if old is not None:
            old.cancel()

        def fire() -> None:
            result = action()
            if inspect.isawaitable(result):
                background_tasks.create(result, name=f"slotfit edit {key}")

        if self.config.debounce <= 0:
            fire()
            return
        self.timers[key] = ui.timer(self.config.debounce, fire, once=True)

    # ----------------------------------------------------------------------------------------------------------------
    # Handlers

    async def open_sample(self, key: str) -> None:
        self.open_dialog.close()
        self.session.open_sample(key)
        await self.recompute(self.session.project, True)

    async def open_template(self, key: str) -> None:
        self.template_dialog.close()
        self.session.open_template(key)
        await self.recompute(self.session.project, True)

    async def open_path(self, path: str) -> None:
        files = self.session.files
        if not path or not isinstance(files, LocalFiles):
            return
        try:
            name, data = files.open_path(path)
        except OSError as exc:
            ui.notify(f"{path}: cannot read the file ({exc.strerror})", type="negative")
            return
        self.open_dialog.close()
        if name.endswith(".slotfit.yaml"):
            await self.open_project(name, data)
            return
        self.session.open_bytes(name, data)
        await self.recompute(self.session.project, True)

    async def open_project(self, name: str, data: bytes) -> None:
        """A project file: its design (`source.file`, read from the same folder or the uploads) or its template; with
        neither, it is applied to the open design."""
        from slotfit.settings import load_project

        s = self.session
        try:
            project = load_project(data.decode("utf-8", "replace"), name)
            if project.source.template:
                s.open_template(project.source.template)
                s.project = project
            elif project.source.file:
                design = s.files.read(project.source.file)
                s.open_bytes(project.source.file, design)
                s.offered_project = ""
                s.project = project
            else:
                s.apply_project_text(data.decode("utf-8", "replace"), name)
        except (SettingsError, OSError, KeyError) as exc:
            ui.notify(f"{name}: {exc}", type="negative", multi_line=True)
            return
        await self.recompute(s.project, True)

    async def on_upload(self, e: events.UploadEventArguments) -> None:
        await self.receive_upload(e.file.name, await e.file.read())

    async def receive_upload(self, name: str, data: bytes) -> None:
        """Every upload ends here: the size limit is checked on the server, whatever the browser did."""
        with self.header:  # this page's context, whoever called
            await self._receive(name, data)

    async def _receive(self, name: str, data: bytes) -> None:
        limit = self.config.max_upload
        if limit and len(data) > limit:
            mb = limit / (1024 * 1024)
            self.session.error = f"{name} is larger than the {mb:g} MB this server accepts"
            ui.notify(self.session.error, type="negative")
            self.status.text = self.session.error
            return
        files = self.session.files
        if isinstance(files, SessionFiles):
            files.uploads[name] = data
        self.open_dialog.close()
        if name.endswith(".slotfit.yaml"):
            await self.open_project(name, data)
            return
        self.session.open_bytes(name, data)
        await self.recompute(self.session.project, True)

    async def apply_offered_project(self) -> None:
        s = self.session
        try:
            s.apply_project_text(s.offered_project, f"{s.stem}.slotfit.yaml")
        except SettingsError as exc:
            ui.notify(str(exc), type="negative", multi_line=True)
            return
        await self.recompute(s.project, True)

    async def accept(self, offer: Offer, choice: str) -> None:
        s = self.session
        p = s.project.model_copy(deep=True)
        if offer.kind == "units":
            p.units = choice or "scale"  # type: ignore[assignment]
            if not choice:
                p.scale = offer.value
        elif offer.kind == "gaps":
            p.repair.close_offered_gaps = True
        elif offer.kind == "hand_drawn":
            p.tolerances.quality = "hand_drawn"
        elif offer.kind == "alternative":
            p.groups.append(Group(name=f"{fmt_g(round(offer.value, 3))} mm sheet", design=offer.value, design_gap=offer.value))
        elif offer.kind == "anchor":
            for g in s.analysis.groups if s.analysis is not None else []:
                entry = s.group_entry(p, g.name)
                entry.anchor_asked = True
                if choice in ("keep_outside", "keep_inside"):
                    entry.depth_anchor = choice  # type: ignore[assignment]
        await self.recompute(p)

    async def set_quality(self, value: str) -> None:
        p = self.session.project.model_copy(deep=True)
        p.tolerances.quality = value  # type: ignore[assignment]
        await self.recompute(p)

    async def set_page(self, e: events.ValueChangeEventArguments[Any]) -> None:
        p = self.session.project.model_copy(deep=True)
        p.import_.page = int(e.value or 1)
        await self.recompute(p)

    async def set_design(self, value: Any) -> None:
        p = self.session.project.model_copy(deep=True)
        try:
            p.detect.design = max(float(value or 0), 0.0)
        except (TypeError, ValueError):
            return
        await self.recompute(p)

    async def set_group(self, name: str, **values: Any) -> None:
        if "target" in values:
            try:
                values["target"] = float(values["target"])
            except (TypeError, ValueError):
                return
            if values["target"] <= 0:
                return
        try:
            p = self.session.with_group(name, **values)
        except ValueError as exc:
            ui.notify(str(exc), type="negative")
            return
        await self.recompute(p)

    async def on_machine(self, machine: Machine) -> None:
        p = self.session.project.model_copy(deep=True)
        p.machine = machine
        await self.recompute(p)

    async def on_template(self, settings: Any) -> None:
        p = self.session.project.model_copy(deep=True)
        setattr(p.templates, p.source.template, settings)
        await self.recompute(p, True)

    async def on_feature(self, override: FeatureOverride) -> None:
        await self.recompute(self.session.with_feature_override(override))

    async def reset_feature(self, fid: str) -> None:
        await self.recompute(self.session.without_feature_override(fid))

    async def set_view(self, name: str, value: bool) -> None:
        setattr(self.session.view, name, value)
        if name == "tag" and not value:
            self.session.tag_edges = []
        self.refresh(False)

    async def on_select(self, element_id: str) -> None:
        s = self.session
        s.pick(element_id)
        self.refresh(False)

    async def mark_corner(self, mode: str) -> None:
        s = self.session
        if s.tag_corner:
            await self.recompute(s.with_corner(s.tag_corner, mode))  # type: ignore[arg-type]

    async def tag(self, kind: str) -> None:
        await self.recompute(self.session.with_tag(kind), True)

    async def on_row(self, e: events.GenericEventArguments) -> None:
        row = e.args[1] if isinstance(e.args, list) and len(e.args) > 1 else {}
        fid = row.get("id", "") if isinstance(row, dict) else ""
        self.session.selected = fid
        self.refresh(False)
        self.viewer.focus(self.session.focus_box(fid))  # clicking a row zooms to it

    async def on_table_select(self, e: events.TableSelectionEventArguments) -> None:
        ids = [row.get("id", "") for row in e.selection]
        self.session.selected = ids[0] if ids else ""
        self.refresh(False)

    async def on_problem_row(self, e: events.GenericEventArguments) -> None:
        row = e.args[1] if isinstance(e.args, list) and len(e.args) > 1 else {}
        fid = row.get("id", "") if isinstance(row, dict) else ""
        if self.session.feature(fid) is not None:
            self.session.selected = fid
            self.refresh(False)
        self.viewer.focus(self.session.focus_box(fid))

    def on_key(self, e: events.KeyEventArguments) -> None:
        if not e.action.keydown:
            return
        s = self.session
        key = e.key
        if key.space:
            s.view.original = not s.view.original
        elif key.name in ("f", "F"):
            self.viewer.fit()
            return
        elif key.escape:
            s.selected, s.tag_edges = "", []
            s.view.tag = False
        elif key.name in ("t", "T"):
            s.view.tag = not s.view.tag
        elif key.arrow_down or key.arrow_up:
            ids = [r["id"] for r in s.feature_rows()]
            if ids:
                i = ids.index(s.selected) if s.selected in ids else -1
                s.selected = ids[(i + (1 if key.arrow_down else -1)) % len(ids)]
        else:
            return
        self.refresh(False)

    # ----------------------------------------------------------------------------------------------------------------
    # Writing

    def open_export(self) -> None:
        s = self.session
        if s.result is None:
            ui.notify("Open a design first.")
            return
        self.export_stem.value = s.stem
        self.export_problems.clear()
        errors = [p for p in s.result.problems if p.severity == "error"]
        with self.export_problems:
            for p in errors:
                ui.label(f"error: {p.message}").classes("text-sm text-red-700")
        self.export_button.text = "Export anyway" if errors else "Export"
        self.export_dialog.open()

    async def do_export(self) -> None:
        s = self.session
        if s.result is None:
            return
        stem = (self.export_stem.value or s.stem).strip()
        fmt = "" if self.export_format.value == "same" else str(self.export_format.value)
        layers = "" if self.export_layers.value == "default" else str(self.export_layers.value)
        saved_stem = s.name
        files = s.export_files(
            fmt=fmt,
            layers=layers,
            **{name: bool(box.value) for name, box in self.inc.items()},
        )
        if stem != s.stem:
            files = {name.replace(s.stem, stem, 1): data for name, data in files.items()}
        _ = saved_stem
        self.export_dialog.close()
        self.deliver(files, f"{stem}.zip")

    def deliver(self, files: dict[str, bytes], zip_name: str) -> None:
        """Locally the files are written next to the design; online (or for an upload) they are downloaded."""
        s = self.session
        if s.files.local:
            where = [s.files.write(name, data) for name, data in files.items()]
            ui.notify(f"wrote {len(where)} file(s) to {s.files.folder if isinstance(s.files, LocalFiles) else ''}")
            return
        for name, data in files.items():
            s.files.write(name, data)
        if len(files) == 1:
            ((name, data),) = files.items()
            ui.download.content(data, name)
            return
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in sorted(files.items()):
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                z.writestr(info, data)
        ui.download.content(buf.getvalue(), zip_name)

    def save_project(self) -> None:
        s = self.session
        if not s.opened:
            ui.notify("Open a design first.")
            return
        self.deliver({f"{s.stem}.slotfit.yaml": s.project_text().encode("utf-8")}, f"{s.stem}.zip")

    def write_coupon(self) -> None:
        from slotfit.coupon import coupon
        from slotfit.exporters import resolve_preset, write

        s = self.session
        t = float(self.coupon_t.value or 0)
        if t <= 0:
            ui.notify("Type the sheet thickness.", type="negative")
            return
        m = s.project.machine
        drawing, problems = coupon(t, m)
        data = write(drawing, "svg", resolve_preset(s.project.export, m.process))
        self.coupon_dialog.close()
        for p in problems[:3]:
            ui.notify(p.message, type="warning")
        self.deliver({f"coupon-{fmt_g(t)}mm.svg": data}, "coupon.zip")


def page_root(config: GuiConfig) -> Callable[[], None]:
    """The function NiceGUI calls for every new browser tab: one page, one session."""

    def root() -> None:
        ui.page_title("slotfit")
        Page(config)

    return root
