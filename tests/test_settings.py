"""Settings models (SPEC §11): YAML round trips, short forms, error messages, form rules."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from slotfit.forms.fields import check_form_model, visible_fields
from slotfit.forms.storage import SettingsError
from slotfit.settings import (
    CornerOverride,
    DetectSettings,
    EggCrateSettings,
    ExportSettings,
    FeatureOverride,
    FingerBoxSettings,
    Group,
    ImportSettings,
    LayerRule,
    Machine,
    ManualFeature,
    PartSheet,
    Project,
    RepairSettings,
    Screw,
    Size,
    Source,
    TabBoxSettings,
    Templates,
    Tolerances,
    TraySettings,
    dump_project,
    is_near_stock,
    load_project,
    project_dump,
)

ALL_MODELS: list[type[BaseModel]] = [
    Project,
    Source,
    Templates,
    FingerBoxSettings,
    TraySettings,
    EggCrateSettings,
    TabBoxSettings,
    ImportSettings,
    LayerRule,
    RepairSettings,
    Tolerances,
    DetectSettings,
    Group,
    PartSheet,
    Machine,
    FeatureOverride,
    ManualFeature,
    CornerOverride,
    ExportSettings,
    Screw,
]


def full_project() -> Project:
    """A project with a non-default value in every section."""
    p = Project()
    p.source = Source(file="box-3mm.svg", sha256="9f2c" * 16)
    p.templates.finger_box.size = Size.of("160x120x80")
    p.templates.tab_box.fastening = "M3"
    p.units = "in"
    p.scale = 2.0
    p.import_.page = 3
    p.layers = [
        LayerRule.model_validate({"match": "ENGRAVE*", "as": "engrave"}),
        LayerRule.model_validate({"match": "#00ff00", "as": "pocket", "depth": 6}),
    ]
    p.repair.close_offered_gaps = True
    p.tolerances.quality = "rough"
    p.tolerances.match_tolerance = 0.4
    p.detect.design = 3.0
    p.groups = [
        Group(name="3 mm sheet", design=3.0, design_gap=2.85, target=4.0, anchor_asked=True),
        Group(name="6 mm sheet", design=6.0, design_gap=6.0, target=6.2, fit="custom", clearance=0.12),
    ]
    p.parts = [PartSheet(part="P4", sheet="6 mm sheet")]
    p.machine = Machine(process="router", corners="auto", corner_allowance=0.2)
    p.features = [
        FeatureOverride(key="5b1e0c7a", enabled=False),
        FeatureOverride(key="77a0d2f1", blind=True, depth=9),
        FeatureOverride.model_validate({"key": "1c93aa04", "position": {"mode": "manual", "edge": 3, "k": 0.5}}),
        FeatureOverride(key="3e9d01b2", mate="c41f7a90"),
    ]
    p.manual = [ManualFeature(kind="slot", edges=["a81f2c03", "0b7d1144"])]
    p.corners = [CornerOverride(key="4f00aa12", mode="none")]
    p.export = ExportSettings(format="dxf", layers="cam")
    p.stock = [3.0, 4.0]
    p.hardware = [Screw(size="M3", clearance=3.5, nut_af=5.5, nut_t=2.4)]
    return p


@pytest.mark.parametrize("model", ALL_MODELS, ids=lambda m: m.__name__)
def test_every_model_is_a_valid_form(model: type[BaseModel]) -> None:
    check_form_model(model)


@pytest.mark.parametrize("model", ALL_MODELS, ids=lambda m: m.__name__)
def test_every_model_round_trips_defaults(model: type[BaseModel]) -> None:
    obj = model()
    data = obj.model_dump()
    assert model.model_validate(data) == obj


def test_full_project_round_trips_through_yaml() -> None:
    p = full_project()
    text = dump_project(p)
    assert load_project(text, "p.slotfit.yaml") == p


def test_default_project_writes_only_the_format_key() -> None:
    assert dump_project(Project()).strip() == "slotfit: 1"


def test_format_key_is_first() -> None:
    data = project_dump(full_project())
    assert next(iter(data)) == "slotfit"


def test_size_short_form() -> None:
    p = Project()
    p.templates.finger_box.size = Size.of("160x120x80")
    text = dump_project(p)
    assert "size: 160x120x80" in text
    assert load_project(text, "p.yaml").templates.finger_box.size == Size(length=160, width=120, height=80)
    assert Size.of("200×150×100.5").height == 100.5


def test_fit_short_form() -> None:
    p = load_project("slotfit: 1\ngroups:\n  - {name: a, fit: 0.12}\n", "p.yaml")
    assert p.groups[0].fit == "custom"
    assert p.groups[0].clearance == pytest.approx(0.12)
    text = dump_project(p)
    assert "fit: 0.12" in text
    assert "clearance" not in text


def test_spec_example_project_loads() -> None:
    text = """
