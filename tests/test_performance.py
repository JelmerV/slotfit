"""Performance targets (SPEC §12.4): budgets with a 3× margin, linear growth, and part chunks that re-run only when
their input changed. — Performance."""

from __future__ import annotations

import gc
import statistics
import time
from collections import Counter
from collections.abc import Iterator

import pytest

from slotfit import pipeline
from slotfit.exporters import PRESETS, write
from slotfit.pipeline import Analysis, ChunkInput, ChunkOutput, analyse, analyse_template, apply
from slotfit.render import RenderOptions, render
from slotfit.settings import Project
from tests.fixtures.perf import design

MARGIN = 3.0  # CI machines are slower than a laptop
BUDGETS = {5_000: (1.0, 0.150), 50_000: (10.0, 1.5)}  # [s] open + repair + detect; apply + render after an edit
BIG_OUTLINE = {5_000: 2_000, 50_000: 20_000}


def _laser(a: Analysis, target: float) -> Project:
    return Project.model_validate(
        {"groups": [{"name": a.groups[0].name, "target": target}], "machine": {"process": "laser", "kerf": 0.15}}
    )


@pytest.fixture(scope="module")
def designs() -> Iterator[dict[int, tuple[bytes, int]]]:
    pipeline._CHUNKS.clear()  # what earlier tests left in the process-wide chunk cache is not this design's work
    out = {}
    for size in BUDGETS:
        d = design(size, BIG_OUTLINE[size])
        assert d.segment_count() >= size and max(len(c.segs) for p in d.parts for c in p.contours) >= BIG_OUTLINE[size]
        out[size] = (write(d, "dxf", PRESETS["simple"]), d.segment_count())
    analyse(out[5_000][0], "warm-up.dxf", Project())  # imports and first-call costs are not part of a measure
    yield out


def test_open_apply_and_render_stay_within_budget_and_grow_linearly(designs: dict[int, tuple[bytes, int]]) -> None:
    applies: dict[int, float] = {}
    for size, (data, count) in designs.items():
        open_budget, apply_budget = BUDGETS[size]
        gc.collect()  # the timings measure slotfit, not a collection of garbage other tests left behind
        t0 = time.perf_counter()
        a = analyse(data, "perf.dxf", Project())
        opened = time.perf_counter() - t0
        assert a.groups and a.features
        assert opened < MARGIN * open_budget, f"{count} segments opened in {opened:.2f} s"
        runs = []
        for target in (4.0, 4.1, 4.2):  # a thickness change: every chunk runs again
            gc.collect()
            t0 = time.perf_counter()
            r = apply(a, _laser(a, target))
            applied = time.perf_counter() - t0
            render(r.drawing, r.features, r.problems, RenderOptions())
            total = time.perf_counter() - t0
            assert not r.errors
            assert total < MARGIN * apply_budget, f"{count} segments applied and rendered in {total:.3f} s"
            runs.append(applied)
        applies[size] = statistics.median(runs)
    ratio = applies[50_000] / applies[5_000]
    assert ratio < 20, f"apply time grew {ratio:.1f}× for 10× the segments"


class Counting:
    def __init__(self) -> None:
        self.parts: Counter[str] = Counter()
        self.real = pipeline.run_chunk

    def __call__(self, inp: ChunkInput) -> ChunkOutput:
        self.parts[inp.part.label] += 1
        return self.real(inp)


def test_an_edit_runs_only_the_chunks_whose_input_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    p = Project.model_validate({"source": {"template": "finger_box"}, "machine": {"process": "laser", "kerf": 0.1}})
    a = analyse_template(p)
    counting = Counting()
    monkeypatch.setattr(pipeline, "run_chunk", counting)
    monkeypatch.setattr(pipeline, "_CHUNKS", type(pipeline._CHUNKS)())
    base = p.model_copy(deep=True)
    base.groups = [g.model_copy(update={"target": 3.7}) for g in a.groups]
    apply(a, base)
    assert set(counting.parts) == {part.label for part in a.drawing.parts}  # the first run: every chunk
    counting.parts.clear()
    apply(a, base)
    assert not counting.parts  # nothing changed: every chunk from the cache
    f = a.features[0]
    same_key = [x for x in a.features if x.key == f.key]  # identical parts share keys: an override reaches every copy
    own_parts = {x.part for x in same_key}
    mate_parts = {m.part for m in a.features for x in same_key if m.id in x.mates}
    assert f.mates and not own_parts & mate_parts
    assert len(own_parts | mate_parts) < len(a.drawing.parts)
    edited = Project.model_validate(
        {**base.model_dump(by_alias=True), "features": [{"key": f.key, "depth_anchor": "keep_inside"}]}
    )
    counting.parts.clear()
    apply(a, edited)
    assert set(counting.parts) == own_parts  # its own part only: the edit does not reach the mate
    assert all(n == 1 for n in counting.parts.values())
    off = Project.model_validate({**base.model_dump(by_alias=True), "features": [{"key": f.key, "enabled": False}]})
    counting.parts.clear()
    apply(a, off)
    assert set(counting.parts) == own_parts | mate_parts  # switched off, its mates stay as drawn too
    thicker = base.model_copy(deep=True)
    thicker.groups = [g.model_copy(update={"target": 4.2}) for g in base.groups]
    counting.parts.clear()
    apply(a, thicker)
    assert set(counting.parts) == {part.label for part in a.drawing.parts}


def test_the_stage_cache_re_runs_only_the_stages_whose_inputs_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    from slotfit.cache import SessionCache

    calls: Counter[str] = Counter()
    real_read, real_repair, real_detect = pipeline.read_file, pipeline.repair, pipeline.detect  # type: ignore[attr-defined]

    def counted(name: str, fn: object) -> object:
        def wrapper(*args: object, **kwargs: object) -> object:
            calls[name] += 1
            return fn(*args, **kwargs)  # type: ignore[operator]

        return wrapper

    monkeypatch.setattr(pipeline, "read_file", counted("read", real_read))
    monkeypatch.setattr(pipeline, "repair", counted("repair", real_repair))
    monkeypatch.setattr(pipeline, "detect", counted("detect", real_detect))
    data = write(design(800, 200), "dxf", PRESETS["simple"])
    cache = SessionCache()
    first = analyse(data, "d.dxf", Project(), cache)
    assert calls == Counter(read=1, repair=1, detect=1)
    again = analyse(data, "d.dxf", Project(), cache)
    assert calls == Counter(read=1, repair=1, detect=1)  # nothing changed
    assert [f.key for f in again.features] == [f.key for f in first.features]
    again.features[0].enabled = False  # a caller's edits never reach the cache
    assert analyse(data, "d.dxf", Project(), cache).features[0].enabled
    analyse(data, "d.dxf", Project(tolerances={"cluster_bandwidth": 0.2}), cache)
    assert calls == Counter(read=1, repair=1, detect=2)  # a detection tolerance: detect only
    analyse(data, "d.dxf", Project(tolerances={"quality": "rough"}), cache)
    assert calls == Counter(read=1, repair=2, detect=3)  # quality changes tolerances: repair and what follows
    analyse(data, "d.dxf", Project.model_validate({"import": {"page": 2}}), cache)
    assert calls == Counter(read=2, repair=3, detect=4)
