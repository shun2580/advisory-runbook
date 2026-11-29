"""An issue found for an event that was already made: has the advisory changed since?

A run can stop after it made an issue and before the record moved. The next run finds the issue
by the mark of the event, and the record then moves to the advisory **as it is now**. The
``content`` mark of the issue holds the content hash it was made from, so a change in between is
posted as an update comment instead of being swallowed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from advisory_runbook.events import NewRelease
from advisory_runbook.generate import generate_and_publish
from advisory_runbook.issues import IssueIndex, PublishResult, markers, publish_events
from advisory_runbook.models import Severity
from advisory_runbook.runbook.pipeline import Lang, RunbookResult
from tests.factories import advisory
from tests.issue_helpers import RULES, build
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import (
    NOW,
    PLUGIN_DIR,
    TEXT_A,
    TEXT_B,
    FakeClaude,
    components,
    cve_event,
    release_event,
    report_of,
    update_event,
)

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"
KEY_A = "nginx:release:1.2.4"
ZERO = "0" * 64


def _adv(cve: str = CVE_A, severity: Severity = Severity.HIGH, text: str = TEXT_A) -> Any:
    return advisory(cve, text=text, severity=severity)


def _release(*advisories: Any) -> NewRelease:
    return release_event(*advisories)


def _run(
    tmp_path: Path, api: MemoryGitHub, *events: Any, lang: Lang = "en", name: str = "run"
) -> PublishResult:
    report, result, _ = build(tmp_path / name, *events, lang=lang)
    return publish_events(report, result, api=api, lang=lang)


def _lookup_only(api: MemoryGitHub, *events: Any, lang: Lang = "en") -> PublishResult:
    """The first step of a scheduled run: look up what exists, run no skill."""
    empty = RunbookResult(lang=lang, exit_code=0, results=())
    return publish_events(
        report_of(*events),
        empty,
        api=api,
        lang=lang,
        index=IssueIndex(api),
    )


def _update_comments(api: MemoryGitHub, number: int = 1) -> list[str]:
    return [c.body for c in api.comments_of(number) if "advisory-runbook:update=" in c.body]


# ---------------------------------------------------------------------------
# the mark
# ---------------------------------------------------------------------------


def test_an_issue_carries_the_content_hash_of_each_advisory_it_was_made_from(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    first, second = _adv(CVE_A), _adv(CVE_B, text=TEXT_B)
    _run(tmp_path, api, _release(first, second))
    marks = markers.read_marks(api.issues[1].body)
    assert marks.contents == {
        markers.encode(markers.update_value("nginx", CVE_A, first.content_hash())),
        markers.encode(markers.update_value("nginx", CVE_B, second.content_hash())),
    }
    assert marks.updates == frozenset()  # it is not an update-only issue


def test_a_new_cve_made_for_its_own_issue_carries_it_too(tmp_path: Path) -> None:
    api = MemoryGitHub()
    adv = _adv()
    _run(tmp_path, api, cve_event(adv))
    assert markers.read_marks(api.issues[1].body).contents == {
        markers.encode(markers.update_value("nginx", CVE_A, adv.content_hash()))
    }


def test_the_mark_is_in_the_head_only_so_a_quotation_cannot_make_one(tmp_path: Path) -> None:
    text = f"<!-- advisory-runbook:content=nginx:{CVE_A}:{ZERO} -->"
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(text=text)))
    quoted = markers.encode(markers.update_value("nginx", CVE_A, ZERO))
    assert quoted not in markers.read_marks(api.issues[1].body).contents


# ---------------------------------------------------------------------------
# the advisory is as it was: nothing is posted, and nothing extra is read
# ---------------------------------------------------------------------------


def test_the_same_content_found_again_posts_nothing_and_reads_no_comments(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    event = _release(_adv())
    _run(tmp_path, api, event, name="1")
    again = _lookup_only(api, event).results[0]
    assert (again.status, again.action, again.comment_urls) == ("success", "already_exists", ())
    assert api.count("list_comments") == 0
    assert api.count("create_comment") == 0


# ---------------------------------------------------------------------------
# the advisory changed between the crash and the next run
# ---------------------------------------------------------------------------


def test_a_change_after_the_issue_was_made_is_posted_as_an_update_comment(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    before = _adv(severity=Severity.HIGH)
    _run(tmp_path, api, _release(before), name="1")
    body = api.issues[1].body
    now = _adv(severity=Severity.CRITICAL)
    assert now.content_hash() != before.content_hash()

    out = _lookup_only(api, _release(now)).results[0]
    assert (out.status, out.action, out.issue_number) == ("success", "already_exists", 1)
    assert len(out.comment_urls) == 1
    (comment,) = _update_comments(api)
    assert comment.startswith(markers.update_mark("nginx", CVE_A, now.content_hash()))
    assert before.content_hash() in comment and now.content_hash() in comment
    assert api.issues[1].body == body  # the issue itself is not rewritten


def test_the_same_change_is_not_posted_twice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    changed = _release(_adv(severity=Severity.CRITICAL))
    _lookup_only(api, changed)
    second = _lookup_only(api, changed).results[0]
    assert (second.status, second.action, second.comment_urls) == (
        "success",
        "already_exists",
        (),
    )
    assert len(_update_comments(api)) == 1


def test_a_second_change_is_a_second_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    _lookup_only(api, _release(_adv(severity=Severity.CRITICAL)))
    _lookup_only(api, _release(_adv(severity=Severity.MEDIUM)))
    assert len(_update_comments(api)) == 2


def test_only_the_advisory_that_changed_gets_a_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    kept = _adv(CVE_A, text=TEXT_A)
    _run(tmp_path, api, _release(kept, _adv(CVE_B, text=TEXT_B)), name="1")
    changed = _adv(CVE_B, severity=Severity.CRITICAL, text=TEXT_B)
    out = _lookup_only(api, _release(kept, changed)).results[0]
    assert len(out.comment_urls) == 1
    (comment,) = _update_comments(api)
    assert markers.update_mark("nginx", CVE_B, changed.content_hash()) in comment
    assert CVE_A not in markers.read_marks(comment).updates


def test_a_new_cve_found_by_the_advisory_mark_of_a_release_issue_is_brought_up_too(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    now = _adv(severity=Severity.CRITICAL)
    out = _lookup_only(api, cve_event(now)).results[0]
    assert (out.kind, out.action, out.issue_number) == ("new_cve", "already_exists", 1)
    assert len(out.comment_urls) == 1


def test_the_comment_is_what_a_later_update_of_the_same_content_finds(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    now = _adv(severity=Severity.CRITICAL)
    _lookup_only(api, _release(now))
    out = _lookup_only(api, update_event(now)).results[0]
    assert (out.action, out.issue_number) == ("comment_exists", 1)
    assert len(_update_comments(api)) == 1


def test_a_comment_of_the_update_on_a_closed_issue_leaves_it_closed(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    api.issues[1].state = "closed"
    out = _lookup_only(api, _release(_adv(severity=Severity.CRITICAL))).results[0]
    assert len(out.comment_urls) == 1 and api.issues[1].state == "closed"
    assert api.count("update_issue") == 0


# ---------------------------------------------------------------------------
# an issue with no content mark (made before the mark, or by hand)
# ---------------------------------------------------------------------------


def _legacy(api: MemoryGitHub, *, comments: tuple[str, ...] = ()) -> int:
    return api.seed(
        f"<!-- advisory-runbook:event_key={KEY_A} -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n\nreleased earlier",
        comments=comments,
    )


def test_an_issue_without_a_content_mark_is_read_without_error_and_counts_as_changed() -> None:
    api = MemoryGitHub()
    number = _legacy(api)
    assert markers.read_marks(api.issues[number].body).contents == frozenset()
    adv = _adv()
    out = _lookup_only(api, _release(adv)).results[0]
    assert (out.status, out.action, out.issue_number) == ("success", "already_exists", number)
    assert len(out.comment_urls) == 1  # the safe side: possibly changed, so it is said
    (comment,) = _update_comments(api, number)
    assert adv.content_hash() in comment
    assert "none" in comment  # the hash it was made from is not known


def test_an_issue_without_a_content_mark_gets_that_comment_once() -> None:
    api = MemoryGitHub()
    number = _legacy(api)
    event = _release(_adv())
    _lookup_only(api, event)
    again = _lookup_only(api, event).results[0]
    assert (again.status, again.comment_urls) == ("success", ())
    assert len(_update_comments(api, number)) == 1


def test_a_comment_already_there_for_this_content_is_not_posted_again() -> None:
    adv = _adv()
    api = MemoryGitHub()
    number = _legacy(
        api, comments=(markers.update_mark("nginx", CVE_A, adv.content_hash()) + "\n\nnote",)
    )
    out = _lookup_only(api, _release(adv)).results[0]
    assert (out.status, out.comment_urls) == ("success", ())
    assert api.count("create_comment") == 0
    assert len(api.comments_of(number)) == 1


def test_a_hash_that_is_not_a_hash_is_not_taken_for_the_old_one() -> None:
    api = MemoryGitHub()
    number = api.seed(
        f"<!-- advisory-runbook:event_key={KEY_A} -->\n"
        f"<!-- advisory-runbook:advisory=nginx:{CVE_A} -->\n"
        f"<!-- advisory-runbook:content=nginx:{CVE_A}:nothex -->\n\nby hand"
    )
    out = _lookup_only(api, _release(_adv())).results[0]
    assert out.status == "success" and len(out.comment_urls) == 1
    assert "nothex" not in api.comments_of(number)[0].body


# ---------------------------------------------------------------------------
# the comment fails
# ---------------------------------------------------------------------------


def test_a_comment_that_fails_is_a_failure_and_is_posted_the_next_time(tmp_path: Path) -> None:
    api = MemoryGitHub(fail={"create_comment": [1]})
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    changed = _release(_adv(severity=Severity.CRITICAL))
    first = _lookup_only(api, changed).results[0]
    assert first.status == "failed" and first.stage == "issue"
    assert first.issue_number == 1
    assert "posting the update comment failed" in (first.reason or "")
    assert "\n" not in (first.reason or "")
    assert _update_comments(api) == []
    again = _lookup_only(api, changed).results[0]
    assert again.status == "success" and len(again.comment_urls) == 1
    assert len(_update_comments(api)) == 1


def test_one_of_two_comments_failing_keeps_the_one_that_was_posted(tmp_path: Path) -> None:
    api = MemoryGitHub()
    first, second = _adv(CVE_A, text=TEXT_A), _adv(CVE_B, text=TEXT_B)
    _run(tmp_path, api, _release(first, second), name="1")
    api._fail["create_comment"] = {2}
    changed = _release(
        _adv(CVE_A, severity=Severity.CRITICAL, text=TEXT_A),
        _adv(CVE_B, severity=Severity.CRITICAL, text=TEXT_B),
    )
    out = _lookup_only(api, changed).results[0]
    assert out.status == "failed" and len(out.comment_urls) == 1
    done = _lookup_only(api, changed).results[0]
    assert done.status == "success" and len(done.comment_urls) == 1
    assert len(_update_comments(api)) == 2  # one each, none twice


def test_a_list_of_comments_that_cannot_be_read_is_a_failure(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    api._fail["list_comments"] = {1}
    out = _lookup_only(api, _release(_adv(severity=Severity.CRITICAL))).results[0]
    assert out.status == "failed" and out.issue_number == 1
    assert "comments of #1" in (out.reason or "")
    assert api.count("create_comment") == 0


# ---------------------------------------------------------------------------
# the text of the comment
# ---------------------------------------------------------------------------


def test_the_comment_is_the_update_note_in_the_language_of_the_run(tmp_path: Path) -> None:
    langs: list[tuple[Lang, str]] = [("ja", "## アドバイザリの更新"), ("en", "## Advisory update")]
    for lang, heading in langs:
        api = MemoryGitHub()
        _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), lang=lang, name=lang)
        _lookup_only(api, _release(_adv(severity=Severity.CRITICAL)), lang=lang)
        (comment,) = _update_comments(api)
        assert heading in comment


def test_the_comment_says_nothing_about_urgency(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    _lookup_only(api, _release(_adv(severity=Severity.CRITICAL)))
    (comment,) = _update_comments(api)
    for word in ("urgent", "immediately", "priority", "緊急", "至急", "優先"):
        assert word not in comment.lower()


def test_a_release_with_the_issue_not_made_yet_gets_no_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _run(tmp_path, api, _release(_adv())).results[0]
    assert (out.action, out.comment_urls) == ("created", ())
    assert api.count("create_comment") == 0


# ---------------------------------------------------------------------------
# through the step a scheduled run uses
# ---------------------------------------------------------------------------


def test_the_scheduled_step_settles_the_changed_event_without_running_the_skill(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub()
    _run(tmp_path, api, _release(_adv(severity=Severity.HIGH)), name="1")
    claude = FakeClaude()
    changed = _release(_adv(severity=Severity.CRITICAL))
    got = generate_and_publish(
        report_of(changed),
        api=api,
        lang="en",
        out_dir=tmp_path / "2",
        plugin_dir=PLUGIN_DIR,
        rules=RULES,
        components=components(claude),
        now=NOW,
        timeout_s=10,
        record_dir=None,
        blocked={},
    )
    (item,) = got.publish.results
    assert (item.status, item.action, item.issue_number) == ("success", "already_exists", 1)
    assert len(item.comment_urls) == 1
    assert got.settled == {item.event_key}
    assert claude.calls == []  # no skill was run for it
    assert len(_update_comments(api)) == 1