slotfit: 1
source: {file: box-3mm.svg, sha256: 9f2c}
layers:
  - {match: "ENGRAVE*", as: engrave}
  - {match: "#00ff00", as: pocket, depth: 6}
repair: {close_offered_gaps: true}
groups:
  - {name: 3 mm sheet, design: 3.0, design_gap: 3.0, target: 4.0, anchor_asked: true}
machine: {process: router, corners: auto, corner_allowance: 0.2}
features:
  - {key: 5b1e0c7a, enabled: false}
  - {key: 77a0d2f1, blind: true, depth: 9}
  - {key: 1c93aa04, position: {mode: manual, edge: 3, reference: centre, k: 0.5}}
  - {key: 3e9d01b2, mate: c41f7a90}
manual:
  - {kind: slot, edges: [a81f2c03, 0b7d1144]}
corners:
  - {key: 4f00aa12, mode: none}
export: {format: dxf, layers: cam}
"""
    p = load_project(text, "box.slotfit.yaml")
    assert p.machine.process == "router"
    assert p.layers[1].as_ == "pocket"
    assert p.features[2].position.k == 0.5
    assert load_project(dump_project(p), "again.yaml") == p


def test_unknown_key_fails_as_file_field_message() -> None:
    with pytest.raises(SettingsError) as exc:
        load_project("slotfit: 1\nmachine: {tool_diametre: 6}\n", "box.slotfit.yaml")
    assert str(exc.value) == "box.slotfit.yaml: machine.tool_diametre: Extra inputs are not permitted"


def test_bad_value_names_file_and_field() -> None:
    with pytest.raises(SettingsError) as exc:
        load_project("slotfit: 1\ngroups:\n  - {target: -1}\n", "a.yaml")
    assert str(exc.value).startswith("a.yaml: groups[0].target: ")


def test_missing_or_wrong_format_key_is_refused() -> None:
    with pytest.raises(SettingsError, match="slotfit: missing"):
        load_project("machine: {process: router}\n", "a.yaml")
    with pytest.raises(SettingsError, match="unsupported format version"):
        load_project("slotfit: 2\n", "a.yaml")


def test_host_settings_are_refused_in_a_project_file() -> None:
    with pytest.raises(SettingsError, match="Extra inputs"):
        load_project("slotfit: 1\nimport: {inkscape: /usr/bin/evil}\n", "a.yaml")


def test_quality_presets_resolve() -> None:
    t = Tolerances(quality="rough").resolved()
    assert t.straighten_tolerance == 0.15
    assert t.angle_snap == 2.0
    assert t.match_tolerance(3.0) == pytest.approx(0.3)
    assert t.match_tolerance(6.0) == pytest.approx(0.6)
    n = Tolerances().resolved()
    assert n.join_tolerance == 0.05
    assert n.match_tolerance(3.0) == pytest.approx(0.15)
    assert n.match_tolerance(10.0) == pytest.approx(0.5)
    own = Tolerances(join_tolerance=0.2, match_tolerance=0.25).resolved()
    assert own.join_tolerance == 0.2
    assert own.match_tolerance(10.0) == 0.25


def test_default_form_has_at_most_eight_fields() -> None:
    visible = visible_fields(Group) + visible_fields(Machine)
    assert visible == ["target", "fit", "depth_anchor", "process", "tool_diameter", "corners", "corner_allowance", "kerf"]


@pytest.mark.parametrize("model", [FingerBoxSettings, TraySettings, EggCrateSettings, TabBoxSettings])
def test_templates_show_at_most_six_fields(model: type[BaseModel]) -> None:
    assert len(visible_fields(model)) <= 6


def test_machine_defaults_by_process_and_material() -> None:
    assert Machine().corners_style() == "none"
    assert Machine(process="router").corners_style() == "auto"
    assert Machine(process="router", corners="tbone").corners_style() == "tbone"
    assert Machine().allowance() == 0.2
    assert Machine(material="acrylic").allowance() == 0.0
    assert Machine(corner_allowance=0.3).allowance() == 0.3


def test_fit_presets() -> None:
    g = Group()
    assert g.clearance_for("laser") == 0.0
    assert g.clearance_for("router") == 0.10
    assert Group(fit="press").clearance_for("laser") == -0.05
    assert Group(fit="loose").clearance_for("none") == 0.30
    assert Group(fit="custom", clearance=0.07).clearance_for("router") == 0.07


def test_stock_near() -> None:
    stock = Project().stock
    assert is_near_stock(3.08, stock) == [3.0, 3.175]
    assert is_near_stock(3.15, stock) == [3.175]
    assert set(is_near_stock(3.09, stock)) == {3.0, 3.175}
    assert is_near_stock(1.1, stock) == []
