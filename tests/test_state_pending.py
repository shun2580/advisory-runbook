"""``check --no-write-state --pending-state``: the updated record goes to a side file.

The real record is left alone, except on the tool's very first run (then it is written, so the
first run does not repeat for ever).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisory_runbook.cli import main
from advisory_runbook.errors import FetchError
from advisory_runbook.events import EXIT_OK, EXIT_PRODUCT_FAILED, EXIT_USAGE, NewRelease, Report
from advisory_runbook.models import Product
from advisory_runbook.run import ALL_PRODUCTS, run_check
from advisory_runbook.state import State, load_state
from tests.factories import NOW, TODAY, advisory, release, success
from tests.fakes import FakeRegistry, NoNetwork

LATER = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def _serve(reg: FakeRegistry, *, second: bool = False) -> None:
    for p in ALL_PRODUCTS:
        a = advisory(f"CVE-2026-1{len(p.value)}0001", product=p, fixed=("1.2.4",))
        advs = [a]
        rels = [release("1.2.4", product=p, advisories=(a,))]
        if second:
            b = advisory(f"CVE-2026-1{len(p.value)}0002", product=p, fixed=("1.2.5",))
            advs.append(b)
            rels.append(release("1.2.5", product=p, advisories=(b,)))
        reg.serve(p, success(p, releases=tuple(rels), advisories=tuple(advs)))


def _check(reg: FakeRegistry, state: Path, pending: Path | None, now: datetime = NOW) -> Report:
    return run_check(
        ALL_PRODUCTS,
        client=NoNetwork(),
        state_path=state,
        now=now,
        today=TODAY,
        registry=reg,
        write_state=False,
        pending_state_path=pending,
    )


def test_first_run_writes_the_record_itself_with_no_events(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg)
    report = _check(reg, state, pending)
    assert report.events == ()
    assert report.state_written
    assert all(o.initialized for o in report.products.values())
    assert {p.value for p in load_state(state).products} == {"nginx", "apache", "php", "node"}
    assert load_state(state).initialized_at == NOW
    # the side file is the same record (so a later commit has something to read)
    assert pending.read_text(encoding="utf-8") == state.read_text(encoding="utf-8")


def test_second_run_is_not_a_first_run(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg)
    _check(reg, state, pending)
    before = state.read_text(encoding="utf-8")

    again = _check(reg, state, pending, LATER)
    assert again.events == ()
    assert not again.state_written
    assert not any(o.initialized for o in again.products.values())
    assert state.read_text(encoding="utf-8") == before  # untouched, as it is not the first run

    # a new release is a real event now (a repeated first run would swallow it)
    _serve(reg, second=True)
    third = _check(reg, state, pending, LATER)
    assert [e.kind for e in third.events] == ["new_release"] * 4
    assert not third.state_written
    assert state.read_text(encoding="utf-8") == before


def test_first_run_where_every_product_fails_still_ends_the_first_run(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    for p in ALL_PRODUCTS:
        reg.serve(p, FetchError("down"))
    report = _check(reg, state, pending)
    assert report.exit_code == EXIT_PRODUCT_FAILED
    saved = load_state(state)
    assert saved.initialized_at == NOW
    assert saved.products == {}
    assert load_state(pending) == saved

    _serve(reg)  # they come back later: read against that first run, not as a new first run
    later = _check(reg, state, pending, LATER)
    assert all(o.initialized for o in later.products.values())
    assert not later.state_written  # not the first run: only the side file is written
    assert load_state(state) == saved
    assert set(load_state(pending).products) == set(ALL_PRODUCTS)


def test_the_real_record_is_not_touched_after_the_first_run(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg)
    _check(reg, state, pending)
    before = state.read_bytes()
    mtime = state.stat().st_mtime_ns

    _serve(reg, second=True)
    reg.serve(Product.NODE, FetchError("down"))
    report = _check(reg, state, pending, LATER)
    assert report.exit_code == EXIT_PRODUCT_FAILED
    assert state.read_bytes() == before
    assert state.stat().st_mtime_ns == mtime
    # the side file holds the whole updated record: the new release is in it, and the product
    # that failed is as the real record has it
    new = load_state(pending)
    old = load_state(state)
    assert "1.2.5" in new.products[Product.NGINX].releases
    assert "1.2.5" not in old.products[Product.NGINX].releases
    assert new.products[Product.NODE] == old.products[Product.NODE]
    assert new.initialized_at == old.initialized_at


def test_the_side_file_has_the_form_of_the_record(tmp_path: Path) -> None:
    state, pending = tmp_path / "state.json", tmp_path / "pending.json"
    reg = FakeRegistry()
    _serve(reg)
    _check(reg, state, pending)
    _serve(reg, second=True)
    _check(reg, state, pending, LATER)
    data = json.loads(pending.read_text(encoding="utf-8"))
    assert isinstance(State.model_validate_json(pending.read_text(encoding="utf-8")), State)
    assert data["schema_version"] == 1
    assert pending.read_text(encoding="utf-8").endswith("\n")


def test_without_a_side_file_nothing_is_written_even_on_the_first_run(tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    reg = FakeRegistry()
    _serve(reg)
    report = _check(reg, state, None)
    assert not report.state_written
    assert not state.exists()


def test_write_state_and_the_side_file_do_not_go_together(tmp_path: Path) -> None:
    reg = FakeRegistry()
    _serve(reg)
    with pytest.raises(ValueError, match="pending_state_path"):
        run_check(
            ALL_PRODUCTS,
            client=NoNetwork(),
            state_path=tmp_path / "s.json",
            now=NOW,
            today=TODAY,
            registry=reg,
            write_state=True,
            pending_state_path=tmp_path / "p.json",
        )


# --- the command line ----------------------------------------------------------------------


def test_command_line_writes_the_side_file_and_the_report(tmp_path: Path) -> None:
    state, pending, out = tmp_path / "state.json", tmp_path / "pending.json", tmp_path / "r.json"
    reg = FakeRegistry()
    _serve(reg)
    argv = [
        "check",
        "--state",
        str(state),
        "--no-write-state",
        "--pending-state",
        str(pending),
        "-o",
        str(out),
    ]
    assert main(argv, client=NoNetwork(), registry=reg) == EXIT_OK  # first run
    assert state.exists() and pending.exists()
    first_state = state.read_bytes()

    _serve(reg, second=True)
    assert main(argv, client=NoNetwork(), registry=reg) == EXIT_OK
    report = Report.model_validate_json(out.read_text(encoding="utf-8"))
    assert len(report.events) == 4 and all(isinstance(e, NewRelease) for e in report.events)
    assert state.read_bytes() == first_state
    assert "1.2.5" in load_state(pending).products[Product.PHP].releases


def test_command_line_needs_no_write_state_with_the_side_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = [
        "check",
        "--state",
        str(tmp_path / "s.json"),
        "--pending-state",
        str(tmp_path / "p.json"),
    ]
    with pytest.raises(SystemExit) as stop:
        main(argv, client=NoNetwork(), registry=FakeRegistry())
    assert stop.value.code == EXIT_USAGE
    assert "--no-write-state" in capsys.readouterr().err


def test_command_line_refuses_the_state_file_as_the_side_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    same = tmp_path / "s.json"
    argv = ["check", "--state", str(same), "--no-write-state", "--pending-state", str(same)]
    with pytest.raises(SystemExit) as stop:
        main(argv, client=NoNetwork(), registry=FakeRegistry())
    assert stop.value.code == EXIT_USAGE
    assert "must not be the state file" in capsys.readouterr().err
    assert not same.exists()
