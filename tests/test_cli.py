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
from advisory_runbook.runbook import claude as claude_module
from advisory_runbook.runbook import markdown as markdown_module
from advisory_runbook.runbook import update as update_module
from advisory_runbook.runbook.claude import ClaudeError
from advisory_runbook.runbook.pipeline import (
    EXIT_BAD_INPUT,
    EXIT_EVENT_FAILED,
    RunbookResult,
    default_components,
)
from tests.factories import advisory, release, success
from tests.fakes import FakeRegistry, NoNetwork
from tests.runbook_helpers import (
    TEXT_A,
    TEXT_B,
    FakeClaude,
    components,
    fails,
    good_answer,
    release_event,
    report_of,
    update_event,
)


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


# ---------------------------------------------------------------------------
# runbook
# ---------------------------------------------------------------------------

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"


def _write_report(path: Path, *events: object) -> Path:
    report = report_of(*events)  # type: ignore[arg-type]
    path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def _two_events() -> tuple[object, ...]:
    return (
        release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4"),
        release_event(advisory(CVE_B, text=TEXT_B), version="1.2.5"),
    )


def _runbook(argv: list[str], fake: FakeClaude | None = None) -> int:
    return main(["runbook", *argv], components=components(fake or FakeClaude()))


def test_runbook_builds_the_markdown_and_prints_the_result(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events())
    out = tmp_path / "out"
    rc = _runbook(["--report", str(report), "--out-dir", str(out)])
    assert rc == 0
    result = RunbookResult.model_validate_json(capsys.readouterr().out)
    assert [r.status for r in result.results] == ["success", "success"]
    assert sorted(p.name for p in out.iterdir()) == ["nginx-1.2.4.md", "nginx-1.2.5.md"]
    assert result.exit_code == 0


def test_runbook_writes_the_result_to_a_file_when_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events())
    where = tmp_path / "deep" / "result.json"
    rc = _runbook(["--report", str(report), "--out-dir", str(tmp_path / "out"), "-o", str(where)])
    assert rc == 0
    assert capsys.readouterr().out == ""
    assert RunbookResult.model_validate_json(where.read_text(encoding="utf-8")).exit_code == 0


def test_runbook_exits_4_when_an_event_failed_but_writes_the_others(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events())
    fake = FakeClaude([fails(ClaudeError("timed out after 900 s")), good_answer])
    out = tmp_path / "out"
    rc = _runbook(["--report", str(report), "--out-dir", str(out)], fake)
    assert rc == EXIT_EVENT_FAILED == 4
    captured = capsys.readouterr()
    result = RunbookResult.model_validate_json(captured.out)
    assert [r.status for r in result.results] == ["failed", "success"]
    assert result.exit_code == 4
    assert sorted(p.name for p in out.iterdir()) == ["nginx-1.2.5.md"]
    assert "nginx 1.2.4 FAILED (claude): timed out after 900 s" in captured.err


def test_runbook_passes_the_language_the_timeout_and_the_record_dir(tmp_path: Path) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events()[:1])
    fake = FakeClaude()
    records = tmp_path / "rec"
    rc = _runbook(
        [
            "--report",
            str(report),
            "--out-dir",
            str(tmp_path / "out"),
            "--lang",
            "en",
            "--timeout",
            "42.5",
            "--record-dir",
            str(records),
        ],
        fake,
    )
    assert rc == 0
    (call,) = fake.calls
    assert call["input"]["language"] == "en"
    assert call["config"].timeout_seconds == 42.5
    assert call["record_dir"] == records
    text = (tmp_path / "out" / "nginx-1.2.4.md").read_text(encoding="utf-8")
    assert "## 0. Overview" in text


def test_runbook_defaults_to_japanese_and_the_skills_own_time_limit(tmp_path: Path) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events()[:1])
    fake = FakeClaude()
    assert _runbook(["--report", str(report), "--out-dir", str(tmp_path / "out")], fake) == 0
    (call,) = fake.calls
    assert call["input"]["language"] == "ja"
    assert call["config"].timeout_seconds == claude_module.DEFAULT_TIMEOUT_SECONDS


def test_runbook_makes_a_short_note_for_an_update_without_the_skill(tmp_path: Path) -> None:
    report = _write_report(tmp_path / "report.json", update_event())
    fake = FakeClaude()
    out = tmp_path / "out"
    assert _runbook(["--report", str(report), "--out-dir", str(out)], fake) == 0
    assert fake.calls == []
    assert [p.name for p in out.iterdir()] == [f"nginx-{CVE_A}-update.md"]


def test_runbook_does_not_touch_the_state_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    state = tmp_path / "state" / "state.json"
    state.parent.mkdir()
    state.write_text('{"schema_version": 1, "keep": "me"}', encoding="utf-8")
    before = (
        state.read_bytes(),
        state.stat().st_mtime_ns,
        sorted(p.name for p in state.parent.iterdir()),
    )
    report = _write_report(tmp_path / "report.json", *_two_events())
    assert _runbook(["--report", str(report), "--out-dir", str(tmp_path / "out")]) == 0
    after = (
        state.read_bytes(),
        state.stat().st_mtime_ns,
        sorted(p.name for p in state.parent.iterdir()),
    )
    assert after == before


