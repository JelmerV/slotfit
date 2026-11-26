"""Templates (SPEC §4.5, §4.6): four built-in generators, extendable through ``slotfit.templates`` entry points."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel

from slotfit.registry import Registry
from slotfit.settings import Project
from slotfit.templates.build import TemplateResult
from slotfit.templates.egg_crate import EggCrate
from slotfit.templates.finger_box import FingerBox
from slotfit.templates.tab_box import TabBox
from slotfit.templates.tray import Tray


class Template(Protocol):
    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...
    @property
    def Settings(self) -> type[BaseModel]: ...

    def generate(self, s: Any) -> TemplateResult: ...


TEMPLATES: Registry[Template] = Registry("template", "slotfit.templates")
for _t in (FingerBox(), Tray(), EggCrate(), TabBox()):
    TEMPLATES.add(_t.key, _t)


def generate(project: Project) -> TemplateResult:
    """Run the project's template with its settings."""
    template = TEMPLATES.get(project.source.template)
    return template.generate(project.template_settings())


__all__ = ["TEMPLATES", "Template", "TemplateResult", "generate"]
