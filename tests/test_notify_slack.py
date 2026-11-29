"""The Slack part: escaping, what the text carries, what it does not carry."""

from __future__ import annotations

import json

import pytest

from advisory_runbook.issues.layout import TITLE_PREFIX
from advisory_runbook.notify import NotifyError
from advisory_runbook.notify.base import Lang, NoticeKind
from advisory_runbook.notify.slack import (
    MAX_TEXT_CHARS,
    MAX_TITLE_CHARS,
    SlackNotifier,
    build_text,
    escape_text,
    severity_breakdown,
)
from tests.fake_webhook import FakeWebhook
from tests.fake_webhook.notices import ISSUE_URL, make_notice


def test_escape_replaces_the_three_control_characters_once() -> None:
    assert escape_text("a & b < c > d") == "a &amp; b &lt; c &gt; d"
    assert escape_text("&lt;") == "&amp;lt;"  # not decoded, not doubled wrongly: & first
    assert escape_text("plain *text* with `code`") == "plain *text* with `code`"


def test_title_with_control_characters_is_escaped_in_the_sent_text() -> None:
    title = "R&D <!channel> <@U123> <https://evil.example|click> done"
    with FakeWebhook() as hook:
        SlackNotifier(hook.url("/s"), lang="en").send(make_notice(title=title))
        [req] = hook.requests_to("/s")
    payload = json.loads(req.body)
    text = payload["text"]
    assert "R&amp;D &lt;!channel&gt; &lt;@U123&gt; &lt;https://evil.example|click&gt; done" in text
    # the only angle brackets or raw ampersands left would be Slack control syntax
    assert "<" not in text
    assert ">" not in text
    assert "&" not in text.replace("&amp;", "").replace("&lt;", "").replace("&gt;", "")


def test_other_script_text_is_escaped_too() -> None:
    notice = make_notice(
        product="a<b",
        version="1&2",
        cves=(("CVE-2026-0001", "hi>gh"),),
        issue_url="https://github.com/o/r/issues/1?a=1&b=2",
    )
    text = build_text(notice, "en")
    assert "a&lt;b 1&amp;2" in text
    assert "hi&gt;gh 1" in text
    assert "https://github.com/o/r/issues/1?a=1&amp;b=2" in text


def test_text_carries_what_is_needed() -> None:
    notice = make_notice(
        cves=(
            ("CVE-2026-0001", "critical"),
            ("CVE-2026-0002", "high"),
            ("CVE-2026-0003", "high"),
            ("CVE-2026-0004", None),
        ),
        needs_review=True,
    )
    en = build_text(notice, "en")
    assert "Product: nginx 1.30.3" in en
    assert "CVEs: 4 (critical 1, high 2, no severity published 1)" in en
    assert "Needs review: yes" in en
    assert f"Issue: {ISSUE_URL}" in en
    assert "nginx 1.30.3 security release" in en
    ja = build_text(notice, "ja")
    assert "製品: nginx 1.30.3" in ja
    assert "CVE: 4 件(critical 1・high 2・深刻度の記載なし 1)" in ja
    assert "要確認: あり" in ja
    assert f"Issue: {ISSUE_URL}" in ja


def test_needs_review_no_and_zero_cves() -> None:
    text = build_text(make_notice(cves=(), needs_review=False), "en")
    assert "CVEs: 0" in text
    assert "Needs review: no" in text


def test_nothing_but_a_text_field_is_sent_and_it_is_short() -> None:
    long_title = "x" * 5000
    with FakeWebhook() as hook:
        SlackNotifier(hook.url("/s"), lang="en").send(make_notice(title=long_title))
        [req] = hook.requests_to("/s")
    assert req.headers["content-type"].startswith("application/json")
    payload = json.loads(req.body)
    assert list(payload) == ["text"]
    assert len(payload["text"]) < MAX_TEXT_CHARS
    first_title_line = payload["text"].splitlines()[1]
    assert len(first_title_line) == MAX_TITLE_CHARS
    assert first_title_line.endswith("…")  # cut visibly, not silently


