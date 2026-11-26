"""Pydantic settings models as forms (SPEC §12.2).

``fields`` and ``storage`` have no UI dependency; ``panel`` (NiceGUI) is imported only by the GUI.
"""

from slotfit.forms.fields import ADVANCED, SHORT_FORM, Advanced, Choices, FieldSpec, ShortForm, Slider, describe

__all__ = ["ADVANCED", "SHORT_FORM", "Advanced", "Choices", "FieldSpec", "ShortForm", "Slider", "describe"]
