"""A failed delivery is a one-line ``NotifyError`` that never shows the URL or the key."""

from __future__ import annotations

import socket

import pytest

from advisory_runbook.notify import Notifier, NotifyError
from advisory_runbook.notify.slack import SlackNotifier
from advisory_runbook.notify.webhook import WebhookNotifier
from tests.fake_webhook import FakeWebhook
from tests.fake_webhook.notices import make_notice

SECRET_PATH = "/services/T000/B000/SECRET-TOKEN-VALUE"
KEY = "SECRET-HMAC-KEY"


def _make(kind: str, url: str, timeout: float = 10.0) -> Notifier:
    if kind == "slack":
        return SlackNotifier(url, lang="en", timeout=timeout)
    return WebhookNotifier(url, secret=KEY, timeout=timeout)


def _assert_clean(error: NotifyError, url: str) -> None:
    message = str(error)
    assert "\n" not in message
    assert url not in message
    assert "SECRET-TOKEN-VALUE" not in message
    assert "127.0.0.1" not in message
    assert KEY not in message
    assert error.__cause__ is None
    # no chained exception either (the library's own exception may carry the URL)
    assert error.__context__ is None or error.__suppress_context__


@pytest.mark.parametrize("kind", ["slack", "generic"])
@pytest.mark.parametrize("status", [400, 403, 404, 429, 500, 503])
def test_an_error_status_raises(kind: str, status: int) -> None:
    with FakeWebhook() as hook:
        url = hook.url(SECRET_PATH)
        hook.respond(status)
        with pytest.raises(NotifyError) as info:
            _make(kind, url).send(make_notice())
    assert f"HTTP {status}" in str(info.value)
    _assert_clean(info.value, url)


@pytest.mark.parametrize("kind", ["slack", "generic"])
def test_no_retry_after_a_failure(kind: str) -> None:
    with FakeWebhook() as hook:
        hook.set_default(500)
        with pytest.raises(NotifyError):
            _make(kind, hook.url(SECRET_PATH)).send(make_notice())
        assert len(hook.requests) == 1


@pytest.mark.parametrize("kind", ["slack", "generic"])
def test_a_refused_connection_raises(kind: str) -> None:
    with socket.socket() as sock:  # a port that was free a moment ago and has no listener
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}{SECRET_PATH}"
    with pytest.raises(NotifyError) as info:
        _make(kind, url).send(make_notice())
    assert "request failed" in str(info.value)
    _assert_clean(info.value, url)


@pytest.mark.parametrize("kind", ["slack", "generic"])
def test_a_slow_receiver_hits_the_time_limit(kind: str) -> None:
    with FakeWebhook() as hook:
        url = hook.url(SECRET_PATH)
        hook.respond(200, delay=1.5)
        with pytest.raises(NotifyError) as info:
            _make(kind, url, timeout=0.2).send(make_notice())
    assert "timed out" in str(info.value)
    _assert_clean(info.value, url)


@pytest.mark.parametrize("kind", ["slack", "generic"])
def test_a_redirect_is_not_followed(kind: str) -> None:
    with FakeWebhook() as target, FakeWebhook() as hook:
        url = hook.url(SECRET_PATH)
        hook.respond(307, headers={"Location": target.url("/elsewhere")})
        with pytest.raises(NotifyError) as info:
            _make(kind, url).send(make_notice())
        assert target.requests == []  # the body (and its signature) went nowhere else
    assert "HTTP 307" in str(info.value)
    _assert_clean(info.value, url)


@pytest.mark.parametrize("kind", ["slack", "generic"])
@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.test/services/SECRET-TOKEN-VALUE",  # plain http, not a local receiver
        "ftp://hooks.example.test/SECRET-TOKEN-VALUE",
        "hooks.example.test/SECRET-TOKEN-VALUE",
        "https:///SECRET-TOKEN-VALUE",
        "https://[bad/SECRET-TOKEN-VALUE",
    ],
)
def test_a_url_that_is_not_https_is_refused_before_any_request(kind: str, url: str) -> None:
    with pytest.raises(NotifyError) as info:
        _make(kind, url).send(make_notice())
    assert "https" in str(info.value) or "valid URL" in str(info.value)
    assert "SECRET-TOKEN-VALUE" not in str(info.value)
    assert "hooks.example.test" not in str(info.value)


@pytest.mark.parametrize("kind", ["slack", "generic"])
def test_success_status_codes_are_not_errors(kind: str) -> None:
    with FakeWebhook() as hook:
        hook.respond(200)
        hook.respond(204)
        for _ in range(2):
            _make(kind, hook.url(SECRET_PATH)).send(make_notice())
        assert len(hook.requests) == 2
