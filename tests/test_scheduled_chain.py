"""``run-scheduled``: the chain from detection to the record, with fake sources, a fake skill, a
GitHub in memory and a fake receiver for the notices (no network, no real ``claude``)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.commit import ALREADY_THERE
from advisory_runbook.events import Report
from advisory_runbook.issues import markers
from advisory_runbook.models import Product, Severity
from advisory_runbook.runbook.claude import ClaudeError
from advisory_runbook.runbook.pipeline import event_key
from advisory_runbook.scheduled import EXIT_FAILED, EXIT_NOT_RECORDED, EXIT_OK
from tests.fake_webhook import FakeWebhook
from tests.runbook_helpers import FakeClaude, good_answer
from tests.scheduled_helpers import (
    NGINX_KEY,
    PHP_KEY,
    World,
    hook_notifiers,
    nginx_new_cve_key,
)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.fixture
def hook() -> Iterator[FakeWebhook]:
    with FakeWebhook() as receiver:
        yield receiver


def baseline(world: World) -> None:
    """The tool's first run: it records what is published and nothing else."""
    assert world.scheduled() == EXIT_OK


# ---------------------------------------------------------------------------
# the tool's first run, and the run when nothing is new
# ---------------------------------------------------------------------------


def test_the_first_run_writes_the_record_and_makes_nothing_else(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert world.scheduled() == EXIT_OK
    summary = [line for line in capsys.readouterr().err.splitlines() if "scheduled run:" in line]
    assert len(summary) == 1
    for field in ("events=0", "claude_called=0", "issues_created=0", "state_written=true"):
        assert field in summary[0].split()
    assert world.claude.calls == []  # no call of the skill
    assert world.gh.count("create_issue") == 0 and world.gh.count("create_comment") == 0
    assert world.gh.count("ensure_label") == 0
    state = world.state()
    assert state.initialized_at is not None
    assert set(state.products) == set(Product)
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    assert world.failures().items == ()


def test_the_second_run_is_not_a_first_run_and_changes_nothing(world: World) -> None:
    baseline(world)
    path = world.state_dir / "state.json"
    before = (path.read_text(encoding="utf-8"), path.stat().st_mtime_ns)
    assert world.scheduled() == EXIT_OK
    assert (path.read_text(encoding="utf-8"), path.stat().st_mtime_ns) == before
    assert world.claude.calls == []
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert report["events"] == [] and report["state_written"] is False


def test_the_files_of_the_run_are_left_in_the_working_folder(world: World) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    assert world.scheduled() == EXIT_OK
    names = {p.name for p in world.out_dir.iterdir()}
    assert {
        "report.json",
        "pending.json",
        "result.json",
        "publish.json",
        "nginx-1.2.5.md",
    } <= names
    # the working files hold no record of the real state
    assert not (world.out_dir / "state.json").exists()


# ---------------------------------------------------------------------------
# a new release: one Issue, one notice per destination, the record moves
# ---------------------------------------------------------------------------


def test_a_new_release_makes_one_issue_one_notice_and_moves_the_record(
    world: World, hook: FakeWebhook
) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK

    (number,) = world.runbook_issues()
    issue = world.gh.issues[number]
    assert {"advisory-runbook", "product:nginx"} <= set(issue.labels)
    assert markers.event_key_mark(NGINX_KEY) in issue.body
    assert len(world.claude.calls) == 1

    (slack,) = hook.requests_to("/slack")
    (generic,) = hook.requests_to("/generic")
    assert slack.body and generic.json()["kind"] == "issue_created"
    assert generic.json()["event_key"] == NGINX_KEY
    assert generic.json()["issue_url"] == f"https://github.test/o/r/issues/{number}"

    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}
    assert world.failures().items == ()
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert [n["status"] for n in publish["notifications"]] == ["sent", "sent"]
    assert [n["target"] for n in publish["notifications"]] == ["slack", "generic"]
    assert publish["results"][0]["action"] == "created"


def test_the_next_run_after_a_good_run_makes_and_sends_nothing(
    world: World, hook: FakeWebhook
) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert len(world.runbook_issues()) == 1 and len(world.claude.calls) == 1
    assert len(hook.requests) == 2  # the two notices of the first run, none since


def test_one_failing_event_does_not_stop_the_other(world: World) -> None:
    baseline(world)
    world.serve(nginx_new=True, php_new=True)

    def answer(handed: dict[str, Any], workdir: Path) -> Any:
        if handed["product"] == "nginx":
            return ClaudeError("boom")
        return good_answer(handed, workdir)

    world.claude = FakeClaude(answer)
    assert world.scheduled() == EXIT_FAILED
    (number,) = world.runbook_issues()
    assert markers.event_key_mark(PHP_KEY) in world.gh.issues[number].body
    assert world.recorded_releases(Product.PHP) == {"1.2.4", "1.2.5"}
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}  # held: comes out again
    (item,) = (i for i in world.failures().items if i.kind == "runbook")
    assert item.event_key == NGINX_KEY and item.consecutive == 1


# ---------------------------------------------------------------------------
# the Issue is already there: the skill is not called
# ---------------------------------------------------------------------------


def test_a_run_that_stopped_after_the_issue_does_not_make_it_twice(
    world: World, hook: FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline(world)
    world.serve(nginx_new=True)

    def broken(**_: object) -> object:
        raise OSError("the disk is full")

    with monkeypatch.context() as patch:
        patch.setattr("advisory_runbook.scheduled.commit_state_files", broken)
        assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_NOT_RECORDED
    assert len(world.runbook_issues()) == 1 and len(world.claude.calls) == 1
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}  # the record did not move
    assert len(hook.requests) == 2

    # the next run: the Issue is found, the skill is not called, the record moves, no new notice
    assert world.scheduled(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert len(world.runbook_issues()) == 1
    assert len(world.claude.calls) == 1
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}
    assert len(hook.requests) == 2
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert publish["results"][0]["action"] == "already_exists"
    result = json.loads((world.out_dir / "result.json").read_text(encoding="utf-8"))
    assert result["results"] == []  # nothing was built in this run


