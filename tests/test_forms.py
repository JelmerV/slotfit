"""The forms package (SPEC §12.2): models in, events out."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from nicegui import ui
from nicegui.testing.user_simulation import user_simulation
from pydantic import BaseModel, ConfigDict, Field

from slotfit.forms.fields import ADVANCED, Slider, check_form_model, describe, unit_of, visible_fields
from slotfit.forms.panel import SettingsPanel
from slotfit.forms.storage import SettingsError, load_model, write_atomic
from slotfit.settings import FingerBoxSettings, Machine, Project

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = "a"
    depth: float = Field(0.0, ge=0, description="Pocket depth [mm]")


class Demo(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    width: float = Field(3.0, gt=0, description="Width [mm]")
    count: int = Field(2, ge=1)
    mode: Literal["a", "b"] = "a"
    flag: bool = False
    level: Annotated[float, Slider(0, 1, 0.1)] = 0.5
    secret: Annotated[float, ADVANCED] = Field(1.0, description="Hidden knob [°]")
    items: list[Item] = Field(default_factory=list)


def test_describe_kinds_units_and_markers() -> None:
    specs = {s.name: s for s in describe(Demo)}
    assert specs["width"].kind == "float" and specs["width"].unit == "mm"
    assert specs["count"].kind == "int"
    assert specs["mode"].kind == "choice" and specs["mode"].options == ("a", "b")
    assert specs["flag"].kind == "bool"
    assert specs["level"].slider == Slider(0, 1, 0.1)
    assert specs["secret"].advanced and specs["secret"].unit == "°"
    assert specs["items"].kind == "list" and specs["items"].item_model is Item
    assert visible_fields(Demo) == ["width", "count", "mode", "flag", "level", "items"]
    assert unit_of("Depth [mm]") == "mm" and unit_of("none") == ""


def test_short_form_and_nested_models() -> None:
    specs = {s.name: s for s in describe(FingerBoxSettings)}
    assert specs["size"].kind == "short"
    project_specs = {s.name: s for s in describe(Project)}
    assert project_specs["machine"].kind == "model"
    assert project_specs["stock"].kind == "scalars"
    assert project_specs["import_"].label == "Import"


def test_form_rules_reject_unions_and_dicts() -> None:
    class Bad(BaseModel):
        model_config = ConfigDict(extra="forbid")
        value: float | None = None

    with pytest.raises(TypeError, match="union"):
        check_form_model(Bad)

    class Loose(BaseModel):
        value: float = 1.0

    with pytest.raises(TypeError, match="extra='forbid'"):
        check_form_model(Loose)


def test_storage_format_key_and_atomic_write(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match="missing"):
        load_model(Demo, "width: 2\n", "d.yaml", "slotfit", 1)
    with pytest.raises(SettingsError, match=r"d\.yaml: slotfit: Extra inputs"):
        load_model(Demo, "slotfit: 1\nwidth: 2\n", "d.yaml")
    target = tmp_path / "out.yaml"
    write_atomic(target, b"one")
    write_atomic(target, b"two")
    assert target.read_bytes() == b"two"
    assert [p.name for p in tmp_path.iterdir()] == ["out.yaml"]


async def test_panel_edit_calls_on_change_with_valid_model() -> None:
    changes: list[Any] = []

    def root() -> None:
        SettingsPanel(Demo(), changes.append, debounce=0, name="demo")

    async with user_simulation(root) as user:
        await user.open("/")
        user.find(marker="demo:width").clear().type("4.5")
        assert changes and changes[-1].width == 4.5
        user.find(marker="demo:mode").click()
        user.find("b").click()
        assert changes[-1].mode == "b"
        user.find(marker="demo:flag").click()
        assert changes[-1].flag is True


async def test_panel_invalid_input_shows_error_and_calls_nothing() -> None:
    changes: list[Any] = []
    panels: list[SettingsPanel] = []

    def root() -> None:
        panels.append(SettingsPanel(Demo(), changes.append, debounce=0, name="demo"))

    async with user_simulation(root) as user:
        await user.open("/")
        user.find(marker="demo:count").clear().type("0")
        assert changes == []
        panel = panels[0]
        assert "count" in panel.errors
        widget = panel.widgets["count"]
        assert isinstance(widget, ui.number) and widget.error
        user.find(marker="demo:count").clear().type("3")
        assert changes[-1].count == 3
        assert panel.errors == {}


async def test_panel_list_add_and_remove() -> None:
    changes: list[Any] = []

    def root() -> None:
        SettingsPanel(Demo(), changes.append, debounce=0, name="demo")

    async with user_simulation(root) as user:
        await user.open("/")
        user.find(marker="demo:items:add").click()
        assert len(changes[-1].items) == 1
        user.find(marker="demo:items:add").click()
        assert len(changes[-1].items) == 2
        user.find(marker="demo:items[0].depth").clear().type("6")
        assert changes[-1].items[0].depth == 6
        user.find(marker="demo:items[1]:remove").click()
        assert len(changes[-1].items) == 1


async def test_panel_advanced_switch_and_read_only() -> None:
    panels: list[SettingsPanel] = []

    def root() -> None:
        panels.append(SettingsPanel(Machine(), None, name="m"))
        panels.append(SettingsPanel(Machine(), None, name="ro", read_only=True))

    async with user_simulation(root) as user:
        await user.open("/")
        await user.should_see(marker="m:process")
        assert not panels[0].advanced_rows[0].visible
        user.find(marker="m:advanced").click()
        assert all(row.visible for row in panels[0].advanced_rows)
        ro = panels[1]
        assert not ro.edit(("kerf",), 0.2)
        assert isinstance(ro.model, Machine) and ro.model.kerf == 0.0


async def test_panel_short_form_size() -> None:
    changes: list[Any] = []

    def root() -> None:
        SettingsPanel(FingerBoxSettings(), changes.append, debounce=0, name="fb")

    async with user_simulation(root) as user:
        await user.open("/")
        user.find(marker="fb:size").clear().type("160x120x80")
        assert changes[-1].size.height == 80
        user.find(marker="fb:size").clear().type("abc")
        assert changes[-1].size.height == 80


async def test_panel_debounces_on_change() -> None:
    changes: list[Any] = []

    def root() -> None:
        SettingsPanel(Demo(), changes.append, debounce=0.05, name="demo")
        ui.label("ready")

    async with user_simulation(root) as user:
        await user.open("/")
        user.find(marker="demo:width").clear().type("5")
        user.find(marker="demo:width").clear().type("6")
        assert changes == []
        import asyncio

        await asyncio.sleep(0.3)
        assert len(changes) == 1 and changes[0].width == 6
