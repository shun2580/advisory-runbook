"""The issues of a run, made through an API that lives in memory (no network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import AdvisoryUpdate, FieldChange, NewCve, NewRelease
from advisory_runbook.github.api import GitHubError
from advisory_runbook.issues import IssueIndex, PublishResult, markers, publish_events
from advisory_runbook.issues.layout import issue_title
from advisory_runbook.models import Severity
from advisory_runbook.runbook.pipeline import Lang, RunbookResult
from tests.factories import advisory
from tests.issue_helpers import build
from tests.memory_github import MemoryGitHub
from tests.output_samples import cve_entry, document
from tests.runbook_helpers import (
    SERIES,
    TEXT_A,
    TEXT_B,
    Answer,
    cve_event,
    fails,
    release_event,
    update_event,
)

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"
KEY_A = "nginx:release:1.2.4"


def _first_lines(text: str) -> list[str]:
    lines = text.split("\n")
    n = 0
    while n < len(lines) and lines[n].startswith("<!-- advisory-runbook:"):
        n += 1
    return lines[:n]


def _release(version: str = "1.2.4", text: str = TEXT_A, cve: str = CVE_A) -> NewRelease:
    return release_event(advisory(cve, text=text), version=version)


def _published(
    tmp_path: Path, api: MemoryGitHub, *events: Any, lang: str = "ja", answer: Answer | None = None
) -> PublishResult:
    report, result, _ = build(tmp_path, *events, answer=answer, lang=lang)  # type: ignore[arg-type]
    return publish_events(report, result, api=api, lang=lang)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# one issue per release
# ---------------------------------------------------------------------------


def test_a_new_release_makes_one_issue_with_labels_and_marks(tmp_path: Path) -> None:
    api = MemoryGitHub()
    event = _release()
    out = _published(tmp_path, api, event)
    assert [r.status for r in out.results] == ["success"]
    item = out.results[0]
    assert item.action == "created"
    assert item.event_key == KEY_A
    assert item.kind == "new_release"
    assert item.issue_number == 1 and item.issue_url == "https://github.test/o/r/issues/1"
    assert len(api.issues) == 1
    issue = api.issues[1]
    assert issue.title == "[advisory-runbook] nginx 1.2.4 セキュリティリリース(CVE 1 件)"
    assert issue.labels[:2] == ("advisory-runbook", "product:nginx")
    assert _first_lines(issue.body) == [
        f"<!-- advisory-runbook:event_key={KEY_A} -->",
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->",
        markers.content_mark("nginx", CVE_A, event.advisories[0].content_hash()),
    ]
    # the body is the runbook as it was built
    runbook = (tmp_path / "out" / "nginx-1.2.4.md").read_text(encoding="utf-8")
    assert issue.body.split("\n\n", 1)[1] == runbook
    assert api.comments_of(1) == []


def test_the_title_and_the_body_are_english_for_lang_en(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path, api, _release(), lang="en")
    issue = api.issues[1]
    assert issue.title == "[advisory-runbook] nginx 1.2.4 security release (1 CVE)"
    assert "## 0. Overview" in issue.body


def test_titles_of_the_three_kinds_and_their_counts() -> None:
    two = release_event(advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B))
    assert issue_title(two, "en") == "[advisory-runbook] nginx 1.2.4 security release (2 CVEs)"
    assert issue_title(two, "ja") == "[advisory-runbook] nginx 1.2.4 セキュリティリリース(CVE 2 件)"
    cve = cve_event(advisory(CVE_A, text=TEXT_A))
    assert issue_title(cve, "en") == (
        f"[advisory-runbook] nginx new CVE on an existing release: {CVE_A} (1 CVE)"
    )
    assert issue_title(cve, "ja") == (
        f"[advisory-runbook] nginx 既存リリースに付いた新しい CVE: {CVE_A}(CVE 1 件)"
    )
    assert issue_title(update_event(), "en") == f"[advisory-runbook] nginx advisory {CVE_A} updated"
    assert (
        issue_title(update_event(), "ja") == f"[advisory-runbook] nginx アドバイザリ {CVE_A} の更新"
    )
    long_id = advisory("X" * 400 + "-1", cve_ids=(), reasons=("no cve",), text=TEXT_A)
    assert len(issue_title(update_event(long_id), "en")) <= 200


def test_the_title_says_nothing_about_urgency() -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A))
    langs: tuple[Lang, Lang] = ("ja", "en")
    for lang in langs:
        title = issue_title(event, lang).lower()
        for word in ("urgent", "critical", "priority", "緊急", "至急", "優先"):
            assert word not in title


def test_the_labels_follow_the_two_facts_of_the_runbook(tmp_path: Path) -> None:
    api = MemoryGitHub()
    plain = _release("1.2.4")
    review = release_event(
        advisory(CVE_B, text=TEXT_B, reasons=("severity unclear",)), version="1.2.5"
    )
    out = _published(tmp_path, api, plain, review)
    assert [r.status for r in out.results] == ["success", "success"]
    assert "needs-review" not in api.issues[1].labels
    assert "unverified-command" not in api.issues[1].labels
    assert "needs-review" in api.issues[2].labels

    def unverified(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
        entry = cve_entry(handed["cves"][0]["cve_id"], quote=TEXT_A.splitlines()[0])
        entry["evidence_urls"] = handed["cves"][0]["urls"][:1]
        entry["commands"] = [
            {"command": "frobnicate --all", "purpose": "Not in the rules.", "where": "runtime"}
        ]
        return document(entry)

    api2 = MemoryGitHub()
    out2 = _published(tmp_path / "b", api2, plain, answer=unverified)
    assert out2.results[0].status == "success"
    assert "unverified-command" in api2.issues[1].labels
    assert "needs-review" not in api2.issues[1].labels


def test_labels_are_ensured_once_each_before_the_issue_is_made(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path, api, _release("1.2.4"), _release("1.2.5", cve=CVE_B, text=TEXT_B))
    assert api.labels == ["advisory-runbook", "product:nginx"]
    assert api.count("ensure_label") == 2
    names = api.names()
    assert names.index("ensure_label") < names.index("create_issue")


def test_a_new_cve_makes_an_issue_too(tmp_path: Path) -> None:
    api = MemoryGitHub()
    event = cve_event(advisory(CVE_A, text=TEXT_A))
    out = _published(tmp_path, api, event)
    item = out.results[0]
    assert (item.kind, item.status, item.action) == ("new_cve", "success", "created")
    assert item.event_key == f"nginx:cve:{CVE_A}"
    assert (
        _first_lines(api.issues[1].body)[0]
        == f"<!-- advisory-runbook:event_key=nginx:cve:{CVE_A} -->"
    )


def test_the_issue_carries_a_mark_for_each_advisory_of_the_release(tmp_path: Path) -> None:
    api = MemoryGitHub()
    event = release_event(advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B))
    _published(tmp_path, api, event)
    first, second = event.advisories
    assert _first_lines(api.issues[1].body)[1:] == [
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->",
        f"<!-- advisory-runbook:advisory=nginx:{CVE_B} -->",
        markers.content_mark("nginx", CVE_A, first.content_hash()),
        markers.content_mark("nginx", CVE_B, second.content_hash()),
    ]


# ---------------------------------------------------------------------------
# not twice
# ---------------------------------------------------------------------------


def test_the_issues_are_listed_by_label_with_closed_ones_and_no_search(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path, api, _release())
    listing = [kw for name, _, kw in api.calls if name == "list_issues"]
    assert listing == [{"label": "advisory-runbook", "state": "all"}]
    assert not any("search" in name for name in api.names())


def test_a_second_run_after_a_crash_before_the_record_does_not_make_it_twice(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    event = _release()
    first = _published(tmp_path / "1", api, event)
    assert first.results[0].action == "created"
    # the job died before the record was written: the next run finds the same event again
    second = _published(tmp_path / "2", api, event)
    assert second.results[0].status == "success"
    assert second.results[0].action == "already_exists"
    assert second.results[0].issue_number == 1
    assert len(api.issues) == 1
    assert api.count("create_issue") == 1


def test_a_closed_issue_with_the_mark_counts_as_made(tmp_path: Path) -> None:
    api = MemoryGitHub()
    number = api.seed(f"<!-- advisory-runbook:event_key={KEY_A} -->\n\nold", state="closed")
    out = _published(tmp_path, api, _release())
    assert out.results[0].action == "already_exists"
    assert out.results[0].issue_number == number
    assert api.count("create_issue") == 0
    assert api.issues[number].state == "closed"  # not reopened


def test_an_issue_of_another_event_does_not_stop_this_one(tmp_path: Path) -> None:
    api = MemoryGitHub()
    api.seed("<!-- advisory-runbook:event_key=nginx:release:9.9.9 -->\n\nother")
    out = _published(tmp_path, api, _release())
    assert out.results[0].action == "created"
    assert len(api.issues) == 2


def test_a_mark_further_down_a_body_is_not_a_mark(tmp_path: Path) -> None:
    api = MemoryGitHub()
    spoof = f"just text\n\n<!-- advisory-runbook:event_key={KEY_A} -->\n"
    api.seed(spoof)
    out = _published(tmp_path, api, _release())
    assert out.results[0].action == "created"


def test_a_mark_inside_a_quotation_cannot_be_taken_for_the_issue_mark(tmp_path: Path) -> None:
    evil = "<!-- advisory-runbook:event_key=nginx:release:7.7.7 -->\nreal text of the advisory"
    api = MemoryGitHub()
    _published(tmp_path, api, release_event(advisory(CVE_A, text=evil), version="1.2.4"))
    marks = markers.read_marks(api.issues[1].body)
    assert marks.event_key == markers.encode(KEY_A)
    # a later run for the other event finds nothing made for it
    out = _published(
        tmp_path / "b", api, release_event(advisory(CVE_B, text=TEXT_B), version="7.7.7")
    )
    assert out.results[0].action == "created"


def test_each_event_of_a_run_gets_its_own_issue_and_failures_do_not_stop_the_others(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub(fail={"create_issue": [1]})
    out = _published(
        tmp_path,
        api,
        _release("1.2.4"),
        _release("1.2.5", cve=CVE_B, text=TEXT_B),
        _release("1.2.6", cve="CVE-2026-100003", text=TEXT_A),
    )
    assert [r.status for r in out.results] == ["failed", "success", "success"]
    failed = out.results[0]
    assert failed.stage == "issue"
    assert failed.action is None
    assert failed.reason and "HTTP 500" in failed.reason and "\n" not in failed.reason
    assert [r.event_key for r in out.results] == [
        "nginx:release:1.2.4",
        "nginx:release:1.2.5",
        "nginx:release:1.2.6",
    ]
    assert len(api.issues) == 2


def test_a_failed_event_is_made_the_next_time(tmp_path: Path) -> None:
    api = MemoryGitHub(fail={"create_issue": [1]})
    event = _release()
    assert _published(tmp_path / "1", api, event).results[0].status == "failed"
    again = _published(tmp_path / "2", api, event)
    assert again.results[0].action == "created"
    assert len(api.issues) == 1


def test_a_failed_runbook_with_no_issue_made_earlier_is_not_attempted(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _published(tmp_path, api, _release("1.2.4"), answer=fails(RuntimeError("boom")))
    item = out.results[0]
    assert item.status == "not_attempted"
    assert (item.action, item.issue_number, item.issue_url, item.stage, item.reason) == (
        None,
        None,
        None,
        None,
        None,
    )
    # the list was read to look for it; nothing was written
    assert api.names() == ["list_issues"]


def test_a_failed_runbook_is_done_when_an_issue_was_made_for_it_earlier(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _release("1.2.4"))
    out = _published(tmp_path / "2", api, _release("1.2.4"), answer=fails(RuntimeError("boom")))
    item = out.results[0]
    assert (item.status, item.action, item.issue_number) == ("success", "already_exists", 1)
    assert api.count("create_issue") == 1


def test_an_event_with_no_entry_in_the_runbook_result_is_looked_up_all_the_same(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    manual = _release("1.2.4")
    other = _release("1.2.5", cve=CVE_B, text=TEXT_B)
    _published(tmp_path / "1", api, manual)  # made by hand, say: a manual run
    report, result, _ = build(tmp_path / "2", manual, other)
    only_other = RunbookResult(lang="ja", exit_code=0, results=(result.results[1],))
    out = publish_events(report, only_other, api=api, lang="ja")
    assert [(r.event_key, r.status, r.action) for r in out.results] == [
        ("nginx:release:1.2.4", "success", "already_exists"),
        ("nginx:release:1.2.5", "success", "created"),
    ]
    assert out.results[0].issue_number == 1
    nothing = RunbookResult(lang="ja", exit_code=0, results=())
    third = publish_events(report, nothing, api=api, lang="ja")
    assert [r.status for r in third.results] == ["success", "success"]
    assert [r.action for r in third.results] == ["already_exists", "already_exists"]
    assert api.count("create_issue") == 2


def test_a_new_cve_is_done_when_an_issue_already_carries_its_advisory(tmp_path: Path) -> None:
    api = MemoryGitHub()
    number = api.seed(
        f"<!-- advisory-runbook:event_key={KEY_A} -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n\nrelease issue"
    )
    out = _published(tmp_path, api, cve_event(advisory(CVE_A, text=TEXT_A)))
    item = out.results[0]
    assert (item.kind, item.status, item.action, item.issue_number) == (
        "new_cve",
        "success",
        "already_exists",
        number,
    )
    assert api.count("create_issue") == 0


def test_a_new_cve_is_not_done_by_the_issue_of_an_update_alone(tmp_path: Path) -> None:
    """An update-only issue holds a note of what changed, not the runbook of the advisory."""
    api = MemoryGitHub()
    api.seed(
        f"<!-- advisory-runbook:event_key=nginx:update:{CVE_A} -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n\nnote",
        labels=("advisory-runbook", "advisory-update"),
    )
    out = _published(tmp_path, api, cve_event(advisory(CVE_A, text=TEXT_A)))
    assert out.results[0].action == "created"


def test_a_new_release_is_not_taken_for_done_by_the_mark_of_one_of_its_advisories(
    tmp_path: Path,
) -> None:
    """Only a ``new_cve`` also counts the advisory mark; a release is told by its own mark."""
    api = MemoryGitHub()
    api.seed(
        "<!-- advisory-runbook:event_key=nginx:release:1.2.3 -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n\nother release"
    )
    out = _published(tmp_path, api, _release("1.2.4"))
    assert out.results[0].action == "created"


def test_an_update_whose_note_failed_is_done_when_it_was_posted_earlier(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "0", api, _release())
    _published(tmp_path / "1", api, _update())
    report, result, _ = build(tmp_path / "2", _update())
    failed = result.results[0].model_copy(
        update={"status": "failed", "markdown_path": None, "stage": "render", "reason": "x"}
    )
    out = publish_events(
        report, RunbookResult(lang="ja", exit_code=4, results=(failed,)), api=api, lang="ja"
    )
    assert (out.results[0].status, out.results[0].action) == ("success", "comment_exists")
    other = _update(severity=Severity.LOW)
    report2, result2, _ = build(tmp_path / "3", other)
    failed2 = result2.results[0].model_copy(
        update={"status": "failed", "markdown_path": None, "stage": "render", "reason": "x"}
    )
    out2 = publish_events(
        report2, RunbookResult(lang="ja", exit_code=4, results=(failed2,)), api=api, lang="ja"
    )
    assert out2.results[0].status == "not_attempted"
    assert api.count("create_comment") == 1


def test_an_update_issue_of_the_update_alone_is_found_for_a_failed_note(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _update())
    out = publish_events(
        build(tmp_path / "2", _update())[0],
        RunbookResult(lang="ja", exit_code=0, results=()),
        api=api,
        lang="ja",
    )
    assert (out.results[0].status, out.results[0].action) == ("success", "update_issue_exists")


def test_the_issue_index_reads_the_list_once_and_answers_with_the_issue(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _release("1.2.4"))
    index = IssueIndex(MemoryGitHub())  # a different api: nothing is there
    assert index.find_existing(_release("1.2.4")) is None
    shared = IssueIndex(api)
    api.calls.clear()
    found = shared.find_existing(_release("1.2.4"))
    assert found is not None and found.number == 1
    assert shared.find_existing(_release("1.2.9")) is None
    assert shared.find_existing(cve_event(advisory(CVE_A, text=TEXT_A))) is not None
    assert api.count("list_issues") == 1  # read once, however many questions


def test_a_shared_index_is_used_by_publish_events_without_reading_the_list_again(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    index = IssueIndex(api)
    assert index.find_existing(_release("1.2.4")) is None
    report, result, _ = build(tmp_path, _release("1.2.4"))
    out = publish_events(report, result, api=api, lang="ja", index=index)
    assert out.results[0].action == "created"
    assert api.count("list_issues") == 1
    assert index.find_existing(_release("1.2.4")) is not None  # the new issue is in the list


def test_the_title_of_an_issue_is_public() -> None:
    from advisory_runbook.issues import issue_title

    assert (
        issue_title(_release(), "en") == "[advisory-runbook] nginx 1.2.4 security release (1 CVE)"
    )


def test_no_event_means_no_call(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _published(tmp_path, api)
    assert out.results == ()
    assert api.calls == []


def test_a_runbook_file_that_cannot_be_read_fails_that_event(tmp_path: Path) -> None:
    api = MemoryGitHub()
    report, result, _ = build(
        tmp_path, _release("1.2.4"), _release("1.2.5", cve=CVE_B, text=TEXT_B)
    )
    Path(result.results[0].markdown_path or "").unlink()
    out = publish_events(report, result, api=api, lang="ja")
    assert [r.status for r in out.results] == ["failed", "success"]
    assert out.results[0].stage == "issue"
    assert "could not read the runbook file" in (out.results[0].reason or "")


def test_a_result_that_does_not_belong_to_the_report_is_refused(tmp_path: Path) -> None:
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _release("1.2.4"))
    other, _, _ = build(tmp_path / "b", _release("1.2.5", cve=CVE_B, text=TEXT_B))
    with pytest.raises(ValueError):  # an entry for an event that is not in the report
        publish_events(other, result, api=api, lang="ja")
    wrong_kind = result.results[0].model_copy(update={"kind": "new_cve"})
    with pytest.raises(ValueError):
        publish_events(
            report, RunbookResult(lang="ja", exit_code=0, results=(wrong_kind,)), api=api, lang="ja"
        )
    assert api.calls == []


def test_a_reason_never_holds_more_than_one_line(tmp_path: Path) -> None:
    class Noisy(MemoryGitHub):
        def create_issue(self, **kw: Any) -> Any:
            raise GitHubError("line one\nline two   with   spaces")

    out = _published(tmp_path, Noisy(), _release())
    assert out.results[0].reason == "line one line two with spaces"


def test_an_unexpected_error_fails_the_event_without_its_text(tmp_path: Path) -> None:
    class Broken(MemoryGitHub):
        def create_issue(self, **kw: Any) -> Any:
            raise KeyError("token-value-should-not-appear")

    out = _published(tmp_path, Broken(), _release())
    assert out.results[0].status == "failed"
    assert out.results[0].reason == "unexpected error: KeyError"


def test_the_result_is_written_as_publish_json(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _published(tmp_path, api, _release())
    data = json.loads(out.model_dump_json())
    assert data["schema_version"] == 1
    assert data["notifications"] == []
    assert data["results"][0] == {
        "event_key": KEY_A,
        "kind": "new_release",
        "product": "nginx",
        "status": "success",
        "action": "created",
        "issue_number": 1,
        "issue_url": "https://github.test/o/r/issues/1",
        "comment_urls": [],
        "caught_up_urls": [],
        "stage": None,
        "reason": None,
    }
    assert PublishResult.model_validate_json(out.model_dump_json()) == out


def test_a_manual_release_has_the_event_key_of_the_scheduled_one(tmp_path: Path) -> None:
    """``release`` reports a ``new_release`` event like ``check`` does, so the same key is made and
    a scheduled run finds the issue that a manual run made."""
    from advisory_runbook.events import Report

    scheduled, _, _ = build(tmp_path / "a", _release())
    manual = scheduled.model_copy(update={"mode": "release"})
    assert isinstance(manual, Report)
    api = MemoryGitHub()
    report, result, _ = build(tmp_path / "b", *manual.events)
    first = publish_events(
        manual.model_copy(update={"events": report.events}), result, api=api, lang="ja"
    )
    again = _published(tmp_path / "c", api, *scheduled.events)
    assert first.results[0].event_key == again.results[0].event_key == KEY_A
    assert again.results[0].action == "already_exists"


# ---------------------------------------------------------------------------
# updates
# ---------------------------------------------------------------------------


def _update(adv_id: str = CVE_A, *, severity: Severity = Severity.CRITICAL) -> AdvisoryUpdate:
    """An update whose advisory differs in content (so in hash) with ``severity``."""
    adv = advisory(adv_id, text=TEXT_A, severity=severity)
    return AdvisoryUpdate(
        product=adv.product,
        advisory=adv,
        changes=(FieldChange(field="severity", old="high", new=severity.value),),
        release_versions=("1.2.4",),
        series=(SERIES,),
    )


def test_an_update_is_a_comment_on_the_issue_of_the_advisory(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _release())
    out = _published(tmp_path / "2", api, _update())
    item = out.results[0]
    assert (item.kind, item.status, item.action) == ("advisory_update", "success", "commented")
    assert item.event_key == f"nginx:update:{CVE_A}"
    assert item.issue_number == 1
    assert len(item.comment_urls) == 1
    comments = api.comments_of(1)
    assert len(comments) == 1
    value = markers.update_value("nginx", CVE_A, _update().advisory.content_hash())
    assert comments[0].body.split("\n")[0] == f"<!-- advisory-runbook:update={value} -->"
    assert "## アドバイザリの更新" in comments[0].body
    assert item.comment_urls == (comments[0].html_url,)
    assert len(api.issues) == 1


def test_the_same_update_is_not_commented_twice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _release())
    _published(tmp_path / "2", api, _update())
    again = _published(tmp_path / "3", api, _update())
    assert again.results[0].action == "comment_exists"
    assert again.results[0].issue_number == 1
    assert len(api.comments_of(1)) == 1
    assert api.count("create_comment") == 1


def test_another_update_of_the_same_advisory_is_a_new_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _release())
    _published(tmp_path / "2", api, _update(severity=Severity.CRITICAL))
    other = _published(tmp_path / "3", api, _update(severity=Severity.MEDIUM))
    assert other.results[0].action == "commented"
    assert len(api.comments_of(1)) == 2


def test_a_closed_issue_gets_the_comment_and_stays_closed(tmp_path: Path) -> None:
    api = MemoryGitHub()
    number = api.seed(
        f"<!-- advisory-runbook:event_key={KEY_A} -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n\nold",
        state="closed",
    )
    out = _published(tmp_path, api, _update())
    assert out.results[0].action == "commented"
    assert out.results[0].issue_number == number
    assert api.issues[number].state == "closed"
    assert api.count("update_issue") == 0
    assert api.count("create_issue") == 0


def test_an_update_with_no_issue_for_its_advisory_makes_an_update_issue(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _published(tmp_path, api, _update())
    item = out.results[0]
    assert (item.status, item.action) == ("success", "update_issue_created")
    issue = api.issues[item.issue_number or 0]
    assert issue.title == f"[advisory-runbook] nginx アドバイザリ {CVE_A} の更新"
    assert issue.labels == ("advisory-runbook", "product:nginx", "advisory-update")
    value = markers.update_value("nginx", CVE_A, _update().advisory.content_hash())
    assert _first_lines(issue.body) == [
        f"<!-- advisory-runbook:event_key=nginx:update:{CVE_A} -->",
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->",
        f"<!-- advisory-runbook:update={value} -->",
    ]
    assert api.comments_of(issue.number) == []


def test_the_update_issue_is_not_made_twice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _update())
    again = _published(tmp_path / "2", api, _update())
    assert again.results[0].action == "update_issue_exists"
    assert len(api.issues) == 1
    assert api.count("create_comment") == 0


def test_a_later_update_goes_to_the_update_issue_as_a_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _published(tmp_path / "1", api, _update(severity=Severity.CRITICAL))
    later = _published(tmp_path / "2", api, _update(severity=Severity.MEDIUM))
    assert later.results[0].action == "commented"
    assert len(api.issues) == 1
    assert len(api.comments_of(1)) == 1


def test_a_failed_comment_is_posted_the_next_time(tmp_path: Path) -> None:
    api = MemoryGitHub(fail={"create_comment": [1]})
    _published(tmp_path / "0", api, _release())
    first = _published(tmp_path / "1", api, _update())
    assert first.results[0].status == "failed"
    assert first.results[0].stage == "issue"
    again = _published(tmp_path / "2", api, _update())
    assert again.results[0].action == "commented"
    assert len(api.comments_of(1)) == 1


def test_an_update_of_an_advisory_that_lost_its_issue_marks_is_not_dropped(tmp_path: Path) -> None:
    api = MemoryGitHub()
    api.seed(f"<!-- advisory-runbook:superseded={KEY_A} -->\n\nreplaced")
    out = _published(tmp_path, api, _update())
    assert out.results[0].action == "update_issue_created"


def test_the_update_comment_and_the_release_issue_in_one_report(tmp_path: Path) -> None:
    api = MemoryGitHub()
    seeded = _published(tmp_path / "0", api, _release("1.2.4"))
    assert seeded.results[0].action == "created"
    out = _published(tmp_path / "1", api, _update(), _release("1.2.5", cve=CVE_B, text=TEXT_B))
    assert [r.action for r in out.results] == ["commented", "created"]
    assert api.count("list_issues") == 2  # once per run, not once per event


# make the unused imports of this file count
_ = (NewCve, cve_event)
