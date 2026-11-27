"""``notifiers_from_env``: which destinations exist, and that a missing secret is not a failure."""

from __future__ import annotations

from advisory_runbook.notify import notifiers_from_env
from advisory_runbook.notify.slack import SlackNotifier
from advisory_runbook.notify.webhook import SIGNATURE_HEADER
from tests.fake_webhook import FakeWebhook
from tests.fake_webhook.notices import make_notice


def test_no_destination_gives_an_empty_list() -> None:
    assert notifiers_from_env({}) == []
    assert notifiers_from_env({"GITHUB_TOKEN": "test-token"}) == []


def test_a_secret_that_is_empty_or_blank_counts_as_not_set() -> None:
    env = {"SLACK_WEBHOOK_URL": "", "GENERIC_WEBHOOK_URL": "   ", "GENERIC_WEBHOOK_SECRET": "k"}
    assert notifiers_from_env(env) == []


def test_only_the_secret_without_a_url_sends_nothing() -> None:
    assert notifiers_from_env({"GENERIC_WEBHOOK_SECRET": "k"}) == []


def test_slack_only_and_generic_only_and_both_in_a_fixed_order() -> None:
    assert [n.name for n in notifiers_from_env({"SLACK_WEBHOOK_URL": "https://x.test/a"})] == [
        "slack"
    ]
    assert [n.name for n in notifiers_from_env({"GENERIC_WEBHOOK_URL": "https://x.test/b"})] == [
        "generic"
    ]
    both = {"GENERIC_WEBHOOK_URL": "https://x.test/b", "SLACK_WEBHOOK_URL": "https://x.test/a"}
    assert [n.name for n in notifiers_from_env(both)] == ["slack", "generic"]


def test_sending_through_the_list_reaches_each_destination() -> None:
    with FakeWebhook() as hook:
        env = {
            "SLACK_WEBHOOK_URL": hook.url("/slack"),
            "GENERIC_WEBHOOK_URL": hook.url("/generic"),
            "GENERIC_WEBHOOK_SECRET": "test-secret",
        }
        for notifier in notifiers_from_env(env):
            notifier.send(make_notice())
        assert len(hook.requests_to("/slack")) == 1
        [generic] = hook.requests_to("/generic")
    assert SIGNATURE_HEADER.lower() in generic.headers


def test_the_notice_language_picks_the_slack_wording() -> None:
    [only] = notifiers_from_env({"SLACK_WEBHOOK_URL": "https://x.test/a"})
    assert isinstance(only, SlackNotifier)
    with FakeWebhook() as hook:
        [slack] = notifiers_from_env({"SLACK_WEBHOOK_URL": hook.url("/s")})
        slack.send(make_notice(lang="ja"))
        slack.send(make_notice(lang="en"))
        ja, en = hook.requests_to("/s")
    assert "製品" in ja.json()["text"]
    assert "Product" in en.json()["text"]
    assert "製品" not in en.json()["text"]


def test_repr_does_not_show_the_url_or_the_key() -> None:
    env = {
        "SLACK_WEBHOOK_URL": "https://hooks.test/SECRET-URL-1",
        "GENERIC_WEBHOOK_URL": "https://hooks.test/SECRET-URL-2",
        "GENERIC_WEBHOOK_SECRET": "SECRET-KEY",
    }
    shown = repr(notifiers_from_env(env)) + str(notifiers_from_env(env))
    assert "SECRET" not in shown
