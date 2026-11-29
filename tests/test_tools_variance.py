"""The counting tool (``tools/variance.py``) on made-up run folders.

The folders are written to look like the ones the runner leaves (and, for the older layout, like
the records of the first real runs): the result of the ``runbook`` command, the record of the
``claude -p`` call with its stream, the Markdown. Nothing here starts ``claude``.

What is fixed here: every figure that is counted, how two runs are compared, what a failed run
looks like in the tables, and that a figure that cannot be read is "無し" and never zero.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tools import variance
from tools.variance import ABSENT, RunCount

from advisory_runbook.models import Product
from advisory_runbook.runbook.rules import RuleSet, load_rules
from tests.runbook_helpers import RULES_DIR

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"


@pytest.fixture(scope="module")
def rules() -> RuleSet:
    return load_rules(RULES_DIR)


@pytest.fixture(scope="module")
def known_command(rules: RuleSet) -> str:
    return sorted(rules.known_commands(Product.NGINX))[0]


# ---------------------------------------------------------------------------
# the made-up records
# ---------------------------------------------------------------------------


def entry(
    cve_id: str = CVE_A,
    *,
    quotes: tuple[str, ...] = ("a quoted sentence",),
    needs_review: Any = False,
    codebase: int = 2,
    runtime: int = 1,
    commands: tuple[str, ...] = ("nginx -v",),
    verdicts: tuple[str, ...] = ("not_applicable", "applicable", "needs_review"),
) -> dict[str, Any]:
    return {
        "cve_id": cve_id,
        "conditions": [{"quote": q, "summary": "s"} for q in quotes],
        "needs_review": needs_review,
        "review_reason": "because" if needs_review is True else None,
        "check_items": {
            "codebase": [f"c{i}" for i in range(codebase)],
            "runtime": [f"r{i}" for i in range(runtime)],
        },
        "commands": [{"command": c, "purpose": "p", "where": "runtime"} for c in commands],
        "criteria": [{"condition": "x", "verdict": v} for v in verdicts],
        "evidence_urls": ["https://example.com/advisory"],
    }


def stream_of(answer: dict[str, Any] | None, *, extra: str = "") -> str:
    """A stream like the real one: an init message, some turns and the result message."""
    lines = [json.dumps({"type": "system", "subtype": "init"}), json.dumps({"type": "assistant"})]
    if answer is not None:
        result: dict[str, Any] = {
            "type": "result",
            "subtype": "success",
            "structured_output": answer,
        }
    else:
        result = {"type": "result", "subtype": "error_during_execution"}
    lines.append(json.dumps(result))
    return "\n".join(lines) + "\n" + extra


def write_run(
    root: Path,
    product: str = "nginx",
    version: str = "1.30.3",
    run: int = 1,
    *,
    answer: dict[str, Any] | None = None,
    entries: tuple[dict[str, Any], ...] | None = None,
    status: str = "success",
    stage: str | None = None,
    reason: str | None = None,
    duration: float | None = 30.0,
    wall: float | None = 31.0,
    timed_out: bool = False,
    claude_failure: str | None = None,
    unverified_in_result: int | None = None,
    with_record: bool = True,
    with_result: bool = True,
) -> Path:
    """Write one run folder in the layout of the runner (see ``docs/variance.md``)."""
    folder = root / f"{product}-{version}-r{run}"
    folder.mkdir(parents=True)
    if answer is None and entries is not None:
        answer = {"cves": list(entries)}
    if with_result:
        event: dict[str, Any] = {
            "index": 0,
            "kind": "new_release",
            "product": product,
            "event_key": f"{product}:release:{version}",
            "subject": version,
            "status": status,
            "markdown_path": f"{folder}/out/x.md" if status == "success" else None,
            "stage": stage,
            "reason": reason,
            "claude_called": True,
            "skipped": [],
            "needs_review": False,
            "unverified_commands": unverified_in_result if unverified_in_result is not None else 0,
        }
        document = {
            "schema_version": 1,
            "lang": "ja",
            "exit_code": 0 if status == "success" else 4,
            "results": [event],
        }
        (folder / "result.json").write_text(json.dumps(document), encoding="utf-8")
    if with_record:
        record = folder / "record"
        record.mkdir()
        stem = f"{product}-{version}"
        facts = {
            "started_at": "2026-11-30T10:00:00+09:00",
            "claude_version": "2.1.332 (Claude Code)",
            "exit_code": None if timed_out else 0,
            "timed_out": timed_out,
            "duration_seconds": duration,
            "failure": claude_failure,
            "stream_line_count": 3,
        }
        (record / f"{stem}.json").write_text(json.dumps(facts), encoding="utf-8")
        (record / f"{stem}.stream.jsonl").write_text(stream_of(answer), encoding="utf-8")
        (record / f"{stem}.stderr.txt").write_text("", encoding="utf-8")
    if wall is not None:
        (folder / "time.json").write_text(json.dumps({"wall_seconds": wall}), encoding="utf-8")
    return folder


def cve_of(run: RunCount, cve_id: str = CVE_A) -> variance.CveCount:
    return next(c for c in run.cves if c.cve_id == cve_id)


# ---------------------------------------------------------------------------
# the figures of one run
# ---------------------------------------------------------------------------


def test_every_figure_of_one_cve_is_counted(
    tmp_path: Path, rules: RuleSet, known_command: str
) -> None:
    write_run(
        tmp_path,
        entries=(
            entry(
                quotes=("first  sentence", "second sentence"),
                codebase=3,
                runtime=2,
                commands=(known_command, "nginx -v; id", "nginx -vv"),
                verdicts=("not_applicable", "not_applicable", "applicable", "needs_review"),
            ),
        ),
        unverified_in_result=2,
        duration=34.9,
        wall=35.0,
    )
    (run,) = variance.read_runs(tmp_path, rules)
    count = cve_of(run)
    assert (run.status, run.stage, run.reason, run.failed_checks) == ("success", None, None, ())
    assert count.conditions == 2
    assert count.quotes == ("first sentence", "second sentence")  # whitespace collapsed, sorted
    assert count.needs_review is False
    assert (count.codebase_items, count.runtime_items) == (3, 2)
    assert count.commands is not None and len(count.commands) == 3
    assert count.unverified_commands == 2  # "nginx -v; id" and "nginx -vv" are not in the rules
    assert count.verdicts == {"not_applicable": 2, "applicable": 1, "needs_review": 1, "other": 0}
    assert (run.duration_seconds, run.wall_seconds) == (34.9, 35.0)
    assert (run.group, run.run, run.exit_code, run.timed_out) == ("nginx-1.30.3", 1, 0, False)
    assert run.output_source == "stream"
    assert run.problems == ()


def test_the_unverified_count_is_one_per_command_entry_as_the_runbook_counts(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, entries=(entry(commands=("x1", "x1", "x2")),), unverified_in_result=3)
    (run,) = variance.read_runs(tmp_path, rules)
    assert cve_of(run).unverified_commands == 3
    assert cve_of(run).commands == ("x1", "x2")  # the set has each command once
    assert run.unverified_commands == 3
    assert run.problems == ()


def test_a_difference_from_the_result_in_the_unverified_total_is_reported(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, entries=(entry(commands=("x1",)),), unverified_in_result=5)
    (run,) = variance.read_runs(tmp_path, rules)
    assert any("1 counted here, 5 in the result" in p for p in run.problems)


def test_without_the_rule_files_the_unverified_count_is_absent_not_zero(tmp_path: Path) -> None:
    write_run(tmp_path, entries=(entry(commands=("x1",)),))
    (run,) = variance.read_runs(tmp_path, None)
    assert cve_of(run).unverified_commands is None
    assert run.unverified_commands is None
    assert cve_of(run).commands == ("x1",)


def test_a_verdict_outside_the_three_is_counted_as_other(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, entries=(entry(verdicts=("applicable", "urgent")),))
    (run,) = variance.read_runs(tmp_path, rules)
    assert cve_of(run).verdicts == {
        "not_applicable": 0,
        "applicable": 1,
        "needs_review": 0,
        "other": 1,
    }


def test_a_field_that_cannot_be_read_is_none_never_zero(tmp_path: Path, rules: RuleSet) -> None:
    broken = entry()
    broken["conditions"] = "not a list"
    broken["needs_review"] = "false"  # a string is not a boolean: no conversion
    broken["check_items"] = {"codebase": ["a"]}  # no runtime list
    broken["commands"] = None
    broken["criteria"] = {"verdict": "applicable"}
    write_run(tmp_path, entries=(broken,))
    (run,) = variance.read_runs(tmp_path, rules)
    count = cve_of(run)
    assert count.conditions is None and count.quotes is None
    assert count.needs_review is None
    assert (count.codebase_items, count.runtime_items) == (1, None)
    assert count.commands is None and count.unverified_commands is None
    assert count.verdicts is None


def test_an_entry_without_a_cve_id_and_a_repeated_cve_are_reported(
    tmp_path: Path, rules: RuleSet
) -> None:
    nameless = entry()
    del nameless["cve_id"]
    write_run(tmp_path, entries=(entry(), entry(quotes=("other",)), nameless))
    (run,) = variance.read_runs(tmp_path, rules)
    assert [c.cve_id for c in run.cves] == [CVE_A]
    assert cve_of(run).quotes == ("a quoted sentence",)  # the first is the one counted
    assert any("given more than once" in p for p in run.problems)
    assert any("has no cve_id" in p for p in run.problems)


# ---------------------------------------------------------------------------
# runs that failed, or left too little to count
# ---------------------------------------------------------------------------


def test_a_run_that_failed_validation_is_counted_with_its_failed_checks(
    tmp_path: Path, rules: RuleSet
) -> None:
    reason = (
        "check 3: CVE-2026-100001 condition 1: quote is not in the official text: 'x'; check 5: URL"
    )
    write_run(tmp_path, entries=(entry(),), status="failed", stage="validate", reason=reason)
    (run,) = variance.read_runs(tmp_path, rules)
    assert (run.status, run.stage, run.failed_checks) == ("failed", "validate", (3, 5))
    assert run.reason == reason
    assert cve_of(run).conditions == 1  # the answer that failed is still what was counted


def test_a_failed_check_number_is_read_only_where_a_check_starts(
    tmp_path: Path, rules: RuleSet
) -> None:
    reason = "check 1: cves.0.conditions: input should be a list (check 6 is a word here)"
    write_run(tmp_path, entries=(entry(),), status="failed", stage="validate", reason=reason)
    (run,) = variance.read_runs(tmp_path, rules)
    assert run.failed_checks == (1,)


def test_a_time_out_has_no_answer_and_says_so(tmp_path: Path, rules: RuleSet) -> None:
    write_run(
        tmp_path,
        status="failed",
        stage="claude",
        reason="claude did not finish within 600 seconds",
        duration=600.0,
        timed_out=True,
        claude_failure="claude did not finish within 600 seconds",
        entries=(entry(),),  # even if something was streamed, a refused call is not counted
    )
    (run,) = variance.read_runs(tmp_path, rules)
    assert (run.status, run.stage, run.timed_out, run.duration_seconds) == (
        "failed",
        "claude",
        True,
        600.0,
    )
    assert run.cves == () and run.output_source is None
    assert run.failed_checks == ()
    assert any("not counted" in p for p in run.problems)


def test_a_run_without_an_output_in_its_stream_is_reported(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, answer=None, entries=None)  # a success whose stream has no answer
    (run,) = variance.read_runs(tmp_path, rules)
    assert run.status == "success" and run.cves == ()
    assert any("no structured_output" in p for p in run.problems)


def test_a_run_whose_result_is_missing_is_a_row_with_no_result(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, entries=(entry(),), with_result=False)
    (run,) = variance.read_runs(tmp_path, rules)
    assert run.status == "no_result" and run.exit_code is None
    assert any("result file is missing" in p for p in run.problems)
    assert cve_of(run).conditions == 1  # an answer that was recorded is counted
    assert variance.summarize([run])["no_result"] == 1


def test_a_run_that_never_reached_the_skill_has_no_record(tmp_path: Path, rules: RuleSet) -> None:
    write_run(
        tmp_path,
        status="failed",
        stage="input",
        reason="could not prepare the input",
        with_record=False,
        wall=None,
    )
    (run,) = variance.read_runs(tmp_path, rules)
    assert (run.duration_seconds, run.timed_out, run.wall_seconds) == (None, None, None)
    assert run.cves == ()


def test_the_result_must_match_the_folder_name(tmp_path: Path, rules: RuleSet) -> None:
    folder = write_run(tmp_path, entries=(entry(),))
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    result["results"][0]["subject"] = "9.9.9"
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")
    (run,) = variance.read_runs(tmp_path, rules)
    assert any("the folder name says nginx 1.30.3" in p for p in run.problems)


# ---------------------------------------------------------------------------
# the older layout of the first real runs
# ---------------------------------------------------------------------------


def test_the_layout_of_the_first_real_runs_is_read(tmp_path: Path, rules: RuleSet) -> None:
    folder = tmp_path / "run1"
    (folder / "record").mkdir(parents=True)
    result = {
        "schema_version": 1,
        "lang": "ja",
        "exit_code": 0,
        "results": [
            {
                "index": 0,
                "kind": "new_release",
                "product": "nginx",
                "event_key": "nginx:release:1.30.3",
                "subject": "1.30.3",
                "status": "success",
                "markdown_path": "x.md",
                "stage": None,
                "reason": None,
                "claude_called": True,
                "skipped": [],
            }
        ],
    }
    (folder / "cli_stdout.txt").write_text(json.dumps(result), encoding="utf-8")
    (folder / "cli_time.txt").write_text(
        "start 2026-11-27 14:21:25\ncli_exit=0\nend 2026-11-27 14:22:00\n", encoding="utf-8"
    )
    (folder / "output.structured_output.json").write_text(
        json.dumps({"cves": [entry()]}), encoding="utf-8"
    )
    (run,) = variance.read_runs(tmp_path, rules)
    assert (run.group, run.run, run.status) == ("nginx-1.30.3", 1, "success")
    assert run.wall_seconds == 35.0
    assert run.output_source == "file"
    assert run.result_unverified_commands is None  # the older result does not carry it
    assert cve_of(run).conditions == 1


def test_folders_that_are_not_runs_are_left_out(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, entries=(entry(),))
    (tmp_path / "notes").mkdir()
    (tmp_path / "fixed-inputs.json").write_text("{}", encoding="utf-8")
    assert [r.folder for r in variance.read_runs(tmp_path, rules)] == ["nginx-1.30.3-r1"]


# ---------------------------------------------------------------------------
# comparing the runs of one input
# ---------------------------------------------------------------------------


def three_runs(tmp_path: Path) -> None:
    write_run(
        tmp_path,
        run=1,
        duration=30.0,
        entries=(
            entry(CVE_A, quotes=("alpha", "beta"), commands=("c1", "c2"), codebase=3),
            entry(CVE_B, quotes=("gamma",)),
        ),
    )
    write_run(
        tmp_path,
        run=2,
        duration=40.0,
        entries=(
            entry(CVE_A, quotes=("alpha",), commands=("c1", "c2"), codebase=3),
            entry(CVE_B, quotes=("gamma",)),
        ),
    )
    write_run(
        tmp_path,
        run=3,
        duration=35.0,
        entries=(
            entry(CVE_A, quotes=("alpha", "beta"), commands=("c1", "c3"), codebase=3),
            entry(CVE_B, quotes=("gamma",)),
        ),
    )


def test_the_differences_between_three_runs(tmp_path: Path, rules: RuleSet) -> None:
    three_runs(tmp_path)
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    (group,) = report["groups"]
    a = next(c for c in group["cves"] if c["cve_id"] == CVE_A)["differences"]
    b = next(c for c in group["cves"] if c["cve_id"] == CVE_B)["differences"]

    assert a["conditions"]["same"] is False
    assert a["conditions"]["values"] == {"1": 2, "2": 1, "3": 2}
    assert a["codebase_items"]["same"] is True
    assert a["needs_review"]["same"] is True
    assert a["quotes"]["only_in"] == [{"item": "beta", "runs": [1, 3]}]
    assert a["commands"]["same"] is False
    assert a["commands"]["only_in"] == [
        {"item": "c2", "runs": [1, 2]},
        {"item": "c3", "runs": [3]},
    ]
    assert all(b[name]["same"] is True for name, _ in variance.MEASURES)
    # the figures of the condition numbers have nothing to compare in a record without the field
    assert all(b[name]["same"] is None for name, _ in variance.REF_MEASURES)
    assert group["validation"]["same"] is True
    assert group["duration_seconds"] == {"min": 30.0, "max": 40.0}
    assert group["runs_found"] == [1, 2, 3] and group["runs_missing"] == []
    assert report["summary"]["runs"] == 3 and report["summary"]["success"] == 3


def test_quotes_that_differ_only_in_whitespace_are_the_same_quote(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, run=1, entries=(entry(quotes=("one two",)),))
    write_run(tmp_path, run=2, entries=(entry(quotes=("one \n two",)),))
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    diff = report["groups"][0]["cves"][0]["differences"]["quotes"]
    assert diff["same"] is True and diff["only_in"] == []


def test_a_failed_run_is_compared_only_where_it_has_figures(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, run=1, entries=(entry(quotes=("a",)),))
    write_run(tmp_path, run=2, entries=(entry(quotes=("a", "b")),))
    write_run(tmp_path, run=3, status="failed", stage="claude", reason="timed out", timed_out=True)
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    (group,) = report["groups"]
    diff = group["cves"][0]["differences"]["conditions"]
    assert diff["same"] is False and diff["values"] == {"1": 1, "2": 2}
    assert diff["missing_runs"] == [3]  # not counted as equal to anything
    assert group["validation"]["same"] is False
    assert group["cves"][0]["per_run"]["3"] is None
    assert report["summary"] == {
        "runs": 3,
        "success": 2,
        "failed": 1,
        "no_result": 0,
        "failed_by_stage": {"claude": 1},
        "failed_checks": {},
    }


def test_one_run_with_a_figure_has_nothing_to_compare_with(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, run=1, entries=(entry(),))
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    diff = report["groups"][0]["cves"][0]["differences"]["conditions"]
    assert diff["same"] is None


def test_a_run_that_has_no_record_at_all_is_listed_as_missing(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, run=1, entries=(entry(),))
    write_run(tmp_path, run=2, entries=(entry(),))
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    assert report["groups"][0]["runs_missing"] == [3]
    assert report["groups"][0]["runs_beyond"] == []
    wider = variance.build_report(variance.read_runs(tmp_path, rules), root="t", expected_runs=1)
    assert wider["groups"][0]["runs_beyond"] == [2]


def test_the_failed_checks_are_summed_over_the_runs(tmp_path: Path, rules: RuleSet) -> None:
    write_run(
        tmp_path,
        run=1,
        entries=(entry(),),
        status="failed",
        stage="validate",
        reason="check 3: x; check 5: y",
    )
    write_run(
        tmp_path, run=2, entries=(entry(),), status="failed", stage="validate", reason="check 3: x"
    )
    summary = variance.summarize(variance.read_runs(tmp_path, rules))
    assert summary["failed_checks"] == {"3": 2, "5": 1}
    assert summary["failed_by_stage"] == {"validate": 2}


def test_two_inputs_make_two_groups(tmp_path: Path, rules: RuleSet) -> None:
    write_run(tmp_path, "nginx", "1.30.3", 1, entries=(entry(),))
    write_run(tmp_path, "php", "8.4.28", 1, entries=(entry(),))
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    assert [g["group"] for g in report["groups"]] == ["nginx-1.30.3", "php-8.4.28"]


# ---------------------------------------------------------------------------
# the two forms
# ---------------------------------------------------------------------------


def test_the_markdown_shows_the_failed_run_and_the_absent_figures(
    tmp_path: Path, rules: RuleSet
) -> None:
    three_runs(tmp_path)
    write_run(
        tmp_path,
        "php",
        "8.4.28",
        1,
        status="failed",
        stage="claude",
        reason="timed out",
        timed_out=True,
    )
    text = variance.render_markdown(
        variance.build_report(variance.read_runs(tmp_path, rules), root="variance-test")
    )
    assert "# ぶれの数え(`variance-test`)" in text
    assert "| php-8.4.28 | 1 | failed | claude | 無し | timed out | true |" in text
    assert "### nginx-1.30.3 / CVE-2026-100001" in text
    assert "| conditions の数 | 違う | 回1=2 / 回2=1 / 回3=2 | 無し |" in text
    assert "- 回 1、3 だけ: beta" in text
    assert "## 読めなかった所・食い違い" in text


def test_a_pipe_in_a_cell_is_escaped_so_the_table_holds(tmp_path: Path, rules: RuleSet) -> None:
    write_run(
        tmp_path, entries=(entry(),), status="failed", stage="validate", reason="check 3: a | b"
    )
    text = variance.render_markdown(
        variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    )
    assert "check 3: a \\| b" in text


def test_a_long_reason_is_cut_in_the_markdown_only(tmp_path: Path, rules: RuleSet) -> None:
    long_reason = "check 3: " + "x" * 400
    write_run(tmp_path, entries=(entry(),), status="failed", stage="validate", reason=long_reason)
    report = variance.build_report(variance.read_runs(tmp_path, rules), root="t")
    assert report["runs"][0]["reason"] == long_reason
    assert "x" * 400 not in variance.render_markdown(report)


def test_main_writes_the_markdown_and_the_json_from_the_same_figures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "variance-x"
    root.mkdir()
    three_runs(root)
    md, js = tmp_path / "out" / "variance.md", tmp_path / "out" / "variance.json"
    code = variance.main(
        ["--root", str(root), "--rules", str(RULES_DIR), "--md-out", str(md), "--json-out", str(js)]
    )
    assert code == 0
    assert capsys.readouterr().out == ""
    report = json.loads(js.read_text(encoding="utf-8"))
    assert report["schema_version"] == 1 and report["root"] == "variance-x"
    assert report["summary"]["runs"] == 3
    assert md.read_text(encoding="utf-8") == variance.render_markdown(report)


def test_main_prints_the_markdown_when_no_file_is_asked_for(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    three_runs(tmp_path)
    assert variance.main(["--root", str(tmp_path), "--rules", str(RULES_DIR)]) == 0
    assert "## 概要" in capsys.readouterr().out


def test_main_refuses_a_missing_folder_and_a_folder_without_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert variance.main(["--root", str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err
    assert variance.main(["--root", str(tmp_path), "--rules", str(RULES_DIR)]) == 2
    assert "no run folder" in capsys.readouterr().err


def test_unreadable_rule_files_do_not_stop_the_other_figures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_run(tmp_path, entries=(entry(),))
    empty = tmp_path / "no-rules"
    empty.mkdir()
    js = tmp_path / "v.json"
    assert (
        variance.main(["--root", str(tmp_path), "--rules", str(empty), "--json-out", str(js)]) == 0
    )
    assert "rule files not read" in capsys.readouterr().err
    count = json.loads(js.read_text(encoding="utf-8"))["runs"][0]["cves"][0]
    assert count["conditions"] == 1 and count["unverified_commands"] is None


def test_the_absent_mark_is_the_one_the_docs_name() -> None:
    assert ABSENT == "無し"
