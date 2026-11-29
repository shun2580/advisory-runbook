"""The runner (``tools/variance_run.py``): it must run a fixed number of times and no more.

The full runs go through ``python -m advisory_runbook runbook`` as real processes with a fake
``claude`` first on ``PATH`` (the same fake as the end-to-end tests): no real Claude Code is
started and nothing uses the network. The checks of the limits and of the fixed inputs use a
stand-in for the single run, so that they are quick.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from tools import variance, variance_run
from tools.variance_run import MAX_RUNS, RUNS_PER_INPUT, Job, VarianceError

from advisory_runbook.events import Report
from advisory_runbook.models import Product
from tests.fake_claude import FakeClaude, install, mutations
from tests.test_e2e_fake_claude import APACHE, NGINX, PHP, PRODUCTS, key, make_report


def write_report(folder: Path, report: Report, name: str) -> Path:
    path = folder / f"{name}.json"
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return path


@pytest.fixture
def reports(tmp_path: Path) -> list[Path]:
    folder = tmp_path / "reports"
    folder.mkdir()
    return [write_report(folder, make_report(spec), spec[0].value) for spec in PRODUCTS]


def use_fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> FakeClaude:
    fake = install(tmp_path / "bin", **kwargs)  # type: ignore[arg-type]
    monkeypatch.setenv("PATH", f"{fake.bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    return fake


# ---------------------------------------------------------------------------
# the plan
# ---------------------------------------------------------------------------


def test_the_limits_are_the_ones_of_the_plan() -> None:
    assert (MAX_RUNS, RUNS_PER_INPUT) == (12, 3)


def test_four_reports_make_twelve_runs_in_rounds(reports: list[Path]) -> None:
    jobs = variance_run.plan_jobs(reports)
    assert len(jobs) == 12
    assert [j.run for j in jobs] == [1] * 4 + [2] * 4 + [3] * 4
    assert [j.folder_name for j in jobs[:4]] == [
        f"{spec[0].value}-{spec[1]}-r1" for spec in PRODUCTS
    ]
    assert all(variance.RUN_DIR_RE.match(j.folder_name) for j in jobs)


def test_a_plan_of_more_than_twelve_runs_is_refused_before_anything_is_made(
    tmp_path: Path, reports: list[Path]
) -> None:
    extra = write_report(tmp_path, make_report(NGINX), "nginx-again")
    out_root = tmp_path / "variance-x"
    with pytest.raises(VarianceError, match="15 runs; at most 12"):
        variance_run.run_variance(out_root, [*reports, extra])
    assert not out_root.exists()


def test_no_report_and_the_same_release_twice_are_refused(
    tmp_path: Path, reports: list[Path]
) -> None:
    with pytest.raises(VarianceError, match="no report"):
        variance_run.plan_jobs([])
    twin = write_report(tmp_path, make_report(NGINX), "twin")
    with pytest.raises(VarianceError, match="given twice"):
        variance_run.plan_jobs([reports[0], twin])


def test_a_report_must_hold_one_release_event(tmp_path: Path) -> None:
    two = make_report(NGINX, APACHE)
    with pytest.raises(VarianceError, match="one release event"):
        variance_run.plan_jobs([write_report(tmp_path, two, "two")])
    broken = tmp_path / "broken.json"
    broken.write_text("{}", encoding="utf-8")
    with pytest.raises(VarianceError, match="cannot use the report"):
        variance_run.plan_jobs([broken])


def test_plan_only_starts_nothing_and_makes_nothing(
    tmp_path: Path, reports: list[Path], capsys: pytest.CaptureFixture[str]
) -> None:
    out_root = tmp_path / "variance-x"
    args = ["--out-root", str(out_root), "--plan-only"]
    for path in reports:
        args += ["--report", str(path)]
    assert variance_run.main(args) == 0
    out = capsys.readouterr().out
    assert "nginx-1.30.8-r1: planned" in out and "runs: 12 of at most 12" in out
    assert not out_root.exists()


# ---------------------------------------------------------------------------
# the runs, with the fake claude
# ---------------------------------------------------------------------------


def test_twelve_runs_are_made_and_a_thirteenth_cannot_be(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path]
) -> None:
    fake = use_fake(tmp_path, monkeypatch)
    out_root = tmp_path / "variance-x"
    done = variance_run.run_variance(out_root, reports)
    assert len(done) == 12 and all(code == 0 for _, code in done)
    assert len(fake.calls()) == 12
    folders = sorted(p.name for p in out_root.iterdir() if p.is_dir())
    assert len(folders) == 12
    for name in folders:
        run = out_root / name
        assert (run / "result.json").is_file() and (run / "time.json").is_file()
        assert (run / "stderr.txt").is_file() and (run / "stdout.txt").is_file()
        assert len(list((run / "record").glob("*.json"))) == 1
        assert len(list((run / "out").glob("*.md"))) == 1
        facts = json.loads((run / "time.json").read_text(encoding="utf-8"))
        assert facts["exit_code"] == 0 and facts["wall_seconds"] >= 0

    # asking again runs nothing: every folder is there, and none is run a second time
    assert variance_run.run_variance(out_root, reports) == []
    assert len(fake.calls()) == 12
    # a different release does not fit under the limit: refused before any call
    other = write_report(tmp_path, make_report((Product.NGINX, "1.30.3")), "other")
    with pytest.raises(VarianceError, match="12 runs are recorded already"):
        variance_run.run_variance(out_root, [other])
    assert len(fake.calls()) == 12

    # the counting tool reads all twelve as they are
    runs = variance.read_runs(out_root, None)
    assert len(runs) == 12 and all(r.status == "success" for r in runs)
    assert sorted({r.run for r in runs}) == [1, 2, 3]
    assert all(r.wall_seconds is not None and r.duration_seconds is not None for r in runs)
    assert all(r.cves for r in runs)


def test_a_failed_run_is_kept_as_it_is_and_the_next_one_is_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path]
) -> None:
    fake = use_fake(
        tmp_path,
        monkeypatch,
        cases={key(NGINX): mutations({"op": "drop_cve", "index": 0})},
    )
    out_root = tmp_path / "variance-x"
    done = variance_run.run_variance(out_root, reports)
    assert len(done) == 12  # nothing was retried, nothing stopped the others
    assert len(fake.calls()) == 12
    runs = variance.read_runs(out_root, None)
    nginx = [r for r in runs if r.product == "nginx"]
    assert [r.status for r in nginx] == ["failed"] * 3
    assert all(r.stage == "validate" and r.failed_checks for r in nginx)
    assert all(r.status == "success" for r in runs if r.product != "nginx")
    assert [code for job, code in done if job.product == "nginx"] == [4, 4, 4]


def test_a_folder_that_exists_is_skipped_and_never_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path]
) -> None:
    fake = use_fake(tmp_path, monkeypatch)
    out_root = tmp_path / "variance-x"
    (out_root / "nginx-1.30.8-r1").mkdir(parents=True)  # a run that was started before
    done = variance_run.run_variance(out_root, reports[:1])
    assert [job.run for job, _ in done] == [2, 3]
    assert len(fake.calls()) == 2
    assert not (out_root / "nginx-1.30.8-r1" / "result.json").exists()


def test_the_runs_use_the_same_arguments_each_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path]
) -> None:
    fake = use_fake(tmp_path, monkeypatch)
    variance_run.run_variance(tmp_path / "variance-x", reports[:1])
    calls = fake.calls()
    assert len(calls) == 3
    argvs = [c["argv"] for c in calls]
    assert argvs[0] == argvs[1] == argvs[2]


# ---------------------------------------------------------------------------
# what must not change between the runs (a stand-in for the single run)
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "plugin" / "skills").mkdir(parents=True)
    (repo / "plugin" / "skills" / "SKILL.md").write_text("skill text", encoding="utf-8")
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "src" / "pkg" / "code.py").write_text("x = 1\n", encoding="utf-8")
    return repo


def stand_in(monkeypatch: pytest.MonkeyPatch, started: list[str], after_first=None) -> None:  # type: ignore[no-untyped-def]
    def fake_run_job(job: Job, out_root: Path, *, repo: Path = Path()) -> int | None:
        started.append(job.folder_name)
        (out_root / job.folder_name).mkdir(parents=True)
        if after_first is not None and len(started) == 1:
            after_first()
        return 0

    monkeypatch.setattr(variance_run, "run_job", fake_run_job)


def test_a_change_of_the_skill_text_stops_the_runs_after_the_one_that_was_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path], fake_repo: Path
) -> None:
    started: list[str] = []
    skill = fake_repo / "plugin" / "skills" / "SKILL.md"
    stand_in(
        monkeypatch, started, after_first=lambda: skill.write_text("changed", encoding="utf-8")
    )
    out_root = tmp_path / "variance-x"
    with pytest.raises(VarianceError, match=r"changed since the first run.*plugin"):
        variance_run.run_variance(out_root, reports[:1], repo=fake_repo)
    assert started == ["nginx-1.30.8-r1"]  # no second run was started


def test_a_change_of_the_tool_source_or_of_a_report_also_stops_the_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path], fake_repo: Path
) -> None:
    for what in ("source", "report"):
        started: list[str] = []
        code = fake_repo / "src" / "pkg" / "code.py"
        stand_in(
            monkeypatch,
            started,
            after_first=lambda code=code, what=what, report=reports[0]: (
                code.write_text("x = 2\n", encoding="utf-8")
                if what == "source"
                else report.write_text(report.read_text(encoding="utf-8") + " ", encoding="utf-8")
            ),
        )
        out_root = tmp_path / f"variance-{what}"
        with pytest.raises(VarianceError, match=what):
            variance_run.run_variance(out_root, reports[:1], repo=fake_repo)
        assert len(started) == 1
        code.write_text("x = 1\n", encoding="utf-8")
        reports[0].write_text(reports[0].read_text(encoding="utf-8").rstrip(), encoding="utf-8")


def test_a_second_invocation_with_a_changed_skill_text_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reports: list[Path], fake_repo: Path
) -> None:
    started: list[str] = []
    stand_in(monkeypatch, started)
    out_root = tmp_path / "variance-x"
    variance_run.run_variance(out_root, reports[:1], repo=fake_repo)
    assert len(started) == 3
    (fake_repo / "plugin" / "skills" / "SKILL.md").write_text("changed", encoding="utf-8")
    again = [write_report(tmp_path, make_report(APACHE), "apache-b")]
    with pytest.raises(VarianceError, match="changed since the first run"):
        variance_run.run_variance(out_root, again, repo=fake_repo)
    assert len(started) == 3


def test_the_digest_ignores_caches_and_sees_every_other_file(fake_repo: Path) -> None:
    before = variance_run.fixed_inputs([], repo=fake_repo)
    cache = fake_repo / "src" / "pkg" / "__pycache__"
    cache.mkdir()
    (cache / "code.cpython-312.pyc").write_bytes(b"\x00")
    assert variance_run.fixed_inputs([], repo=fake_repo) == before
    (fake_repo / "plugin" / "skills" / "rules.md").write_text("new", encoding="utf-8")
    assert variance_run.fixed_inputs([], repo=fake_repo)["plugin"] != before["plugin"]
    assert variance_run.fixed_inputs([], repo=fake_repo)["source"] == before["source"]


def test_a_refused_plan_is_reported_by_main_with_a_nonzero_code(
    tmp_path: Path, reports: list[Path], capsys: pytest.CaptureFixture[str]
) -> None:
    extra = write_report(tmp_path, make_report(PHP), "php-again")
    args = ["--out-root", str(tmp_path / "v")]
    for path in [*reports, extra]:
        args += ["--report", str(path)]
    assert variance_run.main(args) == 2
    assert "at most 12 are allowed" in capsys.readouterr().err
