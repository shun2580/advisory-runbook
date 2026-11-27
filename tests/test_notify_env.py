"""``notifiers_from_env``: which destinations exist, and that a missing secret is not a failure."""

from __future__ import annotations

import pytest

from advisory_runbook.notify import notifiers_from_env
from advisory_runbook.notify.slack import SlackNotifier
from advisory_runbook.notify.webhook import SIGNATURE_HEADER
from tests.fake_webhook import FakeWebhook
from tests.fake_webhook.notices import make_notice


def test_the_language_has_no_default() -> None:
    # A caller that forgets it must fail, not silently get one of the two languages.
    with pytest.raises(TypeError, match="lang"):
        notifiers_from_env({"SLACK_WEBHOOK_URL": "https://x.test/a"})  # type: ignore[call-arg]
    with pytest.raises(TypeError, match="lang"):
        SlackNotifier("https://x.test/a")  # type: ignore[call-arg]


def test_no_destination_gives_an_empty_list() -> None:
    assert notifiers_from_env({}, lang="en") == []
    assert notifiers_from_env({"GITHUB_TOKEN": "test-token"}, lang="en") == []


def test_a_secret_that_is_empty_or_blank_counts_as_not_set() -> None:
    env = {"SLACK_WEBHOOK_URL": "", "GENERIC_WEBHOOK_URL": "   ", "GENERIC_WEBHOOK_SECRET": "k"}
    assert notifiers_from_env(env, lang="en") == []


def test_only_the_secret_without_a_url_sends_nothing() -> None:
    assert notifiers_from_env({"GENERIC_WEBHOOK_SECRET": "k"}, lang="en") == []


def test_slack_only_and_generic_only_and_both_in_a_fixed_order() -> None:
    assert [
        n.name for n in notifiers_from_env({"SLACK_WEBHOOK_URL": "https://x.test/a"}, lang="en")
    ] == ["slack"]
    assert [
        n.name for n in notifiers_from_env({"GENERIC_WEBHOOK_URL": "https://x.test/b"}, lang="en")
    ] == ["generic"]
    both = {"GENERIC_WEBHOOK_URL": "https://x.test/b", "SLACK_WEBHOOK_URL": "https://x.test/a"}
    assert [n.name for n in notifiers_from_env(both, lang="en")] == ["slack", "generic"]


def test_sending_through_the_list_reaches_each_destination() -> None:
    with FakeWebhook() as hook:
        env = {
            "SLACK_WEBHOOK_URL": hook.url("/slack"),
            "GENERIC_WEBHOOK_URL": hook.url("/generic"),
            "GENERIC_WEBHOOK_SECRET": "test-secret",
        }
        for notifier in notifiers_from_env(env, lang="en"):
            notifier.send(make_notice())
        assert len(hook.requests_to("/slack")) == 1
        [generic] = hook.requests_to("/generic")
    assert SIGNATURE_HEADER.lower() in generic.headers


def test_language_only_changes_the_slack_wording() -> None:
    env = {"SLACK_WEBHOOK_URL": "https://x.test/a"}
    [en] = notifiers_from_env(env, lang="en")
    assert isinstance(en, SlackNotifier)
    with FakeWebhook() as hook:
        [ja] = notifiers_from_env({"SLACK_WEBHOOK_URL": hook.url("/s")}, lang="ja")
        ja.send(make_notice())
        [req] = hook.requests_to("/s")
    assert "製品" in req.json()["text"]


def test_repr_does_not_show_the_url_or_the_key() -> None:
    env = {
        "SLACK_WEBHOOK_URL": "https://hooks.test/SECRET-URL-1",
        "GENERIC_WEBHOOK_URL": "https://hooks.test/SECRET-URL-2",
        "GENERIC_WEBHOOK_SECRET": "SECRET-KEY",
    }
    shown = repr(notifiers_from_env(env, lang="en")) + str(notifiers_from_env(env, lang="en"))
    assert "SECRET" not in shown
