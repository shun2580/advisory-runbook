"""The generic webhook part: the JSON shape and the signature."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta, timezone

from advisory_runbook.notify import notifiers_from_env
from advisory_runbook.notify.webhook import SIGNATURE_HEADER, WebhookNotifier, sign
from tests.fake_webhook import FakeWebhook
from tests.fake_webhook.notices import ISSUE_URL, make_notice

KEYS = [
    "schema_version",
    "kind",
    "event_key",
    "product",
    "version",
    "cves",
    "needs_review",
    "issue_url",
    "generated_at",
]


def test_json_has_the_fixed_shape() -> None:
    notice = make_notice(
        cves=(("CVE-2026-0001", "high"), ("CVE-2026-0002", None)), needs_review=True
    )
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g")).send(notice)
        [req] = hook.requests_to("/g")
    assert req.method == "POST"
    assert req.headers["content-type"] == "application/json; charset=utf-8"
    payload = req.json()
    assert list(payload) == KEYS
    assert payload == {
        "schema_version": 1,
        "kind": "issue_created",
        "event_key": "nginx:release:1.30.3",
        "product": "nginx",
        "version": "1.30.3",
        "cves": [
            {"id": "CVE-2026-0001", "severity": "high"},
            {"id": "CVE-2026-0002", "severity": None},
        ],
        "needs_review": True,
        "issue_url": ISSUE_URL,
        "generated_at": "2026-11-27T06:30:00Z",
    }


def test_failure_notice_keeps_the_same_keys_with_nulls() -> None:
    notice = make_notice(
        kind="failure_renotify", event_key=None, product=None, version=None, cves=()
    )
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g")).send(notice)
        [req] = hook.requests_to("/g")
    payload = req.json()
    assert list(payload) == KEYS
    assert payload["kind"] == "failure_renotify"
    assert payload["event_key"] is None
    assert payload["product"] is None
    assert payload["cves"] == []


def test_generated_at_is_written_in_utc() -> None:
    jst = timezone(timedelta(hours=9))
    notice = make_notice(generated_at=datetime(2026, 11, 27, 15, 30, 0, tzinfo=jst))
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g")).send(notice)
        [req] = hook.requests_to("/g")
    assert req.json()["generated_at"] == "2026-11-27T06:30:00Z"
    assert datetime.fromisoformat(req.json()["generated_at"]) == notice.generated_at.astimezone(UTC)


def test_non_ascii_text_is_sent_as_utf8() -> None:
    notice = make_notice(product="nginx", title="日本語", event_key="nginx:release:é")
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g")).send(notice)
        [req] = hook.requests_to("/g")
    assert "é".encode() in req.body  # not \u-escaped
    assert req.json()["event_key"] == "nginx:release:é"


def test_signature_matches_what_a_receiver_computes() -> None:
    secret = "test-secret"
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g"), secret=secret).send(make_notice(title="日本語 é"))
        [req] = hook.requests_to("/g")
    # the receiver's side, written out independently of the sender's helper:
    expected = "sha256=" + hmac.new(secret.encode(), req.body, hashlib.sha256).hexdigest()
    assert req.headers[SIGNATURE_HEADER.lower()] == expected
    assert req.headers[SIGNATURE_HEADER.lower()].startswith("sha256=")
    assert len(req.headers[SIGNATURE_HEADER.lower()]) == len("sha256=") + 64
    assert hmac.compare_digest(sign(secret, req.body), expected)


def test_signature_known_answer() -> None:
    # HMAC-SHA256("key", "The quick brown fox jumps over the lazy dog") is a published test vector
    assert (
        sign("key", b"The quick brown fox jumps over the lazy dog")
        == "sha256=f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
    )


def test_whitespace_around_the_secret_is_not_part_of_the_key() -> None:
    # docs/notify.md says so: a secret pasted with a trailing newline signs with the bare key.
    with FakeWebhook() as hook:
        env = {"GENERIC_WEBHOOK_URL": hook.url("/g"), "GENERIC_WEBHOOK_SECRET": "  k3y\n"}
        [notifier] = notifiers_from_env(env, lang="en")
        notifier.send(make_notice())
        [req] = hook.requests_to("/g")
    assert req.headers[SIGNATURE_HEADER.lower()] == sign("k3y", req.body)


def test_a_secret_of_only_whitespace_signs_nothing() -> None:
    with FakeWebhook() as hook:
        env = {"GENERIC_WEBHOOK_URL": hook.url("/g"), "GENERIC_WEBHOOK_SECRET": " \n"}
        [notifier] = notifiers_from_env(env, lang="en")
        notifier.send(make_notice())
        [req] = hook.requests_to("/g")
    assert SIGNATURE_HEADER.lower() not in req.headers


def test_no_secret_means_no_signature_header() -> None:
    with FakeWebhook() as hook:
        WebhookNotifier(hook.url("/g")).send(make_notice())
        WebhookNotifier(hook.url("/g"), secret="").send(make_notice())
        reqs = hook.requests_to("/g")
    assert len(reqs) == 2
    for req in reqs:
        assert SIGNATURE_HEADER.lower() not in req.headers


def test_the_signature_follows_the_body() -> None:
    with FakeWebhook() as hook:
        n = WebhookNotifier(hook.url("/g"), secret="k")
        n.send(make_notice(title="a"))
        n.send(make_notice(needs_review=True))
        first, second = hook.requests_to("/g")
    assert first.headers[SIGNATURE_HEADER.lower()] != second.headers[SIGNATURE_HEADER.lower()]
    assert json.loads(second.body)["needs_review"] is True
