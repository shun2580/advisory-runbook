"""The failures Issue: one open Issue, rewritten while failures go on, closed on recovery."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import timedelta
from typing import Literal

import pytest

from advisory_runbook.failures.issue import (
    FAILURE_LABEL,
    FAILURE_MARKER,
    MAX_BODY_CHARS,
    FailureIssueResult,
    failure_issue_notice_title,
    render_failure_body,
    renotify_notice_title,
    sync_failure_issue,
)
from advisory_runbook.failures.model import (
    Failures,
    HumanInfo,
    Observation,
    Observed,
    clear_generation_count,
    empty_failures,
    update_failures,
)
from advisory_runbook.github.api import Comment, GitHubError, Issue
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.models import Product
from advisory_runbook.runbook.header import Lang
from tests.factories import NOW

KEY = "nginx:release:1.30.3"


class MemoryGitHub:
    """An in-memory ``GitHubApi`` that remembers every call (and can fail one on request)."""

    def __init__(self) -> None:
        self.issues: dict[int, Issue] = {}
        self.comments: dict[int, list[Comment]] = {}
        self.labels: set[str] = set()
        self.calls: list[str] = []
        self.fail_on: set[str] = set()

    def _maybe_fail(self, name: str) -> None:
        self.calls.append(name)
        if name in self.fail_on:
            self.fail_on.discard(name)
            raise GitHubError(f"{name} failed (HTTP 500)")

    def add_issue(self, body: str, *, state: Literal["open", "closed"] = "open") -> Issue:
        number = len(self.issues) + 1
        issue = Issue(
            number=number,
            title="t",
            body=body,
            state=state,
            html_url=f"https://github.invalid/o/r/issues/{number}",
            labels=(FAILURE_LABEL,),
        )
        self.issues[number] = issue
        self.comments[number] = []
        return issue

    def list_issues(
        self, *, label: str, state: Literal["open", "closed", "all"] = "all"
    ) -> list[Issue]:
        self._maybe_fail("list_issues")
        return [i for i in self.issues.values() if label in i.labels and state in ("all", i.state)]

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue:
        self._maybe_fail("create_issue")
        issue = self.add_issue(body)
        issue = Issue(issue.number, title, body, "open", issue.html_url, tuple(labels))
        self.issues[issue.number] = issue
        return issue

    def update_issue(
        self,
        number: int,
        *,
        body: str | None = None,
        state: Literal["open", "closed"] | None = None,
    ) -> Issue:
        self._maybe_fail("update_issue")
        old = self.issues[number]
        new = Issue(
            number,
            old.title,
            old.body if body is None else body,
            old.state if state is None else state,
            old.html_url,
            old.labels,
        )
        self.issues[number] = new
        return new

    def list_comments(self, number: int) -> list[Comment]:
        self._maybe_fail("list_comments")
        return list(self.comments[number])

    def create_comment(self, number: int, body: str) -> Comment:
        self._maybe_fail("create_comment")
        c = Comment(id=len(self.comments[number]) + 1, body=body, html_url="https://x.invalid/c")
        self.comments[number].append(c)
        return c

    def ensure_label(self, name: str) -> None:
        self._maybe_fail("ensure_label")
        self.labels.add(name)

    def state(self, number: int) -> str:
        return self.issues[number].state

    def open_issues(self) -> list[Issue]:
        return [i for i in self.issues.values() if i.state == "open"]


def fetch_fail(product: Product = Product.PHP, reason: str = "HTTP 503") -> Observed:
    return Observed(kind="fetch", stage="fetch", reason=reason, product=product)


def runbook_fail(event_key: str = KEY, *, attempted: bool = True) -> Observed:
    return Observed(
        kind="runbook",
        stage="validate",
        reason="check 3: quote not found",
        product=Product.NGINX,
        event_key=event_key,
        attempted=attempted,
        info=HumanInfo(
            version="1.30.3",
            cves=("CVE-2026-1", "CVE-2026-2"),
            urls=("https://example.invalid/adv/1",),
        ),
    )


def record(*failures: Observed, prev: Failures | None = None, at: int = 0) -> Failures:
    obs = Observation(failures=tuple(failures))
    return update_failures(prev or empty_failures(), obs, NOW + timedelta(hours=at)).record


def sync(api: MemoryGitHub, rec: Failures, lang: Lang = "ja", at: int = 0) -> FailureIssueResult:
    return sync_failure_issue(api, rec, NOW + timedelta(hours=at), lang)


# ---- one open Issue ----------------------------------------------------------------------


def test_the_first_failure_creates_one_issue_with_the_label_and_the_marker() -> None:
    api = MemoryGitHub()
    res = sync(api, record(fetch_fail()))
    assert res.action == "created" and res.created
    (issue,) = api.open_issues()
    assert (res.number, res.url) == (issue.number, issue.html_url)
    assert issue.labels == (FAILURE_LABEL,) and FAILURE_LABEL in api.labels
    assert issue.body.startswith(FAILURE_MARKER)
    assert "PHP" in issue.body and "HTTP 503" in issue.body


def test_while_failures_go_on_there_is_one_issue_and_its_body_is_rewritten() -> None:
    api = MemoryGitHub()
    rec = record(fetch_fail())
    sync(api, rec)
    first_body = api.open_issues()[0].body
    for n in range(1, 4):
        rec = record(fetch_fail(), runbook_fail(), prev=rec, at=6 * n)
        res = sync(api, rec, at=6 * n)
        assert res.action == "updated" and not res.created
    (issue,) = api.open_issues()
    assert len(api.issues) == 1
    assert issue.body != first_body and "nginx:release:1.30.3" in issue.body
    assert api.comments[issue.number] == []  # no comment: no new notification


def test_an_unchanged_body_is_not_written_again() -> None:
    api = MemoryGitHub()
    rec = record(fetch_fail())
    sync(api, rec)
    api.calls.clear()
    res = sync(api, rec)  # same record, same time
    assert res.action == "unchanged"
    assert "update_issue" not in api.calls and "create_issue" not in api.calls


def test_recovery_comments_and_closes_and_a_later_failure_makes_a_new_issue() -> None:
    api = MemoryGitHub()
    rec = record(fetch_fail())
    sync(api, rec)
    res = sync(api, record(prev=rec, at=6), at=6)
    assert res.action == "recovered" and res.closed and res.number == 1
    assert api.open_issues() == []
    assert len(api.comments[1]) == 1 and "回復した" in api.comments[1][0].body
    # nothing open, nothing failing: nothing to do
    assert sync(api, empty_failures(), at=12).action == "none"
    # failing again: a new Issue, the closed one stays closed
    again = sync(api, record(fetch_fail(), at=18), at=18)
    assert again.action == "created" and again.number == 2
    assert api.issues[1].state == "closed"


def test_the_recovery_comment_is_not_written_twice_when_closing_failed() -> None:
    api = MemoryGitHub()
    rec = record(fetch_fail())
    sync(api, rec)
    api.fail_on.add("update_issue")  # the close fails after the comment was written
    with pytest.raises(GitHubError):
        sync(api, empty_failures(), at=6)
    assert api.state(1) == "open" and len(api.comments[1]) == 1
    res = sync(api, empty_failures(), at=12)
    assert res.action == "recovered" and api.state(1) == "closed"
    assert len(api.comments[1]) == 1


def test_more_than_one_open_issue_keeps_the_oldest_and_closes_the_rest_with_a_pointer() -> None:
    api = MemoryGitHub()
    api.add_issue(f"{FAILURE_MARKER}\nold body")
    api.add_issue(f"{FAILURE_MARKER}\nsecond")
    api.add_issue(f"{FAILURE_MARKER}\nthird")
    rec = record(fetch_fail())
    res = sync(api, rec)
    assert res.action == "updated" and res.number == 1 and res.merged == (2, 3)
    assert [i.number for i in api.open_issues()] == [1]
    assert "PHP" in api.issues[1].body
    for n in (2, 3):
        assert api.issues[n].state == "closed"
        assert len(api.comments[n]) == 1 and "#1" in api.comments[n][0].body
    assert api.comments[1] == []
    # next run: nothing more to merge
    again = sync(api, rec, at=6)
    assert again.merged == ()


def test_recovery_closes_every_open_failures_issue() -> None:
    api = MemoryGitHub()
    api.add_issue(f"{FAILURE_MARKER}\na")
    api.add_issue(f"{FAILURE_MARKER}\nb")
    res = sync(api, empty_failures())
    assert res.action == "recovered" and api.open_issues() == []
    assert all("回復した" in api.comments[n][0].body for n in (1, 2))


def test_an_issue_with_the_label_but_no_marker_is_left_alone() -> None:
    api = MemoryGitHub()
    api.add_issue("a person's own issue with the label")
    res = sync(api, record(fetch_fail()))
    assert res.action == "created" and res.number == 2
    assert api.issues[1].state == "open" and api.issues[1].body.startswith("a person")
    # and recovery does not close it either
    sync(api, empty_failures(), at=6)
    assert api.issues[1].state == "open" and api.comments[1] == []


def test_a_closed_issue_is_never_reopened_or_rewritten() -> None:
    api = MemoryGitHub()
    api.add_issue(f"{FAILURE_MARKER}\nold", state="closed")
    res = sync(api, record(fetch_fail()))
    assert res.action == "created" and api.issues[1].body.endswith("old")


def test_a_github_error_is_not_swallowed() -> None:
    api = MemoryGitHub()
    api.fail_on.add("create_issue")
    with pytest.raises(GitHubError):
        sync(api, record(fetch_fail()))
    assert api.open_issues() == []
    # the next call creates it
    assert sync(api, record(fetch_fail())).action == "created"


# ---- the body ----------------------------------------------------------------------------


def test_the_body_lists_each_item_with_its_fields() -> None:
    rec = record(fetch_fail(), runbook_fail())
    rec = record(fetch_fail(), runbook_fail(), prev=rec, at=6)
    body = render_failure_body(rec, NOW + timedelta(hours=6), "ja")
    for expected in (
        "製品の取得",
        "手順書の生成",
        "PHP",
        "nginx",
        "`nginx:release:1.30.3`",
        "`validate`",
        "`check 3: quote not found`",
        "2026-11-27 12:00 UTC",  # first failure
        "2026-11-27 18:00 UTC",  # last failure
        "続けて失敗した回数: 2",
        "24 時間の再通知: まだ",
    ):
        assert expected in body, expected


def test_the_body_says_when_the_reminder_was_sent() -> None:
    rec = record(fetch_fail())
    rec = update_failures(rec, Observation((fetch_fail(),)), NOW + timedelta(hours=25)).record
    assert "24 時間の再通知: 済み" in render_failure_body(rec, NOW, "ja")
    assert "24-hour reminder: sent" in render_failure_body(rec, NOW, "en")


def _three_failures() -> Failures:
    rec = empty_failures()
    for n in range(3):
        rec = record(runbook_fail(), prev=rec, at=6 * n)
    return rec


def test_a_needs_human_item_carries_the_sentence_and_the_top_of_the_runbook_ja() -> None:
    body = render_failure_body(_three_failures(), NOW, "ja")
    assert "要人手。手動実行(release)で再試行してください" in body
    for expected in (
        "nginx",
        "`1.30.3`",
        "`CVE-2026-1`",
        "`CVE-2026-2`",
        "<https://example.invalid/adv/1>",
    ):
        assert expected in body, expected
    assert "new_cve" not in body  # a release event: the same key as the manual run


def test_a_needs_human_item_carries_the_sentence_and_the_top_of_the_runbook_en() -> None:
    body = render_failure_body(_three_failures(), NOW, "en")
    assert "Needs a human. Retry with the manual run (release)." in body
    assert "`1.30.3`" in body and "<https://example.invalid/adv/1>" in body


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_a_needs_human_new_cve_says_the_manual_run_has_another_key(lang: Lang) -> None:
    cve_key = "nginx:cve:CVE-2026-1"
    rec = empty_failures()
    for n in range(3):
        rec = record(runbook_fail(cve_key), prev=rec, at=6 * n)
    body = render_failure_body(rec, NOW, lang)
    assert "new_cve" in body and "`<" in body and ":release:" in body
    # how a person can still clear it: an Issue by hand, with the label and the mark
    assert "advisory-runbook:event_key=" in body and "`advisory-runbook`" in body


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_a_needs_human_new_cve_with_an_unknown_version_still_says_how_to_clear_it(
    lang: Lang,
) -> None:
    cve = Observed(
        kind="runbook",
        stage="validate",
        reason="r",
        product=Product.NODE,
        event_key="node:cve:CVE-2026-9",
        info=HumanInfo(version="unknown", cves=("CVE-2026-9",)),
    )
    rec = empty_failures()
    for n in range(3):
        rec = record(cve, prev=rec, at=n)
    body = render_failure_body(rec, NOW, lang)
    assert "<!-- advisory-runbook:event_key=<" in body
    assert "`unknown`" in body  # the version is shown as it is


def test_a_release_event_needs_human_does_not_get_the_new_cve_sentence() -> None:
    body = render_failure_body(_three_failures(), NOW, "ja")
    assert "advisory-runbook:event_key=" not in body


def test_notice_titles_are_one_line_and_say_nothing_about_urgency() -> None:
    rec = record(fetch_fail(), runbook_fail())
    for lang in ("ja", "en"):
        titles = [failure_issue_notice_title(rec, lang)] + [
            renotify_notice_title(i, lang) for i in rec.items
        ]
        for t in titles:
            assert "\n" not in t and t
            assert not _URGENCY.search(t)
    assert "2" in failure_issue_notice_title(rec, "ja")
    runbook_item = next(i for i in rec.items if i.kind == "runbook")
    title = renotify_notice_title(runbook_item, "en")
    assert "nginx:release:1.30.3" in title and "check 3" not in title  # no reason in a title
    notify_item = record(
        Observed(kind="notify", stage="slack", reason="x", product=Product.NGINX, event_key=KEY)
    ).items[0]
    assert "slack" in renotify_notice_title(notify_item, "ja")
    auth_item = record(Observed(kind="auth", stage="claude", reason="no token")).items[0]
    assert "認証" in renotify_notice_title(auth_item, "ja")


def test_a_runbook_item_before_the_third_failure_has_no_needs_human_sentence() -> None:
    rec = record(runbook_fail())
    assert "要人手" not in render_failure_body(rec, NOW, "ja")


def test_the_english_body() -> None:
    api = MemoryGitHub()
    sync(api, record(fetch_fail()), "en")
    (issue,) = api.open_issues()
    assert "Fetching a product" in issue.body and "First failure" in issue.body
    assert api.issues[1].title == "[advisory-runbook] Processing failures"
    assert "処理" not in issue.body


_CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.DOTALL)
#: What GitHub turns into a mention or a link on its own.
_ACTIVE = re.compile(r"@\w|(?<![\w/])#\d|\bGH-\d|[\w.-]+/[\w.-]+#\d|\b[0-9a-f]{7,40}\b")


def _outside_code(body: str) -> str:
    return _CODE_SPAN.sub("", body)


def _nasty() -> tuple[Observed, ...]:
    nasty = "@someone fixed #123, see owner/repo#5 and GH-7 deadbeef1234 `tick` ```fence"
    return (
        Observed(
            kind="issue", stage="create", reason=nasty, product=Product.NGINX, event_key=nasty
        ),
        Observed(kind="fetch", stage="fetch", reason=nasty, product=Product.PHP),
        Observed(
            kind="runbook",
            stage="validate",
            reason=nasty,
            product=Product.NODE,
            event_key=nasty,
            info=HumanInfo(version="@v #1", cves=("@c",), urls=("https://e.invalid/@x#9", "@u")),
        ),
    )


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_outside_text_cannot_become_a_mention_or_a_link(lang: Lang) -> None:
    rec = record(*_nasty())
    for n in range(1, 3):  # three runs: the runbook item becomes "needs a human"
        rec = record(*_nasty(), prev=rec, at=n)
    assert any(i.needs_human for i in rec.items)
    body = render_failure_body(rec, NOW, lang)
    outside = _outside_code(body)
    # a URL is shown as <url> (an autolink to the very same address); take those out too
    outside = re.sub(r"<https?://[^\s<>]+>", "", outside)
    assert not _ACTIVE.search(outside), _ACTIVE.search(outside)
    assert "@someone" in body  # still shown, inside a code span


_URGENCY = re.compile(
    r"緊急|至急|優先|重大|深刻|urgent|priorit|critical|severe|emergency|asap|immediately",
    re.IGNORECASE,
)


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_the_body_says_nothing_about_urgency_or_priority(lang: Lang) -> None:
    rec = _three_failures()
    rec = record(fetch_fail(), Observed(kind="auth", stage="claude", reason="no token"), prev=rec)
    cve_rec = empty_failures()
    for n in range(3):
        cve_rec = record(runbook_fail("nginx:cve:CVE-2026-1"), prev=cve_rec, at=n)
    for r in (rec, cve_rec, empty_failures()):
        assert not _URGENCY.search(render_failure_body(r, NOW, lang))


def test_the_body_is_cut_before_the_limit_and_says_how_many_are_left_out() -> None:
    reason = "x" * 290
    many = [
        Observed(
            kind="issue",
            stage="create",
            reason=reason,
            product=Product.NGINX,
            event_key=f"nginx:release:1.{i}",
        )
        for i in range(400)
    ]
    rec = record(*many)
    body = render_failure_body(rec, NOW, "en")
    assert len(body) <= MAX_BODY_CHARS < 65_536
    m = re.search(r"\((\d+) more items are left out", body)
    assert m is not None
    shown = len(re.findall(r"^### \d+\. ", body, flags=re.MULTILINE))
    assert shown + int(m.group(1)) == 400
    assert body.startswith(FAILURE_MARKER) and "# Processing failures (400)" in body
    # a short record is not cut
    assert "left out" not in render_failure_body(record(*many[:3]), NOW, "en")


def test_the_issue_is_created_with_a_body_under_the_limit_even_for_many_items() -> None:
    api = MemoryGitHub()
    many = [fetch_fail(Product.PHP, "r" * 290)] + [
        Observed(
            kind="notify", stage=f"t{i}", reason="y" * 290, product=Product.NODE, event_key="k"
        )
        for i in range(300)
    ]
    sync(api, record(*many))
    assert len(api.open_issues()[0].body) <= MAX_BODY_CHARS


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_the_sanitizer_of_the_issues_part_finds_nothing_left_to_change(lang: Lang) -> None:
    rec = record(*_nasty())
    for n in range(1, 3):
        rec = record(*_nasty(), prev=rec, at=n)
    body = render_failure_body(rec, NOW, lang)
    assert neutralize(body) == body


def test_a_whole_life_one_issue_one_reminder_then_recovery() -> None:
    """Fail for three runs, pass 24 hours, one reminder, a manual run, recovery."""
    api = MemoryGitHub()
    rec = empty_failures()
    reminders: list[str] = []
    created: list[int] = []
    for n in range(5):  # one run every 6 hours: hours 0, 6, 12, 18, 24
        update = update_failures(
            rec, Observation(failures=(runbook_fail(), fetch_fail())), NOW + timedelta(hours=6 * n)
        )
        rec = update.record
        reminders += [renotify_notice_title(i, "en") for i in update.renotify]
        res = sync(api, rec, "en", at=6 * n)
        if res.created:
            created.append(res.number or 0)
    assert created == [1]  # the "failure Issue" notice goes out once
    assert len(reminders) == 2  # the fetch item and the runbook item, once each, at hour 24
    assert len(api.open_issues()) == 1 and api.comments[1] == []
    assert any(i.needs_human for i in rec.items)
    # a person ran it by hand; the next scheduled run finds that Issue and the item is gone
    rec = clear_generation_count(rec, KEY)
    update = update_failures(
        rec,
        Observation(failures=(fetch_fail(),), generation_succeeded=frozenset({KEY})),
        NOW + timedelta(hours=30),
    )
    assert update.renotify == ()  # already reminded, once per item
    assert [i.kind for i in update.record.items] == ["fetch"]
    sync(api, update.record, "en", at=30)
    update = update_failures(update.record, Observation(), NOW + timedelta(hours=36))
    res = sync(api, update.record, "en", at=36)
    assert res.closed and api.open_issues() == []
    assert len(api.comments[1]) == 1
