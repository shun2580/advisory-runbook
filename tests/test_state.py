"""The state file: round trip, stable text, atomic save, strict loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from advisory_runbook.detect import detect
from advisory_runbook.models import Product
from advisory_runbook.state import (
    State,
    StateError,
    dump_state,
    empty_state,
    load_state,
    parse_state,
    save_state,
)
from tests.factories import NOW, TODAY, advisory, release, success


def _state() -> State:
    a = advisory()
    r = release("1.2.4", advisories=(a,))
    det = detect(None, success(releases=(r,), advisories=(a,)), now=NOW, today=TODAY)
    return State(products={Product.NGINX: det.state})


def test_round_trip_through_text() -> None:
    s = _state()
    assert parse_state(dump_state(s)) == s


def test_missing_file_is_the_empty_state(tmp_path: Path) -> None:
    assert load_state(tmp_path / "none.json") == empty_state()


def test_save_then_load_and_no_rewrite_when_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "state.json"
    s = _state()
    assert save_state(path, s) is True
    assert load_state(path) == s
    mtime = path.stat().st_mtime_ns
    assert save_state(path, s) is False
    assert path.stat().st_mtime_ns == mtime
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]  # no temp files left


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        "[]",
        '{"schema_version": 1}',
        '{"schema_version": 2, "products": {}}',
        '{"schema_version": 1, "products": {"mysql": {}}}',
        '{"schema_version": 1, "products": {}, "extra": 1}',
    ],
)
def test_invalid_state_is_refused_not_repaired(tmp_path: Path, text: str) -> None:
    path = tmp_path / "state.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(StateError):
        load_state(path)
    assert path.read_text(encoding="utf-8") == text


def test_state_does_not_store_the_advisory_text() -> None:
    a = advisory(text="SECRET-LOOKING-BODY-TEXT")
    r = release("1.2.4", advisories=(a,))
    det = detect(None, success(releases=(r,), advisories=(a,)), now=NOW, today=TODAY)
    assert "SECRET-LOOKING-BODY-TEXT" not in dump_state(State(products={Product.NGINX: det.state}))
