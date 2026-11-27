"""Form metadata for Pydantic settings models, with no UI dependency.

Settings models mark fields with the markers below (inside ``Annotated``); :func:`describe` turns a model class into
a list of :class:`FieldSpec` that the NiceGUI panel (``forms.panel``) renders. Units are read from ``[brackets]`` in
field descriptions.
"""

from __future__ import annotations

import re
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Literal, get_args, get_origin

from pydantic import BaseModel
from pydantic.fields import FieldInfo

UNIT_PATTERN = re.compile(r"\[([^\]]+)\]")


@dataclass(frozen=True)
class Advanced:
    """Marks a field as Advanced: hidden until the panel's Advanced switch is on."""


ADVANCED = Advanced()


@dataclass(frozen=True)
class Slider:
    """Render a number as a slider."""

    min: float
    max: float
    step: float


@dataclass(frozen=True)
class Radio:
    """Render a ``Literal`` choice as inline radio buttons (one click instead of a dropdown)."""


RADIO = Radio()


@dataclass(frozen=True)
class Choices:
    """A dropdown with a supplied list of options (for ``str`` fields)."""

    options: tuple[str, ...]


@dataclass(frozen=True)
class ShortForm:
    """Render a nested model as one text field holding its YAML short form (e.g. a size ``200x150x100``)."""


SHORT_FORM = ShortForm()

FieldKind = Literal["bool", "int", "float", "str", "choice", "model", "list", "short", "scalars"]


@dataclass
class FieldSpec:
    """How one model field is shown in a form."""

    name: str
    label: str
    kind: FieldKind
    unit: str = ""
    advanced: bool = False
    options: tuple[Any, ...] = ()
    slider: Slider | None = None
    radio: bool = False
    description: str = ""
    model: type[BaseModel] | None = None
    item_model: type[BaseModel] | None = None
    default: Any = None
    extra: dict[str, Any] = field(default_factory=dict)


def unit_of(description: str | None) -> str:
    """The unit in ``[brackets]`` of a field description, or ``""``."""
    if not description:
        return ""
    m = UNIT_PATTERN.search(description)
    return m.group(1) if m else ""


def label_of(name: str) -> str:
    text = name.rstrip("_").replace("_", " ")
    return text[:1].upper() + text[1:]


def _strip_unit(description: str | None) -> str:
    if not description:
        return ""
    return UNIT_PATTERN.sub("", description).strip()


def _is_model(tp: Any) -> bool:
    return isinstance(tp, type) and issubclass(tp, BaseModel)


def field_spec(name: str, info: FieldInfo) -> FieldSpec:
    """Describe one field of a model."""
    tp = info.annotation
    meta = list(info.metadata)
    advanced = any(isinstance(m, Advanced) for m in meta)
    slider = next((m for m in meta if isinstance(m, Slider)), None)
    choices = next((m for m in meta if isinstance(m, Choices)), None)
    short = any(isinstance(m, ShortForm) for m in meta)
    label = info.title or label_of(info.alias or name)
    common: dict[str, Any] = {
        "name": name,
        "label": label,
        "unit": unit_of(info.description),
        "advanced": advanced,
        "description": _strip_unit(info.description),
        "default": None if info.default_factory is not None else info.default,
    }
    origin = get_origin(tp)
    if origin is Literal:
        radio = any(isinstance(m, Radio) for m in meta)
        return FieldSpec(kind="choice", options=tuple(get_args(tp)), radio=radio, **common)
    if origin in (list, typing.List):  # noqa: UP006
        (item,) = get_args(tp)
        if _is_model(item):
            return FieldSpec(kind="list", item_model=item, **common)
        return FieldSpec(kind="scalars", extra={"item": item}, **common)
    if origin in (typing.Union, types.UnionType):
        raise TypeError(f"field {name!r}: unions are not allowed in settings models")
    if _is_model(tp):
        assert isinstance(tp, type)
        if short or getattr(tp, "__short_form__", False):
            return FieldSpec(kind="short", model=tp, **common)
        return FieldSpec(kind="model", model=tp, **common)
    if tp is bool:
        return FieldSpec(kind="bool", **common)
    if tp is int:
        return FieldSpec(kind="int", slider=slider, **common)
    if tp is float:
        return FieldSpec(kind="float", slider=slider, **common)
    if tp is str:
        if choices is not None:
            return FieldSpec(kind="choice", options=choices.options, **common)
        return FieldSpec(kind="str", **common)
    raise TypeError(f"field {name!r}: type {tp!r} is not allowed in settings models")


def describe(model: type[BaseModel]) -> list[FieldSpec]:
    """Describe every field of a settings model, in declaration order."""
    return [field_spec(name, info) for name, info in model.model_fields.items()]


def visible_fields(model: type[BaseModel]) -> list[str]:
    """Names of the fields shown without the Advanced switch."""
    return [s.name for s in describe(model) if not s.advanced]


def check_form_model(model: type[BaseModel], seen: set[type[BaseModel]] | None = None) -> None:
    """Raise TypeError when a model (or a nested one) breaks the form rules of SPEC §3."""
    seen = seen if seen is not None else set()
    if model in seen:
        return
    seen.add(model)
    if model.model_config.get("extra") != "forbid":
        raise TypeError(f"{model.__name__}: settings models must use extra='forbid'")
    for name, info in model.model_fields.items():
        if info.is_required() and name != "slotfit":
            raise TypeError(f"{model.__name__}.{name}: every settings field needs a default")
        spec = field_spec(name, info)
        if spec.model is not None and spec.kind == "model":
            check_form_model(spec.model, seen)
        if spec.item_model is not None:
            check_form_model(spec.item_model, seen)