def test_runbook_without_state_argument_creates_no_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    report = _write_report(tmp_path / "report.json", *_two_events())
    assert _runbook(["--report", str(report), "--out-dir", str(tmp_path / "out")]) == 0
    assert not (tmp_path / "state").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out", "report.json"]


def test_runbook_reads_what_check_wrote(tmp_path: Path) -> None:
    """The report of a real ``check`` run is the input; nothing is converted in between."""
    reg = _registry()
    state = tmp_path / "state.json"
    assert _run(["check", "--state", str(state), "-o", str(tmp_path / "first.json")], reg) == 0
    out = tmp_path / "second.json"
    assert _run(["check", "--state", str(state), "-o", str(out)], _registry(with_second=True)) == 0
    rc = _runbook(["--report", str(out), "--out-dir", str(tmp_path / "out")])
    assert rc == 0
    assert len(list((tmp_path / "out").iterdir())) == 4  # one new release per product


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        "{}",
        '{"schema_version": 2}',
        '{"mode": "check"}',
    ],
)
def test_runbook_exits_5_for_a_report_it_cannot_read_and_builds_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    report = tmp_path / "report.json"
    report.write_text(content, encoding="utf-8")
    out = tmp_path / "out"
    rc = _runbook(["--report", str(report), "--out-dir", str(out)])
    assert rc == EXIT_BAD_INPUT == 5
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cannot use the report" in captured.err
    assert not out.exists()


def test_runbook_exits_5_for_a_report_with_an_unknown_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_report(tmp_path / "report.json", *_two_events())
    data = json.loads(path.read_text(encoding="utf-8"))
    data["surprise"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    assert _runbook(["--report", str(path), "--out-dir", str(tmp_path / "out")]) == 5
    assert "cannot use the report" in capsys.readouterr().err


def test_runbook_exits_5_for_a_missing_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = _runbook(["--report", str(tmp_path / "nope.json"), "--out-dir", str(tmp_path / "out")])
    assert rc == 5
    assert "cannot use the report" in capsys.readouterr().err


def test_runbook_exits_5_when_the_rule_files_cannot_be_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write_report(tmp_path / "report.json", *_two_events())
    empty_plugin = tmp_path / "plugin"
    empty_plugin.mkdir()
    rc = _runbook(
        [
            "--report",
            str(report),
            "--out-dir",
            str(tmp_path / "out"),
            "--plugin-dir",
            str(empty_plugin),
        ]
    )
    assert rc == 5
    assert "rule files" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    "argv",
    [
        ["runbook"],
        ["runbook", "--report", "r.json"],
        ["runbook", "--out-dir", "out"],
        ["runbook", "--report", "r.json", "--out-dir", "out", "--lang", "fr"],
        ["runbook", "--report", "r.json", "--out-dir", "out", "--timeout", "0"],
        ["runbook", "--report", "r.json", "--out-dir", "out", "--timeout", "-3"],
        ["runbook", "--report", "r.json", "--out-dir", "out", "--timeout", "soon"],
    ],
)
def test_runbook_usage_errors_exit_64(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(argv, components=components())
    assert exc.value.code == EXIT_USAGE


def test_the_default_components_are_the_real_ones() -> None:
    comp = default_components()
    assert comp.run_claude is claude_module.run_claude
    assert comp.render is markdown_module.build_runbook
    assert comp.render_update is update_module.build_update


def test_the_real_skill_component_fails_cleanly_when_claude_is_not_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real wiring, with ``claude`` not on the ``PATH``: a failure of the event, no crash.

    Nothing is started: the program is looked up first and the lookup finds nothing.
    """
    empty = tmp_path / "bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path))
    report = _write_report(tmp_path / "report.json", *_two_events())
    out = tmp_path / "out"
    rc = main(["runbook", "--report", str(report), "--out-dir", str(out)])
    assert rc == EXIT_EVENT_FAILED
    result = RunbookResult.model_validate_json(capsys.readouterr().out)
    assert [(r.status, r.stage) for r in result.results] == [("failed", "claude")] * 2
    assert all("not found" in (r.reason or "") for r in result.results)
    assert not out.exists() or not list(out.iterdir())


def test_the_runbook_command_is_in_the_help() -> None:
    import subprocess
    import sys

    helped = subprocess.run(
        [sys.executable, "-m", "advisory_runbook", "runbook", "--help"],
        capture_output=True,
        text=True,
    )
    assert helped.returncode == 0
    for option in ("--report", "--out-dir", "--lang", "--timeout", "--record-dir"):
        assert option in helped.stdout