def test_an_issue_made_by_hand_settles_the_event_without_the_skill(world: World) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    world.seed_event_issue(NGINX_KEY)
    assert world.scheduled() == EXIT_OK
    assert world.claude.calls == []
    assert world.runbook_issues() == [1]  # only the one that was there
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}


def test_an_issue_with_the_mark_of_the_advisory_settles_a_new_cve(world: World) -> None:
    baseline(world)
    world.serve(new_cve=True)
    world.gh.seed(markers.advisory_mark("nginx", "CVE-2026-100009") + "\n\nby hand\n")
    assert world.scheduled() == EXIT_OK
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert [e["kind"] for e in report["events"]] == ["new_cve"]
    assert world.claude.calls == []
    assert world.gh.count("create_issue") == 0
    assert "CVE-2026-100009" in world.state().products[Product.NGINX].advisories
    assert nginx_new_cve_key() == "nginx:cve:CVE-2026-100009"


def test_a_closed_issue_counts_as_made(world: World) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    number = world.seed_event_issue(NGINX_KEY)
    world.gh.issues[number].state = "closed"
    assert world.scheduled() == EXIT_OK
    assert world.claude.calls == [] and world.runbook_issues() == [number]
    assert world.gh.issues[number].state == "closed"  # not opened again


# ---------------------------------------------------------------------------
# an advisory that changed
# ---------------------------------------------------------------------------


def test_an_update_is_a_comment_on_the_issue_of_its_advisory_and_not_posted_twice(
    world: World, hook: FakeWebhook
) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    assert world.scheduled() == EXIT_OK
    (number,) = world.runbook_issues()
    calls = len(world.claude.calls)

    world.serve(nginx_new=True, nginx_severity=Severity.CRITICAL)
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert [e["kind"] for e in report["events"]] == ["advisory_update"]
    assert len(world.claude.calls) == calls  # an update does not start the skill
    # the changed advisory (nginx's first) is on no Issue, so the update is an Issue of its own
    assert len(world.runbook_issues()) == 2
    (generic,) = hook.requests
    assert generic.json()["kind"] == "issue_created"
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert len(world.runbook_issues()) == 2 and len(hook.requests) == 1
    assert number == 1


def test_an_update_of_an_advisory_on_an_issue_is_a_comment_and_a_notice(
    world: World, hook: FakeWebhook
) -> None:
    baseline(world)
    world.serve(nginx_new=True)
    assert world.scheduled() == EXIT_OK
    (number,) = world.runbook_issues()
    # the advisory CVE-2026-150001 is on no Issue: put its mark on the Issue of the release
    body = world.gh.issues[number].body
    world.gh.issues[number].body = markers.advisory_mark("nginx", "CVE-2026-150001") + "\n" + body

    world.serve(nginx_new=True, nginx_severity=Severity.CRITICAL)
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert world.runbook_issues() == [number]  # no new Issue: a comment
    (comment,) = world.gh.comments_of(number)
    assert "advisory-runbook:update=" in comment.body
    (generic,) = hook.requests
    assert generic.json()["kind"] == "update_commented"

    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert len(world.gh.comments_of(number)) == 1 and len(hook.requests) == 1


def test_the_summary_counts_a_comment_that_brought_a_found_issue_up_to_date(
    world: World, capsys: pytest.CaptureFixture[str], hook: FakeWebhook
) -> None:
    baseline(world)
    capsys.readouterr()
    world.serve(nginx_new=True)
    # an Issue of the release made earlier, with no mark of its content: the change is said
    number = world.gh.seed(
        f"{markers.event_key_mark(NGINX_KEY)}\n"
        f"{markers.advisory_mark('nginx', 'CVE-2026-100002')}\n\nmade earlier\n"
    )
    assert world.scheduled(notifiers=hook_notifiers(hook, slack=False)) == EXIT_OK
    assert world.claude.calls == []
    assert len(world.gh.comments_of(number)) == 1
    assert [r.json()["kind"] for r in hook.requests] == ["update_commented"]
    (line,) = [x for x in capsys.readouterr().err.splitlines() if "scheduled run:" in x]
    fields = line.split()
    # the comment is counted though the event is also one that was already there
    assert "comments=1" in fields and "issues_created=0" in fields
    assert "already_there=1" in fields and "notices_sent=1" in fields


# ---------------------------------------------------------------------------
# a run with nothing to do touches GitHub as little as it can
# ---------------------------------------------------------------------------


def test_a_run_with_no_event_makes_nothing_on_github(world: World) -> None:
    baseline(world)
    world.gh.calls.clear()
    assert world.scheduled() == EXIT_OK
    assert set(world.gh.names()) <= {"list_issues"}  # only the look at the failures Issue


def test_the_events_of_the_report_are_the_keys_the_chain_uses(world: World) -> None:
    baseline(world)
    world.serve(nginx_new=True, php_new=True)
    assert world.scheduled() == EXIT_OK
    report = Report.model_validate_json((world.out_dir / "report.json").read_text(encoding="utf-8"))
    keys = [event_key(e) for e in report.events]
    assert keys == [NGINX_KEY, PHP_KEY]
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert [r["event_key"] for r in publish["results"]] == keys
    assert {"already_exists", "update_issue_exists", "comment_exists"} == ALREADY_THERE
