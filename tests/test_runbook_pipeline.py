"""The runbook of a whole report, event by event, with a fake skill (no ``claude`` is started)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import AdvisoryUpdate, EndingSeries, NewCve, NewRelease, Report
from advisory_runbook.models import Product
from advisory_runbook.runbook import pipeline
from advisory_runbook.runbook.claude import ClaudeError
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA
from advisory_runbook.runbook.inputs import PROMPT, InputError
from advisory_runbook.runbook.output import RunbookOutput, output_json_schema
from advisory_runbook.runbook.pipeline import (
    EXIT_BAD_INPUT,
    EXIT_EVENT_FAILED,
    EXIT_OK,
    Components,
    EventResult,
    Lang,
    RunbookResult,
    run_runbook,
)
from advisory_runbook.runbook.rules import RuleSet, load_rules
from tests.factories import advisory
from tests.output_samples import cve_entry, document
from tests.runbook_helpers import (
    NOW,
    PLUGIN_DIR,
    RULES_DIR,
    TEXT_A,
    TEXT_B,
    Answer,
    FakeClaude,
    components,
    cve_event,
    fails,
    good_answer,
    release_event,
    report_of,
    update_event,
)

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"
CVE_C = "CVE-2026-100003"


def _two_releases() -> Report:
    first = release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4")
    second = release_event(advisory(CVE_B, text=TEXT_B), version="1.2.5")
    return report_of(first, second)


def _run(
    report: Report,
    out_dir: Path,
    comp: Components | None = None,
    *,
    lang: Any = "ja",
    now: Any = NOW,
    **kw: Any,
) -> RunbookResult:
    return run_runbook(
        report,
        out_dir=out_dir,
        lang=lang,
        plugin_dir=PLUGIN_DIR,
        rules=load_rules(RULES_DIR),
        components=comp or components(),
        now=now,
        **kw,
    )


def _drop_second_cve(handed: dict[str, Any], workdir: Path) -> Any:
    """An answer that forgets the last CVE it was handed."""
    answer = good_answer(handed, workdir)
    return {"cves": answer["cves"][:-1]}


# ---------------------------------------------------------------------------
# the normal run
# ---------------------------------------------------------------------------


def test_every_event_gets_its_markdown_and_the_result_says_where(tmp_path: Path) -> None:
    result = _run(_two_releases(), tmp_path / "out")
    assert result.exit_code == EXIT_OK
    assert [r.status for r in result.results] == ["success", "success"]
    assert [r.markdown_path for r in result.results] == [
        str(tmp_path / "out" / "nginx-1.2.4.md"),
        str(tmp_path / "out" / "nginx-1.2.5.md"),
    ]
    for r in result.results:
        assert r.markdown_path is not None
        text = Path(r.markdown_path).read_text(encoding="utf-8")
        assert text.startswith("## 0. 冒頭")
        assert DISCLAIMER_JA in text
        assert (r.stage, r.reason) == (None, None)
        assert r.claude_called


def test_the_result_is_json_that_reads_back_the_same(tmp_path: Path) -> None:
    result = _run(_two_releases(), tmp_path / "out")
    data = json.loads(result.model_dump_json())
    assert data["schema_version"] == 1
    assert data["lang"] == "ja"
    assert data["exit_code"] == 0
    assert [r["index"] for r in data["results"]] == [0, 1]
    assert data["results"][0]["kind"] == "new_release"
    assert data["results"][0]["product"] == "nginx"
    assert data["results"][0]["subject"] == "1.2.4"
    assert RunbookResult.model_validate_json(result.model_dump_json()) == result


def test_the_skill_is_handed_the_agreed_folder_prompt_schema_and_settings(
    tmp_path: Path,
) -> None:
    fake = FakeClaude()
    record_dir = tmp_path / "records"
    report = report_of(release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4"))
    _run(report, tmp_path / "out", components(fake), timeout_s=123.0, record_dir=record_dir)
    (call,) = fake.calls
    assert call["listing"] == ["evidence", f"evidence/{CVE_A}.txt", "input.json"]
    assert call["prompt"] == PROMPT
    assert call["json_schema"] == json.loads(output_json_schema())
    assert call["plugin_dir"] == PLUGIN_DIR.resolve()
    assert call["plugin_dir"].is_absolute()
    assert call["config"].timeout_seconds == 123.0
    assert call["record_dir"] == record_dir
    assert record_dir.is_dir()
    assert call["record_name"] == "nginx-1.2.4"
    # the folder is outside the repository and is gone afterwards
    workdir: Path = call["workdir"]
    assert PLUGIN_DIR.parent not in workdir.parents
    assert not workdir.exists()


def test_no_record_dir_is_passed_when_none_was_asked_for(tmp_path: Path) -> None:
    fake = FakeClaude()
    _run(report_of(release_event(advisory(CVE_A, text=TEXT_A))), tmp_path / "out", components(fake))
    assert fake.calls[0]["record_dir"] is None
    assert not (tmp_path / "records").exists()


def test_the_same_input_twice_gives_the_same_markdown(tmp_path: Path) -> None:
    one = _run(_two_releases(), tmp_path / "one")
    two = _run(_two_releases(), tmp_path / "two")
    for a, b in zip(one.results, two.results, strict=True):
        assert a.markdown_path is not None
        assert b.markdown_path is not None
        assert Path(a.markdown_path).read_bytes() == Path(b.markdown_path).read_bytes()


def test_the_time_of_the_run_is_the_only_thing_that_differs(tmp_path: Path) -> None:
    one = _run(_two_releases(), tmp_path / "one", now=NOW)
    two = _run(_two_releases(), tmp_path / "two", now=NOW + timedelta(hours=5))
    path_one, path_two = one.results[0].markdown_path, two.results[0].markdown_path
    assert path_one is not None
    assert path_two is not None
    lines_one = Path(path_one).read_text(encoding="utf-8").splitlines()
    lines_two = Path(path_two).read_text(encoding="utf-8").splitlines()
    differing = [i for i, (a, b) in enumerate(zip(lines_one, lines_two, strict=True)) if a != b]
    assert len(lines_one) == len(lines_two)
    assert differing == [len(lines_one) - 1]
    assert "2026-11-27T13:30:00Z" in lines_one[-1]
    assert "2026-11-27T18:30:00Z" in lines_two[-1]


def test_english_is_handed_to_the_skill_and_to_the_builders(tmp_path: Path) -> None:
    fake = FakeClaude()
    report = report_of(release_event(advisory(CVE_A, text=TEXT_A)), update_event())
    result = _run(report, tmp_path / "out", components(fake), lang="en")
    assert fake.calls[0]["input"]["language"] == "en"
    assert result.lang == "en"
    for r in result.results:
        assert r.markdown_path is not None
        text = Path(r.markdown_path).read_text(encoding="utf-8")
        assert DISCLAIMER_EN in text
        assert DISCLAIMER_JA not in text


def test_an_empty_report_gives_an_empty_successful_result(tmp_path: Path) -> None:
    fake = FakeClaude()
    result = _run(report_of(), tmp_path / "out", components(fake))
    assert result.results == ()
    assert result.exit_code == EXIT_OK
    assert fake.calls == []


# ---------------------------------------------------------------------------
# one event failing
# ---------------------------------------------------------------------------


def test_one_event_failing_does_not_stop_the_other(tmp_path: Path) -> None:
    # The first call returns an output that misses a CVE; the second call is good.
    two_cves = release_event(
        advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B), version="1.2.4"
    )
    other = release_event(advisory(CVE_C, text=TEXT_B), version="1.2.5")
    fake = FakeClaude([_drop_second_cve, good_answer])
    out = tmp_path / "out"
    result = _run(report_of(two_cves, other), out, components(fake))
    assert [r.status for r in result.results] == ["failed", "success"]
    first, second = result.results
    assert (first.stage, first.claude_called) == ("validate", True)
    assert first.reason is not None
    assert "check 2" in first.reason
    assert CVE_B in first.reason
    assert "\n" not in first.reason
    assert first.markdown_path is None
    assert second.markdown_path == str(out / "nginx-1.2.5.md")
    assert (out / "nginx-1.2.5.md").is_file()
    assert not (out / "nginx-1.2.4.md").exists()
    assert result.exit_code == EXIT_EVENT_FAILED
    assert [r.index for r in result.failed] == [0]


def test_a_failure_in_the_last_event_still_keeps_the_earlier_markdown(tmp_path: Path) -> None:
    fake = FakeClaude([good_answer, _drop_second_cve])
    report = report_of(
        release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4"),
        release_event(advisory(CVE_B, text=TEXT_B), advisory(CVE_C, text=TEXT_B), version="1.2.5"),
    )
    result = _run(report, tmp_path / "out", components(fake))
    assert [r.status for r in result.results] == ["success", "failed"]
    assert (tmp_path / "out" / "nginx-1.2.4.md").is_file()


@pytest.mark.parametrize(
    ("answer", "stage", "needle"),
    [
        (ClaudeError("timed out after 900 s"), "claude", "timed out"),
        (ClaudeError("a tool that was not allowed was used: Bash"), "claude", "Bash"),
        (RuntimeError("the component broke"), "claude", "RuntimeError: the component broke"),
        (
            lambda handed, wd: {**good_answer(handed, wd), "severity": "high"},
            "validate",
            "check 6",
        ),
        (
            lambda handed, wd: document(cve_entry(CVE_A, quote="not in the text at all")),
            "validate",
            "check 3",
        ),
        (lambda handed, wd: {"cves": "nope"}, "validate", "check 1"),
    ],
)
def test_each_failure_names_its_stage_and_gives_one_line(
    tmp_path: Path, answer: Answer | Exception, stage: str, needle: str
) -> None:
    fn: Answer = answer if callable(answer) else (lambda handed, wd: answer)
    report = report_of(release_event(advisory(CVE_A, text=TEXT_A)))
    result = _run(report, tmp_path / "out", components(FakeClaude(fn)))
    (only,) = result.results
    assert only.status == "failed"
    assert only.stage == stage
    assert only.reason is not None
    assert needle in only.reason
    assert "\n" not in only.reason
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").iterdir())
    assert result.exit_code == EXIT_EVENT_FAILED


def test_a_failure_to_render_is_reported_and_the_next_event_goes_on(tmp_path: Path) -> None:
    calls: list[int] = []

    def render(*args: Any, **kwargs: Any) -> str:
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("the output does not hold exactly the CVEs of the event")
        return "# built\n"

    comp = Components(FakeClaude(), render, lambda event, lang: "x\n")
    result = _run(_two_releases(), tmp_path / "out", comp)
    assert [r.status for r in result.results] == ["failed", "success"]
    assert result.results[0].stage == "render"
    assert result.results[0].reason is not None
    assert result.results[0].reason.startswith("ValueError: the output does not hold")
    assert (tmp_path / "out" / "nginx-1.2.5.md").read_text(encoding="utf-8") == "# built\n"


def test_a_failure_to_prepare_the_input_is_reported_with_its_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise InputError("the work folder is not empty: /x")

    monkeypatch.setattr(pipeline, "prepare_input", broken)
    fake = FakeClaude()
    result = _run(
        report_of(release_event(advisory(CVE_A, text=TEXT_A))), tmp_path, components(fake)
    )
    assert result.results[0].stage == "input"
    assert result.results[0].claude_called is False
    assert fake.calls == []


def test_a_failure_to_write_is_reported_with_its_stage(tmp_path: Path) -> None:
    not_a_folder = tmp_path / "file"
    not_a_folder.write_text("x", encoding="utf-8")
    report = report_of(release_event(advisory(CVE_A, text=TEXT_A)))
    result = _run(report, not_a_folder)
    assert result.results[0].stage == "output"
    assert result.results[0].reason is not None
    assert "could not write" in result.results[0].reason


def test_an_event_that_fails_leaves_an_earlier_file_alone_and_does_not_list_it(
    tmp_path: Path,
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    stale = out / "nginx-1.2.4.md"
    stale.write_text("from an earlier run\n", encoding="utf-8")
    report = report_of(release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4"))
    result = _run(report, out, components(FakeClaude(fails(ClaudeError("timed out")))))
    assert (
        result.results[0].markdown_path is None
    )  # the result, not the folder, says what was built
    assert stale.read_text(encoding="utf-8") == "from an earlier run\n"


# ---------------------------------------------------------------------------
# advisory updates and the other kinds of event
# ---------------------------------------------------------------------------


def test_an_update_becomes_a_short_markdown_and_the_skill_is_not_used(tmp_path: Path) -> None:
    fake = FakeClaude()
    adv = advisory(CVE_A, text=TEXT_A)
    report = report_of(update_event(adv), release_event(advisory(CVE_B, text=TEXT_B)))
    result = _run(report, tmp_path / "out", components(fake))
    update, release = result.results
    assert update.kind == "advisory_update"
    assert update.subject == CVE_A
    assert update.claude_called is False
    assert update.markdown_path == str(tmp_path / "out" / f"nginx-{CVE_A}-update.md")
    text = Path(update.markdown_path).read_text(encoding="utf-8")
    assert DISCLAIMER_JA in text
    assert "critical" in text  # what changed
    assert "## 2" not in text
    assert len(text.splitlines()) < 30
    assert len(fake.calls) == 1  # only the release used the skill
    assert release.claude_called


def test_a_failing_update_note_does_not_stop_the_next_event(tmp_path: Path) -> None:
    def broken(event: AdvisoryUpdate, lang: Any) -> str:
        raise ValueError("no note")

    comp = Components(FakeClaude(), components().render, broken)
    report = report_of(update_event(), release_event(advisory(CVE_B, text=TEXT_B)))
    result = _run(report, tmp_path / "out", comp)
    assert [r.status for r in result.results] == ["failed", "success"]
    assert result.results[0].stage == "render"


def test_a_new_cve_is_a_runbook_named_by_its_advisory(tmp_path: Path) -> None:
    fake = FakeClaude()
    adv = advisory(CVE_A, text=TEXT_A)
    result = _run(report_of(cve_event(adv)), tmp_path / "out", components(fake))
    (only,) = result.results
    assert only.kind == "new_cve"
    assert only.subject == "1.2.3"
    assert only.markdown_path == str(tmp_path / "out" / f"nginx-{CVE_A}.md")
    assert fake.calls[0]["input"]["version"] == "1.2.3"


def test_names_are_made_safe_and_never_collide(tmp_path: Path) -> None:
    report = report_of(
        release_event(advisory(CVE_A, text=TEXT_A), version="1.2.4"),
        release_event(advisory(CVE_B, text=TEXT_B), version="1.2.4"),  # the same name again
        cve_event(advisory("GHSA-aaaa/../bbbb cccc", cve_ids=(CVE_C,), text=TEXT_B)),
    )
    result = _run(report, tmp_path / "out")
    names = [Path(r.markdown_path).name for r in result.results if r.markdown_path]
    assert names == ["nginx-1.2.4.md", "nginx-1.2.4-2.md", "nginx-GHSA-aaaa_.._bbbb_cccc.md"]
    assert {p.name for p in (tmp_path / "out").iterdir()} == set(names)


def test_each_product_is_named_by_its_own_name(tmp_path: Path) -> None:
    events: Sequence[NewRelease | NewCve | AdvisoryUpdate] = [
        release_event(advisory(CVE_A, product=p, text=TEXT_A), product=p, version="1.2.4")
        for p in Product
    ]
    result = _run(report_of(*events), tmp_path / "out")
    assert [Path(r.markdown_path).name for r in result.results if r.markdown_path] == [
        f"{p.value}-1.2.4.md" for p in Product
    ]


# ---------------------------------------------------------------------------
# advisories that cannot be handed to the skill
# ---------------------------------------------------------------------------


def test_when_nothing_can_be_handed_over_the_skill_is_not_run_and_the_runbook_says_so(
    tmp_path: Path,
) -> None:
    fake = FakeClaude()
    adv = advisory("GHSA-aaaa-bbbb-cccc", text=None, reasons=("the source gives no text",))
    result = _run(report_of(release_event(adv)), tmp_path / "out", components(fake))
    (only,) = result.results
    assert only.status == "success"
    assert only.claude_called is False
    assert fake.calls == []
    assert [(s.advisory_id, s.reasons) for s in only.skipped] == [
        ("GHSA-aaaa-bbbb-cccc", ("no_text", "no_cve_id"))
    ]
    assert only.markdown_path is not None
    text = Path(only.markdown_path).read_text(encoding="utf-8")
    assert "GHSA-aaaa-bbbb-cccc" in text  # not dropped silently


def test_an_advisory_that_was_not_handed_over_is_listed_in_the_result_and_the_runbook(
    tmp_path: Path,
) -> None:
    fake = FakeClaude()
    event = release_event(
        advisory(CVE_A, text=TEXT_A),
        advisory(CVE_B, text=None, reasons=("the source gives no text",)),
    )
    result = _run(report_of(event), tmp_path / "out", components(fake))
    (only,) = result.results
    assert [c["cve_id"] for c in fake.calls[0]["input"]["cves"]] == [CVE_A]
    assert [(s.advisory_id, s.reasons) for s in only.skipped] == [(CVE_B, ("no_text",))]
    assert only.markdown_path is not None
    assert CVE_B in Path(only.markdown_path).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# the result and the codes
# ---------------------------------------------------------------------------


def test_the_exit_codes_do_not_overlap_with_those_of_check_and_release() -> None:
    codes = {EXIT_OK, EXIT_EVENT_FAILED, EXIT_BAD_INPUT}
    assert len(codes) == 3
    assert codes.isdisjoint({2, 3, 64})
    assert EXIT_OK == 0
    assert EXIT_EVENT_FAILED != 0
    assert EXIT_BAD_INPUT != 0


def test_a_result_must_say_how_it_failed_or_where_it_succeeded() -> None:
    base: dict[str, Any] = {
        "index": 0,
        "kind": "new_release",
        "product": Product.NGINX,
        "event_key": "nginx:release:1.2.4",
        "subject": "1.2.4",
        "needs_review": False,
        "unverified_commands": 0,
    }
    with pytest.raises(ValueError, match="success"):
        EventResult(**base, status="success")
    with pytest.raises(ValueError, match="failure"):
        EventResult(**base, status="failed", stage="claude")
    with pytest.raises(ValueError, match="one line"):
        EventResult(**base, status="failed", stage="claude", reason="a\nb")
    ok = EventResult(**base, status="success", markdown_path="out/x.md")
    assert ok.stage is None


def test_the_skill_output_that_reaches_the_builder_is_the_validated_one(tmp_path: Path) -> None:
    seen: list[RunbookOutput] = []
    real = components()

    def spy(
        event: NewRelease | NewCve,
        ending_series: Sequence[EndingSeries],
        rules: RuleSet,
        output: RunbookOutput,
        *,
        lang: Lang,
        generated_at: str,
    ) -> str:
        seen.append(output)
        return real.render(
            event, ending_series, rules, output, lang=lang, generated_at=generated_at
        )

    comp = Components(FakeClaude(), spy, real.render_update)
    _run(report_of(release_event(advisory(CVE_A, text=TEXT_A))), tmp_path / "out", comp)
    assert [c.cve_id for c in seen[0].cves] == [CVE_A]
    assert isinstance(seen[0], RunbookOutput)


def test_every_result_carries_a_stable_key_of_its_event(tmp_path: Path) -> None:
    adv = advisory(CVE_A, text=TEXT_A)
    report = report_of(
        release_event(adv, version="1.2.4"),
        cve_event(advisory(CVE_B, text=TEXT_B)),
        update_event(adv),
    )
    result = _run(report, tmp_path / "out")
    assert [r.event_key for r in result.results] == [
        "nginx:release:1.2.4",
        f"nginx:cve:{CVE_B}",
        f"nginx:update:{CVE_A}",
    ]
    again = _run(report, tmp_path / "again")
    assert [r.event_key for r in again.results] == [r.event_key for r in result.results]


def test_a_cve_citing_the_page_of_another_cve_fails_in_the_pipeline(tmp_path: Path) -> None:
    first = advisory(CVE_A, text=TEXT_A).model_copy(
        update={"evidence_urls": ("https://example.invalid/for-a",)}
    )
    second = advisory(CVE_B, text=TEXT_B).model_copy(
        update={"evidence_urls": ("https://example.invalid/for-b",)}
    )

    def cites_the_first_page(handed: dict[str, Any], workdir: Path) -> Any:
        answer = good_answer(handed, workdir)
        for entry in answer["cves"]:
            entry["evidence_urls"] = ["https://example.invalid/for-a"]
        return answer

    fake = FakeClaude(cites_the_first_page)
    result = _run(report_of(release_event(first, second)), tmp_path / "out", components(fake))
    (only,) = result.results
    assert (only.status, only.stage) == ("failed", "validate")
    assert only.reason is not None
    assert "check 5" in only.reason
    assert CVE_B in only.reason
    # what was handed in said so: each CVE had its own page
    urls = {c["cve_id"]: c["urls"] for c in fake.calls[0]["input"]["cves"]}
    assert urls == {
        CVE_A: ["https://example.invalid/for-a"],
        CVE_B: ["https://example.invalid/for-b"],
    }


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_an_advisory_that_was_not_handed_over_is_marked_for_review_in_the_runbook(
    tmp_path: Path, lang: Any
) -> None:
    event = release_event(
        advisory(CVE_A, text=TEXT_A),
        advisory(CVE_B, text=None, reasons=("the source gives no text",)),
        advisory("GHSA-aaaa-bbbb-cccc", text=TEXT_B, reasons=("the source gives no CVE id",)),
    )
    result = _run(report_of(event), tmp_path / "out", lang=lang)
    (only,) = result.results
    assert only.markdown_path is not None
    text = Path(only.markdown_path).read_text(encoding="utf-8")
    checks_part = text[text.index("## 2") :]
    for name in (CVE_B, "GHSA-aaaa-bbbb-cccc"):
        assert name in checks_part
    if lang == "ja":
        assert "要確認" in checks_part
    else:
        assert "review" in checks_part.lower()
    assert {s.advisory_id for s in only.skipped} == {CVE_B, "GHSA-aaaa-bbbb-cccc"}
