"""``run-scheduled`` when things go wrong: what is recorded as failing, what is not called again,
what keeps the record where it was, and what turns the workflow red (a non-zero exit code)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from advisory_runbook.cli import main
from advisory_runbook.errors import FetchError
from advisory_runbook.failures import FAILURE_MARKER, save_failures
from advisory_runbook.github.api import GitHubError
from advisory_runbook.models import Product, Severity
from advisory_runbook.scheduled import (
    EXIT_FAILED,
    EXIT_NOT_STARTED,
    EXIT_OK,
)
from tests.fake_webhook import FakeWebhook
from tests.fakes import NoNetwork
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import components
from tests.scheduled_helpers import (
    DAY,
    LOGIN,
    NGINX_KEY,
    World,
    hook_notifiers,
)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.fixture
def hook() -> Iterator[FakeWebhook]:
    with FakeWebhook() as receiver:
        yield receiver


def kinds(hook: FakeWebhook) -> list[str]:
    return [r.json()["kind"] for r in hook.requests_to("/generic")]


# ---------------------------------------------------------------------------
# three failures in a row, then the skill is not called, then a manual run settles it
# ---------------------------------------------------------------------------


def test_three_failures_in_a_row_stop_the_calls_and_a_manual_run_clears_the_count(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()  # the tool's first run
    world.serve(nginx_new=True)
    world.skill_fails("boom")
    for n in (1, 2, 3):
        assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
        assert len(world.claude.calls) == n
    failures = world.failures()
    assert failures.generation_failures == {NGINX_KEY: 3}
    (item,) = failures.items
    assert item.kind == "runbook" and item.needs_human and item.consecutive == 3
    assert world.runbook_issues() == []  # a failed runbook is never made into an Issue
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}  # the record stays: it comes again

    # the fourth run: the skill is not called, the item stays and says a person is needed
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert len(world.claude.calls) == 3
    (item,) = world.failures().items
    assert item.needs_human and item.consecutive == 4 and item.event_key == NGINX_KEY
    (number,) = world.failure_issues()
    body = world.gh.issues[number].body
    assert FAILURE_MARKER in body and "要人手" in body and NGINX_KEY in body
    assert world.gh.comments_of(number) == []  # the body is rewritten, no comment is added
    assert kinds(hook) == ["failure_issue"]  # told once, not on every run

    # a manual run makes the Issue and writes neither record
    before = {n: (world.state_dir / n).read_bytes() for n in ("state.json", "failures.json")}
    world.skill_works()
    assert world.manual(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert len(world.claude.calls) == 1
    assert before == {n: (world.state_dir / n).read_bytes() for n in before}
    assert kinds(hook) == ["failure_issue", "issue_created"]

    # the next scheduled run finds that Issue: no call, the count is gone, the record moves
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert len(world.claude.calls) == 1
    failures = world.failures()
    assert failures.items == () and failures.generation_failures == {}
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}
    assert world.gh.issues[number].state == "closed"
    assert "failure-recovered" in world.gh.comments_of(number)[-1].body
    assert kinds(hook) == ["failure_issue", "issue_created"]  # no notice for the recovery


def test_a_count_kept_in_the_record_is_dropped_when_the_issue_is_found(world: World) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    world.skill_fails()
    for _ in range(3):
        world.scheduled()
    assert world.failures().generation_failures == {NGINX_KEY: 3}
    world.seed_event_issue(NGINX_KEY)  # a person made the Issue by hand, with its mark
    assert world.scheduled() == EXIT_OK
    assert len(world.claude.calls) == 3  # not called again
    assert world.failures().generation_failures == {}
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}


# ---------------------------------------------------------------------------
# no way to log in
# ---------------------------------------------------------------------------


def test_without_a_login_secret_the_skill_is_not_called_and_the_run_is_red(
    world: World,
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    assert world.scheduled(environ={}) == EXIT_FAILED
    assert world.claude.calls == []
    failures = world.failures()
    assert {i.kind for i in failures.items} == {"auth", "runbook"}
    assert failures.generation_failures == {}  # a missing secret is not a failed generation
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    # detection did run: the report has the event
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert [e["kind"] for e in report["events"]] == ["new_release"]

    # three runs without a secret do not make the event "needs a person"
    for _ in range(3):
        assert world.scheduled(environ={}) == EXIT_FAILED
    assert world.failures().generation_failures == {}
    assert not any(i.needs_human for i in world.failures().items)

    # with the secret it goes through and the failures are gone
    assert world.scheduled() == EXIT_OK
    assert world.failures().items == ()
    assert len(world.claude.calls) == 1 and len(world.runbook_issues()) == 1


def test_an_empty_secret_is_no_secret(world: World) -> None:
    world.scheduled()
    assert world.scheduled(environ={"CLAUDE_CODE_OAUTH_TOKEN": "  ", "ANTHROPIC_API_KEY": ""}) == (
        EXIT_FAILED
    )
    assert [i.kind for i in world.failures().items] == ["auth"]


def test_the_api_key_alone_is_a_login(world: World) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    assert world.scheduled(environ={"ANTHROPIC_API_KEY": "test-key"}) == EXIT_OK
    assert len(world.claude.calls) == 1


BOTH = {"CLAUDE_CODE_OAUTH_TOKEN": "tok-do-not-leak-1", "ANTHROPIC_API_KEY": "key-do-not-leak-2"}


def test_two_login_secrets_stop_the_skill_and_name_both_without_their_values(
    world: World,
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    assert world.scheduled(environ=BOTH) == EXIT_FAILED
    assert world.claude.calls == []
    failures = world.failures()
    assert {i.kind for i in failures.items} == {"auth", "runbook"}
    assert failures.generation_failures == {}  # not a failed generation
    auth = next(i for i in failures.items if i.kind == "auth")
    assert "CLAUDE_CODE_OAUTH_TOKEN" in auth.reason and "ANTHROPIC_API_KEY" in auth.reason
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert [e["kind"] for e in report["events"]] == ["new_release"]  # detection ran
    everything = [p.read_text(encoding="utf-8") for p in world.tmp.rglob("*") if p.is_file()]
    everything += [i.body for i in world.gh.issues.values()]
    assert not any(v in text for text in everything for v in BOTH.values())

    # with one of them removed it goes through
    assert world.scheduled(environ={"ANTHROPIC_API_KEY": "key-do-not-leak-2"}) == EXIT_OK
    assert world.failures().items == () and len(world.claude.calls) == 1


def test_the_auth_token_counts_as_a_login_secret_and_is_named_without_its_value(
    world: World,
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    mixed = {
        "CLAUDE_CODE_OAUTH_TOKEN": "tok-do-not-leak-1",
        "ANTHROPIC_AUTH_TOKEN": "auth-do-not-leak-3",
    }
    assert world.scheduled(environ=mixed) == EXIT_FAILED
    assert world.claude.calls == []
    auth = next(i for i in world.failures().items if i.kind == "auth")
    assert "CLAUDE_CODE_OAUTH_TOKEN" in auth.reason and "ANTHROPIC_AUTH_TOKEN" in auth.reason
    assert "ANTHROPIC_API_KEY" not in auth.reason  # only the names that are set
    everything = [p.read_text(encoding="utf-8") for p in world.tmp.rglob("*") if p.is_file()]
    everything += [i.body for i in world.gh.issues.values()]
    assert not any(v in text for text in everything for v in mixed.values())

    # all three: all three names; the auth token alone is a login on its own
    three = {**BOTH, "ANTHROPIC_AUTH_TOKEN": "auth-do-not-leak-3"}
    assert world.scheduled(environ=three) == EXIT_FAILED
    reason = next(i for i in world.failures().items if i.kind == "auth").reason
    assert all(name in reason for name in three)
    assert world.scheduled(environ={"ANTHROPIC_AUTH_TOKEN": "auth-do-not-leak-3"}) == EXIT_OK
    assert world.failures().items == () and len(world.claude.calls) == 1


def test_a_wrong_login_setup_is_red_also_when_the_issue_is_found_already(world: World) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    world.seed_event_issue(NGINX_KEY)  # found by the check before Claude: nothing else fails
    assert world.scheduled(environ=BOTH) == EXIT_FAILED
    assert world.claude.calls == []
    assert [i.kind for i in world.failures().items] == ["auth"]


def test_two_login_secrets_still_let_an_update_through(world: World) -> None:
    world.scheduled()
    world.serve(nginx_severity=Severity.CRITICAL)
    assert world.scheduled(environ=BOTH) == EXIT_FAILED
    assert world.claude.calls == [] and len(world.runbook_issues()) == 1


def test_an_update_needs_no_skill_so_it_goes_through_without_a_login_secret(
    world: World,
) -> None:
    world.scheduled()
    world.serve(nginx_severity=Severity.CRITICAL)
    assert world.scheduled(environ={}) == EXIT_FAILED  # red because of the missing secret
    assert world.claude.calls == []
    (number,) = world.runbook_issues()  # but the update was written
    assert "advisory-update" in world.gh.issues[number].labels
    assert [i.kind for i in world.failures().items] == ["auth"]


# ---------------------------------------------------------------------------
# a notice that cannot be sent
# ---------------------------------------------------------------------------


def test_a_failed_notice_does_not_hold_the_record_and_is_a_failing_item(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    hook.respond(500, times=2)  # the two notices of the Issue (Slack, then generic)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(world.runbook_issues()) == 1
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}  # the record moved
    items = world.failures().items
    assert [(i.kind, i.stage, i.event_key) for i in items] == [
        ("notify", "generic", NGINX_KEY),
        ("notify", "slack", NGINX_KEY),
    ]
    assert len(world.failure_issues()) == 1
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    statuses = [(n["kind"], n["target"], n["status"]) for n in publish["notifications"]]
    assert statuses == [
        ("issue_created", "slack", "failed"),
        ("issue_created", "generic", "failed"),
        ("failure_issue", "slack", "sent"),
        ("failure_issue", "generic", "sent"),
    ]
    text = json.dumps(publish) + (world.out_dir / "report.json").read_text(encoding="utf-8")
    assert hook.url("/slack") not in text and hook.url("/generic") not in text

    # nothing is sent again, and the items stay until a later notice to that target works
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(hook.requests) == 4 and len(world.runbook_issues()) == 1
    world.serve(nginx_new=True, php_new=True)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert world.failures().items == ()
    assert len(world.failure_issues()) == 1
    assert world.gh.issues[world.failure_issues()[0]].state == "closed"


def test_a_notice_about_the_failures_issue_that_fails_is_added_to_the_same_record(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(php_error=FetchError("HTTP 503"))
    hook.respond(500)  # the notice "a failures Issue was made" to the generic receiver
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert [(i.kind, i.stage, i.event_key) for i in world.failures().items] == [
        ("fetch", "fetch", None),
        ("notify", "generic", None),
    ]
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert [(n["kind"], n["status"]) for n in publish["notifications"]] == [
        ("failure_issue", "failed")
    ]
    # the next run: the same two items are still there (the second one continues, count 2)
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    notify = next(i for i in world.failures().items if i.kind == "notify")
    assert notify.consecutive == 1  # carried over unchanged: it was not seen failing again
    assert len(hook.requests) == 1


# ---------------------------------------------------------------------------
# a product that cannot be read
# ---------------------------------------------------------------------------


def test_a_product_that_cannot_be_read_does_not_stop_the_others(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    php_before = world.state().products[Product.PHP]
    world.serve(nginx_new=True, php_error=FetchError("HTTP 503"))
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}  # the others go on
    assert world.state().products[Product.PHP] == php_before  # its record did not change
    (item,) = world.failures().items
    assert (item.kind, item.product, item.event_key) == ("fetch", Product.PHP, None)
    assert len(world.runbook_issues()) == 1 and len(world.failure_issues()) == 1
    assert kinds(hook) == ["issue_created", "failure_issue"]


def test_the_failures_issue_is_one_issue_with_a_new_body_and_no_new_notice(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(php_error=FetchError("HTTP 503"))
    for _ in range(3):
        assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    (number,) = world.failure_issues()
    assert world.gh.comments_of(number) == []
    assert kinds(hook) == ["failure_issue"]
    (item,) = world.failures().items
    assert item.consecutive == 3
    assert "3" in world.gh.issues[number].body


def test_an_item_past_24_hours_is_reminded_once_and_a_clean_run_closes_the_issue(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(php_error=FetchError("HTTP 503"))
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    (number,) = world.failure_issues()
    record = world.failures()
    (item,) = record.items
    old = datetime.now(UTC) - DAY - (DAY / 24)  # 25 hours ago
    save_failures(
        world.state_dir / "failures.json",
        record.model_copy(update={"items": (item.model_copy(update={"first_failed_at": old}),)}),
    )
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert kinds(hook) == ["failure_issue", "failure_renotify"]
    assert world.failures().items[0].renotified is True
    reminder = hook.requests_to("/generic")[-1].json()
    assert reminder["issue_url"].endswith(f"/issues/{number}")
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert kinds(hook) == ["failure_issue", "failure_renotify"]  # once per item

    world.serve()  # php can be read again
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert world.failures().items == ()
    assert world.gh.issues[number].state == "closed"
    assert len(world.gh.comments_of(number)) == 1
    assert world.failure_issues() == [number]


def test_a_reminder_that_could_not_point_to_an_issue_is_tried_again(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(php_error=FetchError("HTTP 503"))
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    record = world.failures()
    (item,) = record.items
    old = datetime.now(UTC) - DAY - (DAY / 24)
    save_failures(
        world.state_dir / "failures.json",
        record.model_copy(update={"items": (item.model_copy(update={"first_failed_at": old}),)}),
    )
    # the failures Issue cannot be written this time (the update of its body fails)
    world.gh = MemoryGitHub(fail={"update_issue": [1]})
    world.gh.seed(
        f"{FAILURE_MARKER}\n\nold body\n", labels=("advisory-runbook-failure",), title="failures"
    )
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert kinds(hook) == ["failure_issue"]  # no reminder was sent: there was no Issue to point to
    stored = {i.kind: i for i in world.failures().items}
    assert stored["fetch"].renotified is False  # so it is tried again next time
    assert (stored["issue"].stage, stored["issue"].event_key) == ("failure_issue", None)

    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert kinds(hook) == ["failure_issue", "failure_renotify"]
    assert all(i.kind != "issue" for i in world.failures().items)


# ---------------------------------------------------------------------------
# GitHub cannot be read
# ---------------------------------------------------------------------------


def test_when_the_issues_cannot_be_listed_nothing_is_built_and_the_record_stays(
    world: World,
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    world.gh = MemoryGitHub(fail={"list_issues": [1]})
    assert world.scheduled() == EXIT_FAILED
    assert world.claude.calls == []
    assert world.gh.count("create_issue") == 1  # only the failures Issue
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    items = [(i.kind, i.event_key) for i in world.failures().items]
    assert ("issue", NGINX_KEY) in items

    world.gh = MemoryGitHub()  # the next run, GitHub works again: the event goes through
    assert world.scheduled() == EXIT_OK
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}
    assert world.failures().items == ()


# ---------------------------------------------------------------------------
# a record that cannot be used: nothing is processed
# ---------------------------------------------------------------------------


def test_an_unreadable_record_of_failures_stops_the_run_before_anything(world: World) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    (world.state_dir / "failures.json").write_text("{}", encoding="utf-8")
    state_before = (world.state_dir / "state.json").read_bytes()
    world.gh.calls.clear()
    assert world.scheduled() == EXIT_NOT_STARTED
    assert world.claude.calls == [] and world.gh.calls == []
    assert (world.state_dir / "state.json").read_bytes() == state_before
    assert (world.state_dir / "failures.json").read_text(encoding="utf-8") == "{}"  # not "fixed"


def test_an_unreadable_record_of_what_is_processed_stops_the_run(world: World) -> None:
    world.state_dir.mkdir(parents=True)
    (world.state_dir / "state.json").write_text("not json", encoding="utf-8")
    assert world.scheduled() == EXIT_NOT_STARTED
    assert world.claude.calls == [] and world.gh.calls == []
    assert (world.state_dir / "state.json").read_text(encoding="utf-8") == "not json"
    assert not (world.state_dir / "failures.json").exists()


def test_github_that_is_not_set_up_stops_the_run(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def not_set_up(environ: object) -> object:
        raise GitHubError("GITHUB_TOKEN is not set")

    monkeypatch.setattr("advisory_runbook.cli._default_api", not_set_up)
    code = main(
        [
            "run-scheduled",
            "--state-dir",
            str(world.state_dir),
            "--out-dir",
            str(world.tmp / "o"),
        ],
        client=NoNetwork(),
        registry=world.reg,
        components=components(world.claude),
        notifiers=[],
        environ=LOGIN,
    )
    assert code == EXIT_NOT_STARTED
    assert not world.state_dir.exists()  # nothing was done
    assert world.claude.calls == []


def test_every_event_that_is_held_has_a_failing_item(world: World) -> None:
    """The record never keeps an event back without saying why (one item per held event)."""
    world.scheduled()
    world.serve(nginx_new=True, php_new=True)
    world.skill_fails()
    assert world.scheduled(environ={"CLAUDE_CODE_OAUTH_TOKEN": "x"}) == EXIT_FAILED
    held = {"nginx:release:1.2.5", "php:release:1.2.5"}
    assert {i.event_key for i in world.failures().items if i.kind == "runbook"} == held
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    assert world.recorded_releases(Product.PHP) == {"1.2.4"}
