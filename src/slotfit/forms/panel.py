"""``SettingsPanel``: a NiceGUI form generated from a Pydantic settings model (SPEC §12.2).

Every widget edits a nested plain-data copy of the model; after each edit the copy is validated. A valid copy becomes
the panel's model and ``on_change(model)`` is called after ``debounce`` seconds of quiet; an invalid one shows the
error on the field it belongs to and calls nothing.
"""

from __future__ import annotations

import contextlib
import inspect
from collections.abc import Callable
from typing import Any

from nicegui import app, background_tasks, ui
from nicegui.elements.mixins.validation_element import ValidationElement
from pydantic import BaseModel, ValidationError

from slotfit.forms.fields import FieldSpec, describe

DEBOUNCE_S = 0.3
OPEN_KEY = "slotfit.forms.open"

Path = tuple[str | int, ...]


def path_name(path: Path) -> str:
    out = ""
    for p in path:
        out += f"[{p}]" if isinstance(p, int) else ("." if out else "") + p
    return out


def _get(data: Any, path: Path) -> Any:
    for p in path:
        data = data[p]
    return data


def _set(data: Any, path: Path, value: Any) -> None:
    for p in path[:-1]:
        data = data[p]
    data[path[-1]] = value


def _parse_scalars(text: str, item: type) -> list[Any]:
    parts = [p.strip() for p in str(text).replace(";", ",").split(",") if p.strip()]
    return [item(p) for p in parts]


