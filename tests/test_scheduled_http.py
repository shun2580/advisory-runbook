"""``run-scheduled`` and ``run-manual`` with the real GitHub client and the real notifiers, aimed at
the fake GitHub API and the fake receiver on 127.0.0.1 (the tool builds both from the environment,
as a workflow does). No network beyond this machine, no real ``claude``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from advisory_runbook import scheduled
from advisory_runbook.cli import main
from advisory_runbook.issues import markers
from advisory_runbook.models import Product
from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub
from tests.fake_webhook import FakeWebhook
from tests.fakes import NoNetwork
from tests.runbook_helpers import components
from tests.scheduled_helpers import LOGIN, NGINX_KEY, World


@pytest.fixture
def hook() -> Iterator[FakeWebhook]:
    with FakeWebhook() as receiver:
        yield receiver


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def environ(gh: FakeGitHub, hook: FakeWebhook) -> dict[str, str]:
    return {
        **gh.env(),
        **LOGIN,
        "SLACK_WEBHOOK_URL": hook.url("/slack"),
        "GENERIC_WEBHOOK_URL": hook.url("/generic"),
        "GENERIC_WEBHOOK_SECRET": "test-secret",
    }


def run(world: World, env: dict[str, str], *args: str) -> int:
    world.runs += 1
    world.out_dir = world.tmp / f"http{world.runs}"
    extra = ["--state-dir", str(world.state_dir)] if args[0] == "run-scheduled" else []
    return main(
        [*args, *extra, "--out-dir", str(world.out_dir)],
        client=NoNetwork(),
        registry=world.reg,
        components=components(world.claude),
        environ=env,
    )


def test_a_new_release_goes_through_the_real_client_and_notifiers(
    world: World,
    fake_github: FakeGitHub,  # noqa: F811
    hook: FakeWebhook,
) -> None:
    env = environ(fake_github, hook)
    assert run(world, env, "run-scheduled") == scheduled.EXIT_OK  # the first run
    assert fake_github.issues() == []
    world.serve(nginx_new=True)
    assert run(world, env, "run-scheduled") == scheduled.EXIT_OK

    (issue,) = fake_github.issues()
    assert {"advisory-runbook", "product:nginx"} <= set(issue.labels)
    assert issue.body is not None and markers.event_key_mark(NGINX_KEY) in issue.body
    assert len(world.claude.calls) == 1
    assert len(hook.requests_to("/slack")) == 1
    (generic,) = hook.requests_to("/generic")
    assert generic.json()["issue_url"].endswith(f"/issues/{issue.number}")
    assert "x-advisory-runbook-signature" in generic.headers  # signed: a secret was set
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}

    assert run(world, env, "run-scheduled") == scheduled.EXIT_OK  # nothing new: nothing made
    assert len(fake_github.issues()) == 1 and len(hook.requests) == 2


def test_a_run_that_stopped_after_the_issue_does_not_make_it_twice_over_http(
    world: World,
    fake_github: FakeGitHub,  # noqa: F811
    hook: FakeWebhook,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = environ(fake_github, hook)
    run(world, env, "run-scheduled")
    world.serve(nginx_new=True)

    def broken(**_: object) -> object:
        raise OSError("the disk is full")

    with monkeypatch.context() as patch:
        patch.setattr("advisory_runbook.scheduled.commit_state_files", broken)
        assert run(world, env, "run-scheduled") == scheduled.EXIT_NOT_RECORDED
    assert len(fake_github.issues()) == 1
    assert run(world, env, "run-scheduled") == scheduled.EXIT_OK
    assert len(fake_github.issues()) == 1 and len(world.claude.calls) == 1
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}


def test_an_issue_that_cannot_be_created_is_a_failure_and_the_record_stays(
    world: World,
    fake_github: FakeGitHub,  # noqa: F811
    hook: FakeWebhook,
) -> None:
    env = environ(fake_github, hook)
    run(world, env, "run-scheduled")
    world.serve(nginx_new=True)
    fake_github.fail_nth("create_issue", 1)
    assert run(world, env, "run-scheduled") == scheduled.EXIT_FAILED
    (failures_issue,) = fake_github.issues()  # the runbook's Issue was refused; this is the other
    assert "advisory-runbook-failure" in failures_issue.labels
    assert world.recorded_releases(Product.NGINX) == {"1.2.4"}
    assert [(i.kind, i.event_key) for i in world.failures().items] == [("issue", NGINX_KEY)]

    # the next run (GitHub works): the Issue is made, the record moves, the failures Issue closes
    assert run(world, env, "run-scheduled") == scheduled.EXIT_OK
    assert len(fake_github.issues()) == 2
    assert fake_github.issue(failures_issue.number).state == "closed"
    assert world.recorded_releases(Product.NGINX) == {"1.2.4", "1.2.5"}


def test_a_manual_run_over_http_makes_one_issue_and_no_record(
    world: World,
    fake_github: FakeGitHub,  # noqa: F811
    hook: FakeWebhook,
) -> None:
    world.serve(nginx_new=True)
    env = environ(fake_github, hook)
    args = ("run-manual", "--product", "nginx", "--version", "1.2.5")
    assert run(world, env, *args) == scheduled.EXIT_OK
    assert run(world, env, *args) == scheduled.EXIT_OK
    assert len(fake_github.issues()) == 1 and len(hook.requests) == 2
    assert not world.state_dir.exists()


def test_a_missing_github_variable_stops_the_run_before_anything(
    world: World,
    fake_github: FakeGitHub,  # noqa: F811
    hook: FakeWebhook,
) -> None:
    env = environ(fake_github, hook)
    del env["GITHUB_TOKEN"]
    world.serve(nginx_new=True)
    assert run(world, env, "run-scheduled") == scheduled.EXIT_NOT_STARTED
    assert fake_github.requests == [] and world.claude.calls == []
    assert not world.state_dir.exists()