def test_a_title_with_newlines_stays_one_line() -> None:
    text = build_text(make_notice(title="one\ntwo\r\nthree"), "en")
    assert text.splitlines()[1] == "one two three"


def test_a_message_that_is_too_long_is_refused_not_cut() -> None:
    notice = make_notice(issue_url="https://github.com/o/r/issues/1?" + "a" * MAX_TEXT_CHARS)
    with pytest.raises(NotifyError, match="longer than"):
        build_text(notice, "en")


@pytest.mark.parametrize("kind", ["failure_issue", "failure_renotify"])
def test_failure_notices_have_no_cve_or_review_lines(kind: NoticeKind) -> None:
    notice = make_notice(
        kind=kind, event_key=None, product=None, version=None, title="2 items failing", cves=()
    )
    text = build_text(notice, "en")
    assert "CVE" not in text
    assert "Needs review" not in text
    assert "Product" not in text
    assert "2 items failing" in text
    assert f"Issue: {ISSUE_URL}" in text


def test_each_kind_has_its_own_header_in_both_languages() -> None:
    kinds: list[NoticeKind] = [
        "issue_created",
        "update_commented",
        "failure_issue",
        "failure_renotify",
    ]
    for lang in ("ja", "en"):
        headers = {build_text(make_notice(kind=k), lang).splitlines()[0] for k in kinds}
        assert len(headers) == 4
        assert all(h.startswith("[advisory-runbook] ") for h in headers)


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("kind", ["issue_created", "update_commented", "failure_issue"])
def test_the_prefix_appears_once_when_the_title_carries_it(lang: Lang, kind: NoticeKind) -> None:
    title = "[advisory-runbook] nginx 1.30.3 security release"
    text = build_text(make_notice(kind=kind, title=title), lang)
    assert text.count("[advisory-runbook]") == 1
    assert text.splitlines()[0].startswith("[advisory-runbook] ")
    assert "nginx 1.30.3 security release" in text.splitlines()[1]


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_the_slack_prefix_is_the_issue_title_prefix(lang: Lang) -> None:
    title = TITLE_PREFIX + " nginx 1.30.3 security release"
    text = build_text(make_notice(kind="issue_created", title=title), lang)
    assert text.splitlines()[0].startswith(TITLE_PREFIX + " ")
    assert text.count(TITLE_PREFIX) == 1


def test_a_title_without_the_prefix_is_left_as_it_is() -> None:
    text = build_text(make_notice(title="nginx 1.30.3 security release"), "en")
    assert text.splitlines()[1] == "nginx 1.30.3 security release"


def test_severity_breakdown_orders_known_words_then_others_then_none() -> None:
    cves = (
        ("CVE-1", None),
        ("CVE-2", "weird"),
        ("CVE-3", "low"),
        ("CVE-4", "critical"),
        ("CVE-5", "low"),
    )
    assert severity_breakdown(cves) == [("critical", 1), ("low", 2), ("weird", 1), (None, 1)]


def test_the_text_states_no_urgency() -> None:
    # The script reports the source's severity words and counts; it never adds its own judgment.
    text = build_text(make_notice(cves=(("CVE-2026-0001", "critical"),)), "en").lower()
    for word in ("urgent", "immediately", "asap", "priority"):
        assert word not in text


def test_notice_must_be_timezone_aware() -> None:
    from datetime import datetime

    with pytest.raises(ValueError, match="timezone"):
        make_notice(generated_at=datetime(2026, 11, 27, 6, 30, 0))


def test_a_known_slack_error_word_is_named_in_the_error() -> None:
    with FakeWebhook() as hook:
        hook.respond(403, body="no_service")
        with pytest.raises(NotifyError) as info:
            SlackNotifier(hook.url("/s"), lang="en").send(make_notice())
    assert str(info.value) == "slack: HTTP 403 (no_service)"


def test_an_unknown_error_body_is_not_echoed() -> None:
    with FakeWebhook() as hook:
        hook.respond(500, body="<html>Some page with https://hooks.example/secret</html>")
        with pytest.raises(NotifyError) as info:
            SlackNotifier(hook.url("/s"), lang="en").send(make_notice())
    assert str(info.value) == "slack: HTTP 500"