class SettingsPanel:
    """A form for one settings model, with ``on_change(model)`` after every valid edit."""

    def __init__(
        self,
        model: BaseModel,
        on_change: Callable[[Any], Any] | None = None,
        *,
        read_only: bool = False,
        advanced: bool = False,
        debounce: float = DEBOUNCE_S,
        name: str = "settings",
        show_advanced_switch: bool = True,
        shown_when: dict[str, Callable[[dict[str, Any]], bool]] | None = None,
    ) -> None:
        self.model_type = type(model)
        self.model = model
        self.on_change = on_change
        self.read_only = read_only
        self.debounce = debounce
        self.name = name
        self.values: dict[str, Any] = model.model_dump(mode="python", by_alias=False)
        self.widgets: dict[str, ui.element] = {}
        self.errors: dict[str, str] = {}
        self.advanced_rows: list[ui.element] = []
        self.rows: dict[str, ui.element] = {}
        self.shown_when = shown_when or {}  # top-level field -> predicate on the current values (e.g. router only)
        self._timer: ui.timer | None = None
        self._open_fallback: dict[str, bool] = {}
        self.container = ui.column().classes("w-full gap-1")
        with self.container:
            if show_advanced_switch:
                self.advanced_switch = ui.switch("Advanced", value=advanced, on_change=lambda e: self._show_advanced(e.value))
                self.advanced_switch.mark(f"{name}:advanced")
            self.body = ui.column().classes("w-full gap-1")
        self._build()
        self._show_advanced(advanced)

    def _build(self) -> None:
        self.widgets.clear()
        self.advanced_rows.clear()
        self.body.clear()
        with self.body:
            self._fields(self.model_type, (), advanced_parent=False)
        self._show_advanced(self.advanced_switch.value if hasattr(self, "advanced_switch") else False)

    def _fields(self, model_type: type[BaseModel], prefix: Path, advanced_parent: bool) -> None:
        for spec in describe(model_type):
            path = (*prefix, spec.name)
            row = ui.row().classes("w-full items-center gap-2 no-wrap")
            self.rows[path_name(path)] = row
            if spec.advanced or advanced_parent:
                self.advanced_rows.append(row)
            with row:
                self._widget(spec, path, spec.advanced or advanced_parent)

    def _is_open(self, key: str) -> bool:
        try:
            store = app.storage.tab.setdefault(OPEN_KEY, {})
            return bool(store.get(key, False))
        except (RuntimeError, AssertionError, KeyError):
            return self._open_fallback.get(key, False)

    def _remember_open(self, key: str, value: bool) -> None:
        self._open_fallback[key] = value
        with contextlib.suppress(RuntimeError, AssertionError, KeyError):
            app.storage.tab.setdefault(OPEN_KEY, {})[key] = value

    def _widget(self, spec: FieldSpec, path: Path, advanced: bool) -> None:
        key = path_name(path)
        value = _get(self.values, path)
        suffix = f" [{spec.unit}]" if spec.unit else ""
        label = spec.label
        widget: ui.element
        if spec.kind == "bool":
            widget = ui.switch(label, value=bool(value), on_change=lambda e, p=path: self.edit(p, e.value))
        elif spec.kind in ("int", "float"):
            if spec.slider is not None:
                ui.label(label)
                widget = ui.slider(
                    min=spec.slider.min,
                    max=spec.slider.max,
                    step=spec.slider.step,
                    value=value,
                    on_change=lambda e, p=path: self.edit(p, e.value),
                )
            else:
                widget = ui.number(
                    label + suffix,
                    value=value,
                    format="%g" if spec.kind == "float" else "%d",
                    on_change=lambda e, p=path, k=spec.kind: self.edit(p, self._number(e.value, k)),
                )
                if spec.unit:
                    widget.props(f'suffix="{spec.unit}"')
        elif spec.kind == "choice" and spec.radio:
            ui.label(label).classes("text-sm text-gray-600")
            widget = ui.radio(list(spec.options), value=value, on_change=lambda e, p=path: self.edit(p, e.value)).props(
                "inline"
            )
        elif spec.kind == "choice":
            widget = ui.select(list(spec.options), label=label, value=value, on_change=lambda e, p=path: self.edit(p, e.value))
        elif spec.kind in ("str", "short"):
            widget = ui.input(label + suffix, value=str(value), on_change=lambda e, p=path: self.edit(p, e.value))
        elif spec.kind == "scalars":
            item = spec.extra.get("item", float)
            text = ", ".join(f"{v:g}" if isinstance(v, float) else str(v) for v in value)
            widget = ui.input(
                label + suffix, value=text, on_change=lambda e, p=path, it=item: self._edit_scalars(p, e.value, it)
            )
        elif spec.kind == "model":
            assert spec.model is not None
            exp = ui.expansion(label, value=self._is_open(key)).classes("w-full")
            exp.on_value_change(lambda e, k=key: self._remember_open(k, bool(e.value)))
            with exp:
                self._fields(spec.model, path, advanced)
            widget = exp
        elif spec.kind == "list":
            assert spec.item_model is not None
            exp = ui.expansion(f"{label} ({len(value)})", value=self._is_open(key)).classes("w-full")
            exp.on_value_change(lambda e, k=key: self._remember_open(k, bool(e.value)))
            with exp:
                for i in range(len(value)):
                    with ui.card().classes("w-full p-2"):
                        self._fields(spec.item_model, (*path, i), advanced)
                        rm = ui.button("Remove", on_click=lambda _e, p=path, j=i: self.remove_item(p, j)).props("flat dense")
                        rm.mark(f"{self.name}:{key}[{i}]:remove")
                        if self.read_only:
                            rm.disable()
                add = ui.button("Add", on_click=lambda _e, p=path, s=spec: self.add_item(p, s)).props("flat dense")
                add.mark(f"{self.name}:{key}:add")
                if self.read_only:
                    add.disable()
            widget = exp
        else:  # pragma: no cover - describe() raises for anything else
            raise TypeError(spec.kind)
        widget.mark(f"{self.name}:{key}")
        if isinstance(widget, ValidationElement):
            widget.without_auto_validation()
        if spec.description:
            widget.tooltip(spec.description)
        if self.read_only and spec.kind not in ("model", "list"):
            widget.disable()
        self.widgets[key] = widget

    @staticmethod
    def _number(value: Any, kind: str) -> Any:
        if value is None or value == "":
            return value
        try:
            return int(value) if kind == "int" and float(value).is_integer() else float(value)
        except (TypeError, ValueError):
            return value

    def _show_advanced(self, show: bool) -> None:
        for row in self.advanced_rows:
            row.set_visibility(show)
        self._apply_conditions()

    def _apply_conditions(self) -> None:
        advanced = bool(self.advanced_switch.value) if hasattr(self, "advanced_switch") else False
        for name, shown in self.shown_when.items():
            row = self.rows.get(name)
            if row is not None:
                row.set_visibility(bool(shown(self.values)) and (advanced or row not in self.advanced_rows))

    # ----------------------------------------------------------------------------------------------------------------
    def _edit_scalars(self, path: Path, text: str, item: type) -> None:
        try:
            values = _parse_scalars(text, item)
        except ValueError:
            self._show_errors({path_name(path): f"expected a list of numbers, got {text!r}"})
            return
        self.edit(path, values)

    def edit(self, path: Path, value: Any) -> bool:
        """Set one value; validate; on success schedule ``on_change``. Returns whether the result is valid."""
        if self.read_only:
            return False
        _set(self.values, path, value)
        ok = self._validate()
        self._apply_conditions()
        return ok

    def add_item(self, path: Path, spec: FieldSpec) -> None:
        assert spec.item_model is not None
        item = spec.item_model().model_dump(mode="python", by_alias=False)
        _get(self.values, path).append(item)
        if self._validate():
            self._build()

    def remove_item(self, path: Path, index: int) -> None:
        del _get(self.values, path)[index]
        if self._validate():
            self._build()

    def _validate(self) -> bool:
        try:
            model = self.model_type.model_validate(self.values)
        except ValidationError as exc:
            errors: dict[str, str] = {}
            for e in exc.errors():
                loc = tuple(p for p in e["loc"] if not (isinstance(p, str) and p.startswith("function-")))
                errors.setdefault(self._widget_key(loc), e["msg"])
            self._show_errors(errors)
            return False
        self._show_errors({})
        self.model = model
        self._schedule()
        return True

    def _widget_key(self, loc: tuple[Any, ...]) -> str:
        """The widget an error belongs to: the longest prefix of its location that has a widget."""
        for n in range(len(loc), 0, -1):
            key = path_name(tuple(loc[:n]))
            if key in self.widgets:
                return key
        return path_name(tuple(loc))

    def _show_errors(self, errors: dict[str, str]) -> None:
        for key in set(self.errors) - set(errors):
            widget = self.widgets.get(key)
            if isinstance(widget, ValidationElement):
                widget.error = None
            elif widget is not None:
                widget.props(remove="error error-message")
        for key, msg in errors.items():
            widget = self.widgets.get(key)
            if isinstance(widget, ValidationElement):
                widget.error = msg
            elif widget is not None:
                safe = msg.replace('"', "'")
                widget.props(f'error error-message="{safe}"')
        self.errors = errors

    def _schedule(self) -> None:
        if self.on_change is None:
            return
        if self.debounce <= 0:
            self._fire()
            return
        if self._timer is not None:
            self._timer.cancel()
        with self.container:
            self._timer = ui.timer(self.debounce, self._fire, once=True)

    def _fire(self) -> None:
        self._timer = None
        if self.on_change is not None:
            result = self.on_change(self.model)
            if inspect.isawaitable(result):  # an async handler runs as a background task
                background_tasks.create(result, name=f"{self.name} change")

    def set_model(self, model: BaseModel) -> None:
        """Replace the model shown (e.g. after a project is loaded) without calling ``on_change``."""
        self.model = model
        self.values = model.model_dump(mode="python", by_alias=False)
        self._build()
