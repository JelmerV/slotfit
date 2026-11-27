"""A browser tab's state and actions (SPEC §9). No NiceGUI here: the page (``gui.page``) only shows it and forwards
clicks, so everything the page does can be tested without a browser."""

from __future__ import annotations

import contextvars
import hashlib
import threading
from dataclasses import dataclass, field
from importlib import resources
from typing import Literal

from slotfit.cache import SessionCache
from slotfit.files import Files
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, Feature
from slotfit.pipeline import Analysis, Result, analyse, analyse_template, apply, export, result_project, stage_keys
from slotfit.render import RenderOptions, render
from slotfit.settings import (
    CornerOverride,
    FeatureOverride,
    Group,
    ManualFeature,
    Project,
    dump_project,
    fmt_g,
    load_project,
)
from slotfit.workers import CANCEL, JOB_TIMEOUT, PROGRESS, Cancelled, JobTimeout, begin_run

SAMPLES = {"box": "box-3mm.svg", "egg_crate": "egg-crate-3mm.dxf"}
KIND_LABELS = {
    "slot": "Slot",
    "mortise": "Mortise",
    "housing": "Housing",
    "finger_edge": "Finger edge",
    "tab": "Tab",
    "notch": "Notch",
    "captive_nut": "Captive nut",
    "hole": "Screw hole",
}
CornerMode = Literal["relief", "none", "fillet"]


@dataclass
class View:
    """The viewer's toggles (SPEC §9.2)."""

    original: bool = False
    features: bool = True
    reliefs: bool = True
    problems: bool = True
    dimensions: bool = True
    tag: bool = False


