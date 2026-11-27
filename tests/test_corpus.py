"""Real files (SPEC §13): every file in tests/corpus/ meets the expectation file next to it."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
import yaml

from slotfit.pipeline import analyse
from slotfit.settings import Project, Tolerances

CORPUS = Path(__file__).parent / "corpus"
FILES = sorted(p for p in CORPUS.iterdir() if p.is_file() and not p.name.endswith((".expect.yaml", ".md")))


def test_the_corpus_ships_the_two_samples() -> None:
    assert {"box-3mm.svg", "egg-crate-3mm.dxf"} <= {p.name for p in FILES}


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_corpus_file_meets_its_expectation(path: Path) -> None:
    expect = yaml.safe_load(path.with_name(path.name + ".expect.yaml").read_text())
    project = Project(tolerances=Tolerances.model_validate({"quality": expect.get("quality", "normal")}))
    a = analyse(path.read_bytes(), path.name, project)
    assert len(a.drawing.parts) == expect["parts"]
    assert a.groups and a.groups[0].design == pytest.approx(expect["design"], abs=0.01)
    assert dict(Counter(f.kind for f in a.features)) == expect["features"]
