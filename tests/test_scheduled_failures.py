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
from advisory_runbook.failures import (
    FAILURE_MARKER,
    FailureItem,
    Failures,
    save_failures,
)
from advisory_runbook.failures.model import FailureKind
from advisory_runbook.github.api import GitHubError
from advisory_runbook.issues.model import NotificationRecord
from advisory_runbook.models import Product, Severity
from advisory_runbook.scheduled import (
    EXIT_FAILED,
    EXIT_NOT_STARTED,
    EXIT_OK,
    clear_delivered_notify_items,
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


def test_a_failed_notice_does_not_hold_the_record_and_its_items_go_when_the_failures_issue_is_told(
    world: World, hook: FakeWebhook
) -> None:
    """The notices of the Issue fail, but the notices about the failures Issue reach the same two
    destinations in the same run: the items of both destinations are dropped from the record
    (the failures Issue was written and holds them), and the run is red all the same because
    notices were lost in it."""
    world.scheduled()
    world.serve(nginx_new=True)
    hook.respond(500, times=2)  # the two notices of the Issue (Slack, then generic)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED  # red: two were lost
    assert len(world.runbook_issues()) == 1
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}  # the record moved
    assert world.failures().items == ()  # both destinations took a later notice
    (number,) = world.failure_issues()
    body = world.gh.issues[number].body
    assert "slack" in body and "generic" in body  # the failures were in the Issue when it was told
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

    # the next run has nothing failing: it is green, sends nothing, and closes the failures Issue
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert len(hook.requests) == 4 and len(world.runbook_issues()) == 1
    assert world.failures().items == ()
    assert world.gh.issues[number].state == "closed"
    assert "failure-recovered" in world.gh.comments_of(number)[-1].body
    assert world.failure_issues() == [number]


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
# after a notice was lost: when the items of that destination go (and when they do not)
# ---------------------------------------------------------------------------


def notify_items(world: World) -> list[tuple[str, str | None]]:
    return [(i.stage, i.event_key) for i in world.failures().items if i.kind == "notify"]


