"""The shipped samples are what ``tests/make_samples.py`` writes (re-run it when the templates change)."""

from __future__ import annotations

from tests.make_samples import SAMPLES, sample_bytes


def test_samples_are_current() -> None:
    for name, data in sample_bytes().items():
        assert (SAMPLES / name).read_bytes() == data, f"{name} is stale: run uv run python tests/make_samples.py"
