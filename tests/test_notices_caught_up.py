"""An update comment written to bring an existing Issue up to date is told about.

A run that made an Issue and stopped before the record moved finds the Issue again; if the
advisory changed in between, the change is written as an update comment on it (``action`` stays
``already_exists``). That comment is a write like any update comment, so the notice of the kind
``update_commented`` goes to every destination, once. Nothing is sent when nothing was written,
and a comment that could not be written is a failure, not a notice.

Whether the notice says "needs review" follows one rule: the runbook made in this run says so, and
when this run made no runbook for the event the notice says yes, because the Issue carries a
runbook built from an earlier text of the advisory.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from advisory_runbook.events import NewRelease, Report
from advisory_runbook.issues import PublishResult, publish_events
from advisory_runbook.issues.model import PublishItem
from advisory_runbook.models import Product, Severity
from advisory_runbook.notices import issue_notices, send_notice
from advisory_runbook.runbook.pipeline import Lang, RunbookResult
from tests.factories import advisory
from tests.fake_webhook import FakeWebhook
from tests.issue_helpers import build
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import NOW, release_event, report_of, update_event
from tests.scheduled_helpers import hook_notifiers

CVE_A = "CVE-2026-100001"
EMPTY = RunbookResult(lang="en", exit_code=0, results=())


@pytest.fixture
def hook() -> Iterator[FakeWebhook]:
    with FakeWebhook() as receiver:
        yield receiver


def _release(severity: Severity) -> NewRelease:
    return release_event(advisory(CVE_A, severity=severity))


def _made(tmp_path: Path, api: MemoryGitHub, event: NewRelease, lang: Lang = "en") -> None:
    report, result, _ = build(tmp_path, event, lang=lang)
    publish_events(report, result, api=api, lang=lang)


def _lookup(
    api: MemoryGitHub, event: NewRelease, lang: Lang = "en"
) -> tuple[Report, PublishResult]:
    report = report_of(event)
    return report, publish_events(report, EMPTY, api=api, lang=lang)


def _notices(report: Report, publish: PublishResult, lang: Lang = "en") -> list[str]:
    return [n.kind for n in issue_notices(report, publish, EMPTY, lang=lang, now=NOW)]


def test_a_change_written_on_an_existing_issue_gives_an_update_commented_notice(
    tmp_path: Path, hook: FakeWebhook
) -> None:
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH))
    report, publish = _lookup(api, _release(Severity.CRITICAL))
    (item,) = publish.results
    assert item.action == "already_exists"  # what the record of done events depends on
    assert len(item.caught_up_urls) == 1 and item.caught_up_urls == item.comment_urls

    (notice,) = issue_notices(report, publish, EMPTY, lang="en", now=NOW)
    assert notice.kind == "update_commented"
    assert notice.issue_url == item.issue_url
    assert notice.event_key == item.event_key
    assert notice.needs_review is True  # no runbook was made in this run

    records = send_notice(hook_notifiers(hook), notice)
    assert [(r.target, r.kind, r.status) for r in records] == [
        ("slack", "update_commented", "sent"),
        ("generic", "update_commented", "sent"),
    ]
    assert len(hook.requests_to("/slack")) == 1
    (generic,) = hook.requests_to("/generic")
    assert generic.json()["kind"] == "update_commented"
    assert generic.json()["schema_version"] == 1


def test_an_unchanged_advisory_gives_no_notice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH))
    report, publish = _lookup(api, _release(Severity.HIGH))
    (item,) = publish.results
    assert (item.action, item.comment_urls, item.caught_up_urls) == ("already_exists", (), ())
    assert _notices(report, publish) == []


def test_the_same_change_found_again_gives_no_second_notice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH))
    changed = _release(Severity.CRITICAL)
    first_report, first = _lookup(api, changed)
    assert _notices(first_report, first) == ["update_commented"]
    again_report, again = _lookup(api, changed)
    assert again.results[0].caught_up_urls == ()
    assert _notices(again_report, again) == []


def test_a_comment_that_cannot_be_written_is_a_failure_and_gives_no_notice(
    tmp_path: Path,
) -> None:
    api = MemoryGitHub(fail={"create_comment": [1]})
    _made(tmp_path, api, _release(Severity.HIGH))
    report, publish = _lookup(api, _release(Severity.CRITICAL))
    (item,) = publish.results
    assert item.status == "failed" and item.caught_up_urls == ()
    assert _notices(report, publish) == []
    # the next run writes it and tells about it, once
    next_report, done = _lookup(api, _release(Severity.CRITICAL))
    assert _notices(next_report, done) == ["update_commented"]


def test_two_changed_advisories_of_one_release_are_one_notice(tmp_path: Path) -> None:
    api = MemoryGitHub()
    other = "CVE-2026-100002"
    first = (advisory(CVE_A, severity=Severity.HIGH), advisory(other, severity=Severity.HIGH))
    _made(tmp_path, api, release_event(*first))
    now = (advisory(CVE_A, severity=Severity.CRITICAL), advisory(other, severity=Severity.CRITICAL))
    report, publish = _lookup(api, release_event(*now))
    (item,) = publish.results
    assert len(item.caught_up_urls) == 2
    assert _notices(report, publish) == ["update_commented"]


def test_a_part_added_to_a_text_that_had_stopped_gives_no_notice(tmp_path: Path) -> None:
    # comment urls that are not caught-up comments do not make a notice
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH))
    report, publish = _lookup(api, _release(Severity.HIGH))
    (item,) = publish.results
    padded = PublishItem.model_validate(
        {**item.model_dump(), "comment_urls": ("https://example.test/c/1",)}
    )
    assert padded.caught_up_urls == ()
    assert _notices(report, PublishResult(results=(padded,))) == []


def test_caught_up_comments_must_be_among_the_comment_urls_of_an_already_there_success() -> None:
    base = {
        "event_key": "nginx:release:1.2.4",
        "kind": "new_release",
        "product": Product.NGINX,
        "status": "success",
        "issue_number": 1,
        "issue_url": "https://example.test/i/1",
        "comment_urls": ("https://example.test/c/1",),
        "caught_up_urls": ("https://example.test/c/1",),
    }
    PublishItem.model_validate({**base, "action": "already_exists"})
    with pytest.raises(ValueError, match="caught-up"):
        PublishItem.model_validate({**base, "action": "created"})
    with pytest.raises(ValueError, match="caught-up"):
        PublishItem.model_validate(
            {**base, "action": "already_exists", "caught_up_urls": ("https://example.test/c/2",)}
        )
    with pytest.raises(ValueError, match="caught-up"):
        PublishItem.model_validate(
            {
                **{k: v for k, v in base.items() if k not in ("issue_number", "issue_url")},
                "status": "failed",
                "stage": "issue",
                "reason": "x",
            }
        )


def test_a_caught_up_change_says_needs_review_in_both_languages(
    tmp_path: Path, hook: FakeWebhook
) -> None:
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH), lang="ja")
    report, publish = _lookup(api, _release(Severity.CRITICAL), lang="ja")
    (notice,) = issue_notices(report, publish, EMPTY, lang="ja", now=NOW)
    send_notice(hook_notifiers(hook), notice)
    (generic,) = hook.requests_to("/generic")
    assert generic.json()["needs_review"] is True
    (slack,) = hook.requests_to("/slack")
    assert "要確認: あり" in slack.json()["text"]
    assert "要確認: なし" not in slack.json()["text"]


def test_an_update_comment_with_no_runbook_made_says_needs_review(tmp_path: Path) -> None:
    api = MemoryGitHub()
    _made(tmp_path, api, _release(Severity.HIGH))
    event = update_event(advisory(CVE_A, severity=Severity.CRITICAL))
    report, made, _ = build(tmp_path / "update", event)
    publish = publish_events(report, made, api=api, lang="ja")
    (item,) = publish.results
    assert (item.kind, item.action) == ("advisory_update", "commented")
    # the comment was written, but the result of the runbook step holds nothing for the event
    (notice,) = issue_notices(report, publish, EMPTY, lang="en", now=NOW)
    assert notice.kind == "update_commented"
    assert notice.needs_review is True


@pytest.mark.parametrize("built_says", [True, False])
def test_a_notice_with_a_runbook_made_in_this_run_follows_that_runbook(
    tmp_path: Path, built_says: bool
) -> None:
    api = MemoryGitHub()
    event = _release(Severity.HIGH)
    report, result, _ = build(tmp_path, event)
    (made,) = result.results
    result = result.model_copy(
        update={"results": (made.model_copy(update={"needs_review": built_says}),)}
    )
    publish = publish_events(report, result, api=api, lang="ja")
    (notice,) = issue_notices(report, publish, result, lang="ja", now=NOW)
    assert notice.kind == "issue_created"
    assert notice.needs_review is built_says