@dataclass
class Session:
    files: Files
    public: bool = False
    max_segments: int = 0  # online: designs over this are refused (0 = no limit)
    job_timeout: float = 0.0  # online: a step over this is stopped and reported [s] (0 = no limit)
    cache: SessionCache = field(default_factory=SessionCache)
    project: Project = field(default_factory=Project)
    name: str = ""
    data: bytes = b""
    analysis: Analysis | None = None
    result: Result | None = None
    selected: str = ""
    view: View = field(default_factory=View)
    tag_edges: list[str] = field(default_factory=list)
    tag_corner: str = ""  # a corner clicked in tag mode, waiting for its mode
    progress: str = ""
    error: str = ""
    offered_project: str = ""  # a <stem>.slotfit.yaml found next to the design (text), offered for applying
    cancel: threading.Event = field(default_factory=threading.Event)
    lock: threading.Lock = field(default_factory=threading.Lock)
    generation: int = 0

    # ----------------------------------------------------------------------------------------------------------------
    # Opening

    @property
    def template(self) -> str:
        return self.project.source.template

    @property
    def stem(self) -> str:
        if self.template:
            return self.template
        return self.name.rsplit(".", 1)[0] if "." in self.name else self.name

    @property
    def opened(self) -> bool:
        return bool(self.data) or bool(self.template)

    def _fresh_project(self) -> Project:
        """A new design keeps this tab's machine and export choices; the per-design parts start empty."""
        p = Project()
        p.machine = self.project.machine.model_copy(deep=True)
        p.export = self.project.export.model_copy(deep=True)
        p.tolerances.quality = self.project.tolerances.quality
        return p

    def open_bytes(self, name: str, data: bytes) -> None:
        """Open a design (not computed yet: call ``compute(True)``)."""
        self.name, self.data = name, data
        self.project = self._fresh_project()
        self.project.source.file = name
        self.project.source.sha256 = hashlib.sha256(data).hexdigest()
        self._reset()
        sibling = self.files.sibling(f"{self.stem}.slotfit.yaml")
        self.offered_project = sibling.decode("utf-8", "replace") if sibling else ""

    def open_sample(self, key: str) -> None:
        name = SAMPLES[key]
        self.open_bytes(name, resources.files("slotfit.samples").joinpath(name).read_bytes())

    def open_template(self, key: str) -> None:
        self.name, self.data = "", b""
        self.project = self._fresh_project()
        self.project.source.template = key  # type: ignore[assignment]
        self._reset()
        self.offered_project = ""

    def apply_project_text(self, text: str, where: str = "project") -> None:
        """Use a project file (validated; SettingsError names the file and field)."""
        loaded = load_project(text, where)
        if self.data:
            loaded.source.file = self.project.source.file
        self.project = loaded
        self.offered_project = ""
        self._reset()

    def clear(self) -> None:
        """The end of a session: its files, caches and results are deleted."""
        self.cancel.set()
        self.files_clear()
        self.cache.clear()
        self.name, self.data = "", b""
        self.project = Project()
        self.offered_project = ""
        self._reset()

    def files_clear(self) -> None:
        clear = getattr(self.files, "clear", None)
        if callable(clear):
            clear()

    def _reset(self) -> None:
        self.analysis, self.result = None, None
        self.selected, self.tag_edges, self.error = "", [], ""

    # ----------------------------------------------------------------------------------------------------------------
    # Computing (call from a worker thread; a newer run cancels this one at its next stage or chunk)

    def needs_analysis(self, before: Project, after: Project) -> bool:
        if self.analysis is None:
            return True
        if self.template:
            return before.templates != after.templates or before.source.template != after.source.template
        return stage_keys(self.data, self.name, before)[2] != stage_keys(self.data, self.name, after)[2]

    def start(self) -> tuple[threading.Event, int]:
        """A new run: the previous one is cancelled at its next stage or chunk."""
        with self.lock:
            self.cancel.set()
            self.cancel = threading.Event()
            self.generation += 1
            return self.cancel, self.generation

    def compute(
        self, analysis: bool, project: Project | None = None, cancel: threading.Event | None = None, generation: int = 0
    ) -> bool:
        """Analyse (when asked or needed) and apply; False when a newer run cancelled or replaced this one. Runs in a
        copy of the caller's context, so its cancel event, step clock and limits never leak into the thread."""
        if cancel is None:
            cancel, generation = self.start()
        return contextvars.copy_context().run(self._compute, analysis, project, cancel, generation)

    def _compute(self, analysis: bool, project: Project | None, cancel: threading.Event, generation: int) -> bool:
        project = (project or self.project).model_copy(deep=True)
        begin_run()
        CANCEL.set(cancel)
        PROGRESS.set(self._set_progress)
        JOB_TIMEOUT.set(self.job_timeout)
        try:
            a = self.analysis
            if analysis or a is None:
                if project.source.template:
                    a = analyse_template(project)
                else:
                    a = analyse(self.data, self.name, project, self.cache, public=self.public)
                count = a.drawing.segment_count()
                if self.max_segments and count > self.max_segments:
                    raise ValueError(f"this design has {count} segments; at most {self.max_segments} are accepted here")
            r = apply(a, project, self.cache)
        except JobTimeout:
            raise
        except Cancelled:
            return False
        finally:
            self.progress = ""
        with self.lock:
            if generation != self.generation:
                return False
            self.analysis, self.result, self.error = a, r, ""
        return True

    def _set_progress(self, text: str) -> None:
        self.progress = text

    # ----------------------------------------------------------------------------------------------------------------
    # Edits (each returns the new project; the page recomputes)

    def edited(self, **changes: object) -> Project:
        p = self.project.model_copy(deep=True)
        for key, value in changes.items():
            setattr(p, key, value)
        return p

    def group_entry(self, p: Project, name: str) -> Group:
        for g in p.groups:
            if g.name == name:
                return g
        g = Group(name=name)
        p.groups.append(g)
        return g

    def with_group(self, name: str, **values: object) -> Project:
        """The project with one group's apply-stage settings changed (target, fit, depth_anchor, …)."""
        p = self.project.model_copy(deep=True)
        g = self.group_entry(p, name)
        data = g.model_dump()
        data.update(values)
        p.groups[p.groups.index(g)] = Group.model_validate(data)
        return p

    def feature(self, fid: str) -> Feature | None:
        if self.result is not None:
            for f in self.result.features:
                if f.id == fid:
                    return f
        return None

    def feature_override(self, fid: str) -> FeatureOverride:
        f = self.feature(fid)
        key = f.key if f is not None else ""
        found = self.project.feature_override(key)
        return found.model_copy() if found is not None else FeatureOverride(key=key)

    def with_feature_override(self, override: FeatureOverride) -> Project:
        p = self.project.model_copy(deep=True)
        p.features = [o for o in p.features if o.key != override.key]
        if override.model_dump(exclude={"key"}) != FeatureOverride().model_dump(exclude={"key"}):
            p.features.append(override)
        return p

    def without_feature_override(self, fid: str) -> Project:
        """'Reset to group': the feature's overrides cleared."""
        f = self.feature(fid)
        p = self.project.model_copy(deep=True)
        if f is not None:
            p.features = [o for o in p.features if o.key != f.key]
        return p

    # ----------------------------------------------------------------------------------------------------------------
    # The viewer: hover, select, tag mode

    def pick(self, element_id: str) -> str:
        """A click in the viewer: in tag mode an edge or a corner; otherwise a feature or part becomes selected."""
        if self.view.tag and element_id.startswith("edge:"):
            if element_id in self.tag_edges:
                self.tag_edges.remove(element_id)
            else:
                self.tag_edges = [*self.tag_edges[-1:], element_id]
            return "edge"
        if self.view.tag and element_id.startswith("corner:"):
            self.tag_corner = element_id
            self.tag_edges = []
            return "corner"
        self.selected = "" if element_id == self.selected else element_id
        return "select"

    def _segment(self, edge_id: str) -> tuple[str, int, int]:
        _, label, ci, k = edge_id.split(":")
        return label, int(ci), int(k)

    def tag_kinds(self) -> list[str]:
        """The kinds two picked edges can form (§5.5)."""
        if len(self.tag_edges) != 2 or self.analysis is None:
            return []
        from slotfit.geom import Line, cross, dot

        (la, ca, ka), (lb, cb, kb) = (self._segment(e) for e in self.tag_edges)
        if la != lb or ca != cb:
            return []
        part = self.analysis.drawing.part(la)
        c = part.contours[ca]
        sa, sb = c.segs[ka], c.segs[kb]
        if not (isinstance(sa, Line) and isinstance(sb, Line)) or abs(cross(sa.direction, sb.direction)) > 0.02:
            return []
        if dot(sa.direction, sb.direction) < 0:
            return ["slot"] if ca == 0 else (["mortise"] if c.kind == "through" else ["housing"])
        return ["tab", "notch"] if ca == 0 else []

    def with_tag(self, kind: str) -> Project:
        """The project with a manual feature made of the two picked edges."""
        from slotfit.detect.manual import edge_key

        assert self.analysis is not None
        keys = []
        for e in self.tag_edges:
            label, ci, k = self._segment(e)
            part = self.analysis.drawing.part(label)
            keys.append(edge_key(part.bbox(), part.contours[ci].segs[k]))
        p = self.project.model_copy(deep=True)
        p.manual.append(ManualFeature.model_validate({"kind": kind, "edges": keys}))
        self.tag_edges = []
        return p

    def with_corner(self, corner_id: str, mode: CornerMode) -> Project:
        from slotfit.corners import corner_key

        assert self.analysis is not None
        _, label, ci, k = corner_id.split(":")
        part = self.analysis.drawing.part(label)
        key = corner_key(part.bbox(), part.contours[int(ci)].segs[int(k)].b)
        p = self.project.model_copy(deep=True)
        p.corners = [c for c in p.corners if c.key != key] + [CornerOverride(key=key, mode=mode)]
        self.tag_corner = ""
        return p

    def svg(self) -> str:
        r = self.result
        if r is None:
            return ""
        v = self.view
        opts = RenderOptions(
            original=r.analysis.drawing if v.original else None,
            features=v.features,
            reliefs=v.reliefs,
            problems=v.problems,
            dimensions=v.dimensions,
            selected=self.selected,
            reliefs_at=[(ap.key or f"{label}.corner", list(ap.segs)) for label, ap in r.reliefs],
            feature_drawing=r.adjusted,
            tag=v.tag,
            dimension_labels={row["id"]: f"{row['size']} mm" for row in self.feature_rows()} if v.dimensions else {},
        )
        return render(r.drawing, r.features, r.problems, opts)

    def focus_box(self, fid: str) -> tuple[float, float, float, float] | None:
        """Where the viewer zooms for a feature (or part), in the SVG's coordinates."""
        from slotfit.geom import seg_bbox
        from slotfit.render import to_view

        r = self.result
        if r is None or r.adjusted is None:
            return None
        f = self.feature(fid)
        if f is not None:
            part = r.adjusted.part(f.part)
            c = part.contours[f.contour]
            segs = [c.segs[k] for k in f.roles.own() if k < len(c.segs)]
        else:
            try:
                segs = list(r.drawing.part(fid).outer.segs)
            except KeyError:
                return None
        if not segs:
            return None
        return to_view(r.drawing, r.analysis.drawing if self.view.original else None, seg_bbox(segs))

    # ----------------------------------------------------------------------------------------------------------------
    # Lists and tooltips

    def _after(self, f: Feature) -> tuple[float, str]:
        assert self.result is not None
        a = self.result.after.get(f.id)
        value = getattr(a, "value", f.measured.value)
        status = getattr(a, "status", "")
        if not f.enabled:
            status = "off"
        return float(value), status

    def feature_rows(self) -> list[dict[str, str]]:
        if self.result is None:
            return []
        rows = []
        for f in self.result.features:
            after, status = self._after(f)
            link = ""
            if f.position is not None:
                link = f"{f.position.reference} {fmt_g(f.position.k)}·t" + ("" if f.position.on else " (off)")
            rows.append(
                {
                    "id": f.id,
                    "kind": KIND_LABELS.get(f.kind, f.kind),
                    "size": f"{f.measured.value:.2f} → {after:.2f}",
                    "position": link,
                    "status": status or f.status,
                    "mates": ", ".join(f.mates),
                    "confidence": f"{f.confidence:.2f}",
                    "source": f.source,
                }
            )
        return rows

    def problem_rows(self) -> list[dict[str, str]]:
        if self.result is None:
            return []
        rows = [{"severity": p.severity, "message": p.message, "id": p.feature or p.part} for p in self.result.problems]
        rows += [{"severity": "warning", "message": w, "id": ""} for w in self.result.analysis.warnings]
        return rows

    def repair_rows(self) -> list[dict[str, str]]:
        if self.result is None:
            return []
        return [
            {
                "kind": r.kind.replace("_", " "),
                "count": str(r.count),
                "distance": f"{r.max_distance:.3f}",
                "message": r.message,
            }
            for r in self.result.repairs
        ]

    def tooltips(self) -> dict[str, str]:
        """Hover text per feature id: "Slot · 3.02 → 4.10 mm wide · 22 mm deep · centre · confidence 0.95"."""
        if self.result is None:
            return {}
        groups = {g.name: g for g in self.result.groups}
        out = {}
        for f in self.result.features:
            after, status = self._after(f)
            bits = [KIND_LABELS.get(f.kind, f.kind)]
            if f.kind in WIDTH_KINDS or f.kind == "hole":
                bits.append(f"{f.measured.value:.2f} → {after:.2f} mm wide")
                if f.measured.length:
                    bits.append(f"{fmt_g(round(f.measured.length, 1))} mm {'deep' if f.kind == 'slot' else 'long'}")
                g = groups.get(f.group)
                o = self.project.feature_override(f.key)
                anchor = o.width_anchor if o is not None and o.width_anchor != "group" else (g.width_anchor if g else "")
                if anchor:
                    bits.append(anchor)
            elif f.kind in DEPTH_KINDS:
                bits.append(f"{f.measured.value:.2f} → {after:.2f} mm deep")
                if f.measured.count:
                    noun = {"finger_edge": "fingers", "tab": "tabs"}.get(f.kind, "steps")
                    bits.append(f"{f.measured.count} {noun}")
            elif f.kind == "captive_nut":
                bits.append(f"{f.measured.screw} × {fmt_g(round(f.measured.value, 1))} mm screw")
            if status in ("skipped", "rolled back", "off"):
                bits.append(status)
            bits.append(f"confidence {f.confidence:.2f}")
            out[f.id] = " · ".join(bits)
        return out

    def mates(self) -> dict[str, list[str]]:
        return {f.id: list(f.mates) for f in self.result.features} if self.result is not None else {}

    # ----------------------------------------------------------------------------------------------------------------
    # Outputs

    def export_files(
        self,
        *,
        fmt: str = "",
        layers: str = "",
        design: bool = True,
        report: bool = True,
        compare: bool = True,
        project: bool = True,
    ) -> dict[str, bytes]:
        """The files Export writes (the same as `slotfit fit` for the same project)."""
        assert self.result is not None
        r = self.result
        if layers:
            p = r.project.model_copy(deep=True)
            p.export.layers = layers  # type: ignore[assignment]
            r = Result(**{**r.__dict__, "project": p})
        files = export(r, self.stem, fmt)
        keep = {}
        for name, data in files.items():
            is_design = not name.endswith((".report.md", ".compare.svg", ".slotfit.yaml"))
            wanted = (
                (is_design and design)
                or (name.endswith(".report.md") and report)
                or (name.endswith(".compare.svg") and compare)
                or (name.endswith(".slotfit.yaml") and project)
            )
            if wanted:
                keep[name] = data
        return keep

    def project_text(self) -> str:
        if self.result is not None:
            return dump_project(result_project(self.result))
        return dump_project(self.project)
