"""Hostile files (SPEC §13): refused with their messages, or imported with every removal counted; nothing fetched."""

from __future__ import annotations

import builtins
import io
import os
import socket
from collections.abc import Iterator
from typing import Any

import pytest

from slotfit.importers import IMPORTERS, ImportFailure, ImportOptions, read_file
from tests.fixtures import hostile

OPTS = ImportOptions()


@pytest.fixture
def guard(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Fail any socket connection and any file open while the importer runs.

    The importer registry reads installed entry points once; that happens before the guard is set.
    """
    IMPORTERS.keys()

    def no_net(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a network connection was attempted")

    def no_open(*a: Any, **_k: Any) -> Any:
        raise AssertionError(f"a file open was attempted: {a[:1]}")

    monkeypatch.setattr(socket.socket, "connect", no_net)
    monkeypatch.setattr(socket.socket, "connect_ex", no_net)
    monkeypatch.setattr(socket, "create_connection", no_net)
    monkeypatch.setattr(socket, "getaddrinfo", no_net)
    monkeypatch.setattr(builtins, "open", no_open)
    monkeypatch.setattr(io, "open", no_open)
    monkeypatch.setattr(os, "open", no_open)
    yield


def test_billion_laughs_is_refused(guard: None) -> None:
    with pytest.raises(ImportFailure, match="declares XML entities; save it again as plain SVG"):
        read_file(hostile.BILLION_LAUGHS, "laughs.svg", OPTS)


def test_external_entity_is_refused(guard: None) -> None:
    with pytest.raises(ImportFailure, match="declares XML entities; save it again as plain SVG"):
        read_file(hostile.EXTERNAL_ENTITY, "xxe.svg", OPTS)


def test_svgz_bomb_is_refused() -> None:
    bomb = hostile.svgz_bomb()
    assert len(bomb) < 1024 * 1024
    with pytest.raises(ImportFailure, match="more than 100 MB"):
        read_file(bomb, "bomb.svgz", OPTS)


@pytest.mark.parametrize(
    ("data", "count"),
    [
        (hostile.EXTERNAL_IMAGE, {"external references ignored": 2}),
        (hostile.EXTERNAL_USE, {"external references ignored": 2}),
        (hostile.CSS_URL, {"CSS @import rules removed": 1, "external references ignored": 2}),
        (hostile.SCRIPT, {"scripts removed": 1}),
        (hostile.FOREIGN_OBJECT, {"foreign objects removed": 1}),
        (hostile.EVENT_ATTRIBUTE, {"event attributes removed": 2}),
    ],
    ids=["image", "use", "css", "script", "foreignObject", "event"],
)
def test_hostile_svgs_import_with_removals_counted(guard: None, data: bytes, count: dict[str, int]) -> None:
    raw = read_file(data, "hostile.svg", OPTS)
    assert raw.segments  # the box still imports
    for what, n in count.items():
        assert raw.counts.get(what) == n, (what, raw.counts)
    assert not any(p.kind == "image" for p in raw.passthrough)


def test_dxf_external_reference_is_not_followed(guard: None) -> None:
    data = hostile.dxf_with_xref()
    raw = read_file(data, "xref.dxf", OPTS)
    assert raw.counts["external references ignored"] == 1
    assert len(raw.segments) == 4