def test_when_only_slack_is_told_about_the_failures_issue_only_its_items_go(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    hook.respond(500, times=2)  # the Issue notices: Slack, then generic
    hook.respond(200, body="ok")  # the failures Issue notice to Slack arrives
    hook.respond(500)  # the one to the generic receiver does not
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    # the generic destination stays failing: its first item and the one just lost; Slack's is gone
    assert set(notify_items(world)) == {("generic", None), ("generic", NGINX_KEY)}


def test_a_destination_that_took_some_notices_and_lost_one_keeps_its_items(
    world: World, hook: FakeWebhook
) -> None:
    """Three notices about the failures go to the generic receiver in one run (the new failures
    Issue and a reminder for each of two items). The second is lost: nothing is dropped."""
    world.scheduled()
    world.serve(php_error=FetchError("HTTP 503"))
    hook.respond(500)  # the notice of the first failures Issue is lost
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert notify_items(world) == [("generic", None)]
    assert len(hook.requests) == 1
    # the failures Issue is gone and both items are old: a new failures Issue is written, and it
    # and a reminder for each item go out in this run
    record = world.failures()
    old = datetime.now(UTC) - DAY - (DAY / 24)
    save_failures(
        world.state_dir / "failures.json",
        record.model_copy(
            update={
                "items": tuple(i.model_copy(update={"first_failed_at": old}) for i in record.items)
            }
        ),
    )
    world.gh = MemoryGitHub()
    hook.respond(200, body="ok")  # the notice of the new failures Issue arrives
    hook.respond(500)  # the first reminder is lost
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_FAILED
    assert len(hook.requests) == 4  # the three notices of this run, and the earlier one
    assert ("generic", None) in notify_items(world)  # one arrived, one was lost: it stays


def test_the_items_of_a_reminder_that_arrives_go_in_the_run_of_the_reminder(
    world: World, hook: FakeWebhook
) -> None:
    """The failures Issue is already open, so no new notice is sent about it; the items stay.
    Past 24 hours the reminder goes to the destination and, arriving, drops its items."""
    world.scheduled()
    world.serve(nginx_new=True)
    hook.respond(500, times=4)  # the Issue notices and the notices of the new failures Issue
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(notify_items(world)) == 4
    (number,) = world.failure_issues()

    # an open failures Issue and nothing to send: no notice is sent, and so nothing is dropped
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(hook.requests) == 4
    assert len(notify_items(world)) == 4

    # past 24 hours the reminders go out (one per item) and all of them arrive
    record = world.failures()
    old = datetime.now(UTC) - DAY - (DAY / 24)
    save_failures(
        world.state_dir / "failures.json",
        record.model_copy(
            update={
                "items": tuple(i.model_copy(update={"first_failed_at": old}) for i in record.items)
            }
        ),
    )
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK  # nothing lost in this run
    assert len(hook.requests) == 12  # eight reminders: four items, to the two destinations each
    assert world.failures().items == ()
    assert world.gh.issues[number].state == "open"  # the next run closes it
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert world.gh.issues[number].state == "closed"
    assert "failure-recovered" in world.gh.comments_of(number)[-1].body


def test_nothing_is_dropped_when_the_failures_issue_could_not_be_written(
    world: World, hook: FakeWebhook
) -> None:
    world.scheduled()
    world.serve(nginx_new=True)
    world.gh = MemoryGitHub(fail={"create_issue": [2]})  # the Issue works, the failures Issue not
    hook.respond(500, times=2)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(hook.requests) == 2  # no notice about the failures Issue: it has no URL
    assert notify_items(world) == [("generic", NGINX_KEY), ("slack", NGINX_KEY)]
    assert ("issue", "failure_issue") in {(i.kind, i.stage) for i in world.failures().items}


def test_a_run_that_lost_a_notice_is_red_even_when_the_record_is_empty(
    world: World, hook: FakeWebhook
) -> None:
    """The exit code is 8 when the record has an item or a notice was lost in this very run."""
    world.scheduled()
    world.serve(nginx_new=True)
    hook.respond(500)  # only the Slack notice of the Issue is lost
    code = world.scheduled(notifiers=hook_notifiers(hook))
    assert world.failures().items == ()  # the failures Issue notice reached Slack
    assert code == EXIT_FAILED
    # the same run without a lost notice is green
    world.serve(nginx_new=True, php_new=True)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK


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


# ---------------------------------------------------------------------------
# the function that drops the items (pure; no run)
# ---------------------------------------------------------------------------


def _item(kind: FailureKind, stage: str, event_key: str | None = None) -> FailureItem:
    when = datetime(2026, 1, 1, tzinfo=UTC)
    return FailureItem(
        kind=kind,
        product=None,
        event_key=event_key,
        stage=stage,
        reason="x",
        first_failed_at=when,
        last_failed_at=when,
        consecutive=1,
    )


def _record(*items: FailureItem) -> Failures:
    return Failures(schema_version=1, items=items, generation_failures={})


def _notice(target: str, status: str) -> NotificationRecord:
    return NotificationRecord.model_validate(
        {
            "target": target,
            "kind": "failure_issue",
            "event_key": None,
            "status": status,
            "reason": "HTTP 500" if status == "failed" else None,
        }
    )


def _stages(record: Failures) -> list[tuple[str, str]]:
    return [(i.kind, i.stage) for i in record.items]


def test_mixed_sent_and_failed_to_one_destination_drops_nothing_of_it() -> None:
    record = _record(_item("notify", "generic"), _item("notify", "slack", "a"))
    late = [_notice("generic", "sent"), _notice("generic", "failed"), _notice("slack", "sent")]
    after = clear_delivered_notify_items(record, late, issue_written=True)
    assert _stages(after) == [("notify", "generic")]  # Slack took all its notices; generic did not


def test_only_the_destination_that_was_reached_is_cleared() -> None:
    record = _record(_item("notify", "generic"), _item("notify", "slack"))
    after = clear_delivered_notify_items(record, [_notice("slack", "sent")], issue_written=True)
    assert _stages(after) == [("notify", "generic")]  # nothing was sent to generic: it stays


def test_every_notify_item_of_a_reached_destination_goes_and_other_kinds_stay() -> None:
    record = _record(
        _item("fetch", "fetch"),
        _item("runbook", "slack"),  # a stage named like a destination, but not a notify item
        _item("notify", "slack", "a"),
        _item("notify", "slack", "b"),
        _item("notify", "generic", "a"),
    )
    after = clear_delivered_notify_items(record, [_notice("slack", "sent")], issue_written=True)
    assert _stages(after) == [("fetch", "fetch"), ("runbook", "slack"), ("notify", "generic")]


def test_nothing_goes_when_the_failures_issue_was_not_written() -> None:
    record = _record(_item("notify", "slack"))
    after = clear_delivered_notify_items(record, [_notice("slack", "sent")], issue_written=False)
    assert after is record


def test_nothing_goes_without_a_notice_sent_after_the_failures_issue() -> None:
    record = _record(_item("notify", "slack"))
    assert clear_delivered_notify_items(record, [], issue_written=True) is record
    after = clear_delivered_notify_items(record, [_notice("slack", "failed")], issue_written=True)
    assert after is record
