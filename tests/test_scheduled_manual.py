"""``run-manual`` (one named release; no record is touched), the exit codes of the two commands,
and that no secret value is written anywhere."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from advisory_runbook import cli
from advisory_runbook.commit import EXIT_COMMIT_INPUT, EXIT_COMMIT_WRITE
from advisory_runbook.errors import FetchError
from advisory_runbook.events import EXIT_PRODUCT_FAILED, EXIT_STATE_ERROR, EXIT_USAGE
from advisory_runbook.issues import markers
from advisory_runbook.models import Product
from advisory_runbook.runbook.pipeline import EXIT_BAD_INPUT, EXIT_EVENT_FAILED
from advisory_runbook.scheduled import (
    EXIT_FAILED,
    EXIT_NOT_RECORDED,
    EXIT_NOT_STARTED,
    EXIT_OK,
)
from tests.factories import release, success
from tests.fake_webhook import FakeWebhook
from tests.memory_github import MemoryGitHub
from tests.scheduled_helpers import LOGIN, NGINX_KEY, World, hook_notifiers


@pytest.fixture
def world(tmp_path: Path) -> World:
    made = World(tmp_path)
    made.serve(nginx_new=True)  # nginx 1.2.5 is a published security release
    return made


@pytest.fixture
def hook() -> Iterator[FakeWebhook]:
    with FakeWebhook() as receiver:
        yield receiver


# ---------------------------------------------------------------------------
# a manual run
# ---------------------------------------------------------------------------


def test_a_manual_run_makes_the_issue_and_the_notice_and_writes_no_record(
    world: World, hook: FakeWebhook
) -> None:
    assert world.manual(notifiers=hook_notifiers(hook)) == EXIT_OK
    (number,) = world.runbook_issues()
    assert markers.event_key_mark(NGINX_KEY) in world.gh.issues[number].body
    assert len(world.claude.calls) == 1
    assert [r.json()["kind"] for r in hook.requests_to("/generic")] == ["issue_created"]
    assert len(hook.requests_to("/slack")) == 1
    # no record: the record folder was never made, and nothing in the working folder is one
    assert not world.state_dir.exists()
    assert {p.name for p in world.out_dir.iterdir()} >= {"report.json", "result.json"}
    assert not (world.out_dir / "pending.json").exists()
    report = json.loads((world.out_dir / "report.json").read_text(encoding="utf-8"))
    assert report["mode"] == "release" and report["state_written"] is False


def test_a_manual_run_does_not_read_the_records(world: World) -> None:
    world.state_dir.mkdir()
    for name in ("state.json", "failures.json"):
        (world.state_dir / name).write_text("garbage", encoding="utf-8")
    assert world.manual() == EXIT_OK
    for name in ("state.json", "failures.json"):
        assert (world.state_dir / name).read_text(encoding="utf-8") == "garbage"


def test_a_manual_run_takes_no_state_dir() -> None:
    parser = cli.build_parser()
    with pytest.raises(SystemExit) as stopped:
        parser.parse_args(
            ["run-manual", "-p", "php", "-v", "8.4.28", "--out-dir", "o", "--state-dir", "s"]
        )
    assert stopped.value.code == EXIT_USAGE


def test_a_second_manual_run_finds_the_issue_and_makes_nothing(
    world: World, hook: FakeWebhook
) -> None:
    assert world.manual(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert world.manual(notifiers=hook_notifiers(hook)) == EXIT_OK
    assert len(world.runbook_issues()) == 1 and len(world.claude.calls) == 1
    assert len(hook.requests) == 2  # the first run's two notices, none for the second
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert publish["results"][0]["action"] == "already_exists"
    assert publish["notifications"] == []


def test_a_manual_run_in_english_makes_an_english_issue(world: World) -> None:
    assert world.manual(lang="en") == EXIT_OK
    (number,) = world.runbook_issues()
    assert "セキュリティ" not in world.gh.issues[number].title
    assert world.gh.issues[number].title.startswith("[advisory-runbook]")


# ---------------------------------------------------------------------------
# a manual run that cannot do its work is red
# ---------------------------------------------------------------------------


def test_a_release_the_source_does_not_list_is_a_failure(world: World) -> None:
    assert world.manual(version="9.9.9") == EXIT_FAILED
    assert world.runbook_issues() == [] and world.claude.calls == []


def test_a_release_without_a_security_fix_is_a_note_not_a_failure(world: World) -> None:
    world.reg.serve(
        Product.NGINX, success(Product.NGINX, releases=(release("1.2.6", security=False),))
    )
    assert world.manual(version="1.2.6") == EXIT_OK
    assert world.runbook_issues() == [] and world.claude.calls == []


def test_a_product_that_cannot_be_read_is_a_failure(world: World) -> None:
    world.reg.serve(Product.NGINX, FetchError("HTTP 503"))
    assert world.manual() == EXIT_FAILED
    assert world.runbook_issues() == []


def test_a_failed_runbook_is_a_failure_and_makes_no_issue(world: World) -> None:
    world.skill_fails("boom")
    assert world.manual() == EXIT_FAILED
    assert world.runbook_issues() == [] and len(world.claude.calls) == 1


def test_without_a_login_secret_a_manual_run_fails_before_the_skill(world: World) -> None:
    assert world.manual(environ={}) == EXIT_FAILED
    assert world.claude.calls == [] and world.runbook_issues() == []


def test_two_login_secrets_fail_a_manual_run_before_the_skill(world: World) -> None:
    both = {"CLAUDE_CODE_OAUTH_TOKEN": "tok-1", "ANTHROPIC_API_KEY": "key-2"}
    assert world.manual(environ=both) == EXIT_FAILED
    assert world.claude.calls == [] and world.runbook_issues() == []
    world.seed_event_issue(NGINX_KEY)  # an Issue that is there is still found ...
    assert world.manual(environ=both) == EXIT_FAILED  # ... but the wrong setup is not hidden
    assert world.claude.calls == [] and world.runbook_issues() == [1]


def test_without_a_login_secret_an_existing_issue_is_found_but_the_run_is_still_red(
    world: World,
) -> None:
    world.seed_event_issue(NGINX_KEY)
    assert world.manual(environ={}) == EXIT_FAILED
    assert world.claude.calls == [] and world.runbook_issues() == [1]


def test_a_right_login_setup_and_an_existing_issue_is_a_green_manual_run(world: World) -> None:
    world.seed_event_issue(NGINX_KEY)
    assert world.manual() == EXIT_OK
    assert world.claude.calls == [] and world.runbook_issues() == [1]


def test_a_failed_notice_makes_a_manual_run_red_but_the_issue_stays(
    world: World, hook: FakeWebhook
) -> None:
    hook.respond(500, times=2)
    assert world.manual(notifiers=hook_notifiers(hook)) == EXIT_FAILED
    assert len(world.runbook_issues()) == 1
    publish = json.loads((world.out_dir / "publish.json").read_text(encoding="utf-8"))
    assert [n["status"] for n in publish["notifications"]] == ["failed", "failed"]


def test_the_issues_that_cannot_be_listed_fail_a_manual_run(world: World) -> None:
    world.gh = MemoryGitHub(fail={"list_issues": [1]})
    assert world.manual() == EXIT_FAILED
    assert world.claude.calls == [] and world.gh.count("create_issue") == 0


# ---------------------------------------------------------------------------
# exit codes and the command line
# ---------------------------------------------------------------------------


def test_the_exit_codes_of_the_new_commands_do_not_meet_those_of_the_others() -> None:
    others = {
        0: "ok",
        EXIT_PRODUCT_FAILED: "check: a product failed",
        EXIT_STATE_ERROR: "check: the record is unreadable",
        EXIT_EVENT_FAILED: "runbook: an event failed",
        EXIT_BAD_INPUT: "runbook: input unreadable",
        EXIT_COMMIT_INPUT: "commit-state: inputs",
        EXIT_COMMIT_WRITE: "commit-state: write",
        EXIT_USAGE: "usage",
    }
    mine = {EXIT_FAILED, EXIT_NOT_STARTED, EXIT_NOT_RECORDED}
    assert len(mine) == 3
    assert not mine & set(others)
    assert (EXIT_OK, EXIT_FAILED, EXIT_NOT_STARTED, EXIT_NOT_RECORDED) == (0, 8, 9, 10)


@pytest.mark.parametrize(
    "argv",
    [
        ["run-scheduled"],
        ["run-scheduled", "--state-dir", "s"],
        ["run-scheduled", "--out-dir", "o"],
        ["run-scheduled", "--state-dir", "s", "--out-dir", "o", "--lang", "fr"],
        ["run-scheduled", "--state-dir", "s", "--out-dir", "o", "--timeout", "0"],
        ["run-manual", "--out-dir", "o"],
        ["run-manual", "-p", "ruby", "-v", "1.0.0", "--out-dir", "o"],
        ["run-manual", "-p", "php", "--out-dir", "o"],
    ],
)
def test_a_wrong_command_line_exits_64(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)
    assert stopped.value.code == EXIT_USAGE


def test_the_new_commands_are_in_the_help() -> None:
    text = cli.build_parser().format_help()
    assert "run-scheduled" in text and "run-manual" in text


def test_the_rule_files_that_cannot_be_read_stop_both_commands(
    world: World, tmp_path: Path
) -> None:
    empty = tmp_path / "no-plugin"
    empty.mkdir()
    for argv in (
        ["run-scheduled", "--state-dir", str(world.state_dir), "--out-dir", str(tmp_path / "o")],
        ["run-manual", "-p", "nginx", "-v", "1.2.5", "--out-dir", str(tmp_path / "o")],
    ):
        code = cli.main(
            [*argv, "--plugin-dir", str(empty)],
            registry=world.reg,
            api=world.gh,
            notifiers=[],
            environ=LOGIN,
        )
        assert code == EXIT_NOT_STARTED
    assert world.gh.calls == [] and not world.state_dir.exists()


# ---------------------------------------------------------------------------
# secrets
# ---------------------------------------------------------------------------


def test_no_secret_value_is_written_to_a_file_or_to_the_log(
    world: World, hook: FakeWebhook, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "sk-ant-do-not-leak-0123456789"
    environ = {"CLAUDE_CODE_OAUTH_TOKEN": secret}
    world.scheduled(environ=environ)
    world.serve(nginx_new=True, php_error=FetchError("HTTP 503"))
    hook.respond(500, times=2)
    world.scheduled(environ=environ, notifiers=hook_notifiers(hook))
    world.manual(environ=environ, notifiers=hook_notifiers(hook))
    seen = capsys.readouterr()
    haystack = [seen.out, seen.err]
    for folder in (world.tmp,):
        for path in folder.rglob("*"):
            if path.is_file():
                haystack.append(path.read_text(encoding="utf-8", errors="replace"))
    for issue in world.gh.issues.values():
        haystack.append(issue.body)
        haystack.extend(c.body for c in issue.comments)
    text = "\n".join(haystack)
    for value in (secret, hook.url("/slack"), hook.url("/generic")):
        assert value not in text
