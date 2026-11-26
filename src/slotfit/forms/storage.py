"""YAML load and save for settings models: the format-key check of SPEC §11.1 and crash-safe writes."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError


class SettingsError(ValueError):
    """A settings file that cannot be read; the message reads ``file: field: message``."""


def format_location(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += ("." if out else "") + str(part)
    return out or "(root)"


def validation_message(filename: str, error: ValidationError) -> str:
    """Every error of a ValidationError as ``file: field: message`` lines."""
    lines = []
    for e in error.errors():
        loc = tuple(p for p in e["loc"] if not (isinstance(p, str) and p.startswith("function-")))
        lines.append(f"{filename}: {format_location(loc)}: {e['msg']}")
    return "\n".join(lines)


def parse_yaml(text: str, filename: str) -> Any:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SettingsError(f"{filename}: (yaml): {exc}") from exc


def load_model[M: BaseModel](model: type[M], text: str, filename: str, format_key: str = "", format_version: int = 0) -> M:
    """Validate YAML text as ``model``. With ``format_key``, the first key must be ``format_key: format_version``."""
    data = parse_yaml(text, filename)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise SettingsError(f"{filename}: (root): expected a mapping")
    if format_key:
        if format_key not in data:
            raise SettingsError(f"{filename}: {format_key}: missing; this is not a slotfit project file")
        if data[format_key] != format_version or isinstance(data[format_key], bool):
            raise SettingsError(
                f"{filename}: {format_key}: unsupported format version {data[format_key]!r} (expected {format_version})"
            )
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise SettingsError(validation_message(filename, exc)) from exc


class _FlowMap(dict[Any, Any]):
    pass


class _FlowList(list[Any]):
    pass


class _Dumper(yaml.SafeDumper):
    pass


_Dumper.add_representer(_FlowMap, lambda d, data: d.represent_mapping("tag:yaml.org,2002:map", data.items(), flow_style=True))
_Dumper.add_representer(_FlowList, lambda d, data: d.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True))


def _leaf(value: Any) -> bool:
    return not isinstance(value, dict | list)


def _mark_flow(value: Any, top: bool) -> Any:
    if isinstance(value, dict):
        items = {k: _mark_flow(v, False) for k, v in value.items()}
        return _FlowMap(items) if not top and all(_leaf(v) for v in value.values()) else items
    if isinstance(value, list):
        seq = [_mark_flow(v, False) for v in value]
        return _FlowList(seq) if all(_leaf(v) for v in value) else seq
    return value


def dump_yaml(data: Any) -> str:
    """Block style at the top level; collections that hold only scalars in flow style (``machine: {process: router}``)."""
    return yaml.dump(_mark_flow(data, True), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=120)


def write_atomic(path: Path, data: bytes) -> None:
    """Write to a temporary file in the same folder, then rename it over the target (crash-safe)."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save_text(path: Path, text: str) -> None:
    write_atomic(path, text.encode("utf-8"))
