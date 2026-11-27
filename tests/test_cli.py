"""The command line, end to end with fake sources (no network)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from advisory_runbook.cli import main
from advisory_runbook.errors import FetchError
from advisory_runbook.events import (
    EXIT_OK,
    EXIT_PRODUCT_FAILED,
    EXIT_STATE_ERROR,
    EXIT_USAGE,
    Report,
)
from advisory_runbook.models import Product
from tests.factories import advisory, release, success
from tests.fakes import FakeRegistry, NoNetwork


def _registry(*, with_second: bool = False) -> FakeRegistry:
    reg = FakeRegistry()
    for p in Product:
        a = advisory(f"CVE-2026-1{len(p.value)}0001", product=p, fixed=("1.2.4",))
        advs = [a]
        rels = [release("1.2.4", product=p, advisories=(a,))]
        if with_second:
            b = advisory(f"CVE-2026-1{len(p.value)}0002", product=p, fixed=("1.2.5",))
            advs.append(b)
            rels.append(release("1.2.5", product=p, advisories=(b,)))
        reg.serve(p, success(p, releases=tuple(rels), advisories=tuple(advs)))
    return reg


def _run(argv: list[str], reg: FakeRegistry) -> int:
    return main(argv, client=NoNetwork(), registry=reg)


def test_check_writes_report_and_state_then_reports_the_new_one(tmp_path: Path) -> None:
    state = tmp_path / "state" / "state.json"
    out1 = tmp_path / "out1.json"
    rc = _run(["check", "--state", str(state), "-o", str(out1)], _registry())
    assert rc == EXIT_OK
    r1 = Report.model_validate_json(out1.read_text(encoding="utf-8"))
    assert r1.events == ()
    assert r1.exit_code == 0
    assert state.exists()

    out2 = tmp_path / "out2.json"
    rc = _run(["check", "--state", str(state), "-o", str(out2)], _registry(with_second=True))
    assert rc == EXIT_OK
    data = json.loads(out2.read_text(encoding="utf-8"))
    assert len(data["events"]) == 4  # one new release per product
    assert {e["kind"] for e in data["events"]} == {"new_release"}
    assert [e["product"] for e in data["events"]] == ["nginx", "apache", "php", "node"]


def test_check_with_a_failed_product_exits_2_and_still_reports(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reg = _registry()
    reg.serve(Product.APACHE, FetchError("https://example.invalid/: timed out"))
    out = tmp_path / "out.json"
    rc = _run(["check", "--state", str(tmp_path / "s.json"), "-o", str(out)], reg)
    assert rc == EXIT_PRODUCT_FAILED
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["exit_code"] == 2
    assert data["products"]["apache"]["status"] == "failed"
    assert data["products"]["nginx"]["status"] == "ok"
    assert "apache FAILED (fetch)" in capsys.readouterr().err


def test_product_option_limits_the_run(tmp_path: Path) -> None:
    reg = _registry()
    out = tmp_path / "out.json"
    rc = _run(["check", "-p", "php", "--state", str(tmp_path / "s.json"), "-o", str(out)], reg)
    assert rc == EXIT_OK
    assert list(json.loads(out.read_text(encoding="utf-8"))["products"]) == ["php"]
    assert reg.sources[Product.NGINX].calls == 0


def test_report_goes_to_stdout_by_default(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _run(["check", "-p", "php", "--state", str(tmp_path / "s.json")], _registry())
    assert rc == EXIT_OK
    assert json.loads(capsys.readouterr().out)["mode"] == "check"


def test_invalid_state_exits_3_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    state = tmp_path / "s.json"
    state.write_text('{"schema_version": 2, "products": {}}', encoding="utf-8")
    rc = _run(["check", "--state", str(state)], _registry())
    assert rc == EXIT_STATE_ERROR
    assert capsys.readouterr().out == ""
    assert state.read_text(encoding="utf-8") == '{"schema_version": 2, "products": {}}'


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["bogus"],
        ["check", "--product", "mysql"],
        ["release", "--product", "php"],
        ["check", "--today", "yesterday"],
    ],
)
def test_usage_errors_exit_64(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv, client=NoNetwork(), registry=_registry())
    assert exc.value.code == EXIT_USAGE


def test_manual_release_command(tmp_path: Path) -> None:
    out = tmp_path / "out.json"
    rc = _run(["release", "-p", "php", "-v", "1.2.4", "-o", str(out)], _registry())
    assert rc == EXIT_OK
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["mode"] == "release"
    assert data["events"][0]["release"]["version"] == "1.2.4"
    assert data["state_written"] is False


def test_manual_release_not_found_exits_2(tmp_path: Path) -> None:
    rc = _run(["release", "-p", "php", "-v", "9.9.9", "-o", str(tmp_path / "o.json")], _registry())
    assert rc == EXIT_PRODUCT_FAILED


def test_module_entry_point_runs() -> None:
    import subprocess
    import sys

    helped = subprocess.run(
        [sys.executable, "-m", "advisory_runbook", "--help"], capture_output=True, text=True
    )
    assert helped.returncode == 0
    assert "check" in helped.stdout
    bad = subprocess.run(
        [sys.executable, "-m", "advisory_runbook", "nonsense"], capture_output=True, text=True
    )
    assert bad.returncode == EXIT_USAGE
