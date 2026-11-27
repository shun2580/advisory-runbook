"""Writes to GitHub are spaced at least one second apart (and the tests never really wait).

The rule is the one of the "best practices for using the REST API" page: wait at least one
second between ``POST``, ``PATCH``, ``PUT`` and ``DELETE`` requests (``docs/ci.md`` section 3).
Here the waiting is replaced by a fake clock, so nothing sleeps.
"""

from __future__ import annotations

import time

import pytest

from advisory_runbook.github.api import GitHubError
from advisory_runbook.github.client import WRITE_INTERVAL_SECONDS, RestClient
from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub

LABEL = "advisory-runbook"


class FakeClock:
    """``monotonic`` and ``sleep`` that agree with each other and never wait."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def client(self, gh: FakeGitHub, *, interval: float | None = 1.0) -> RestClient:
        return RestClient.from_env(
            gh.env(), write_interval=interval, sleep=self.sleep, monotonic=self.monotonic
        )


def test_the_interval_is_one_second() -> None:
    assert WRITE_INTERVAL_SECONDS >= 1.0


def test_a_wait_is_put_between_writes_and_not_before_the_first(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    clock = FakeClock()
    api = clock.client(fake_github)
    api.create_issue(title="t", body="b", labels=[LABEL])
    assert clock.slept == []
    api.create_comment(1, "c")
    api.update_issue(1, state="closed")
    assert clock.slept == [1.0, 1.0]


def test_the_label_write_is_spaced_too_but_its_read_is_not(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    clock = FakeClock()
    api = clock.client(fake_github)
    api.ensure_label("one")  # GET (404) then POST: one write
    api.ensure_label("two")
    assert [r.method for r in fake_github.requests] == ["GET", "POST", "GET", "POST"]
    assert clock.slept == [1.0]


def test_reads_are_never_held_back(fake_github: FakeGitHub) -> None:  # noqa: F811
    clock = FakeClock()
    api = clock.client(fake_github)
    api.create_issue(title="t", body="b", labels=[LABEL])
    for _ in range(5):
        api.list_issues(label=LABEL)
        api.list_comments(1)
    assert clock.slept == []


def test_the_time_that_has_gone_by_is_taken_off_the_wait(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    clock = FakeClock()
    api = clock.client(fake_github)
    api.create_issue(title="t", body="b", labels=[LABEL])
    clock.now += 0.4
    api.create_comment(1, "c")
    assert clock.slept == [pytest.approx(0.6)]
    clock.now += 5.0
    api.create_comment(1, "d")
    assert clock.slept == [pytest.approx(0.6)]  # long enough already: no wait


def test_a_write_that_failed_still_counts_as_a_write(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    clock = FakeClock()
    api = clock.client(fake_github)
    fake_github.fail_nth("create_issue", 1)
    with pytest.raises(GitHubError):
        api.create_issue(title="t", body="b", labels=[LABEL])
    api.create_issue(title="t", body="b", labels=[LABEL])
    assert clock.slept == [1.0]


def test_a_loopback_address_is_not_held_back_by_default(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    clock = FakeClock()
    api = clock.client(fake_github, interval=None)
    for n in range(6):
        api.create_comment(api.create_issue(title=f"t{n}", body="b", labels=[LABEL]).number, "c")
    assert clock.slept == []


def test_the_default_for_a_real_host_is_the_documented_interval() -> None:
    api = RestClient(token="test-token", repository="o/r", api_url="https://api.github.test")
    assert api._write_interval == WRITE_INTERVAL_SECONDS


def test_the_tests_do_not_really_wait(fake_github: FakeGitHub) -> None:  # noqa: F811
    """Through the environment, as the commands build it: six writes take well under a second.

    With the real one-second spacing they would take five seconds or more.
    """
    api = RestClient.from_env(fake_github.env())
    started = time.monotonic()
    for n in range(3):
        api.create_comment(api.create_issue(title=f"t{n}", body="b", labels=[LABEL]).number, "c")
    assert time.monotonic() - started < 1.0


def test_a_negative_interval_is_refused() -> None:
    with pytest.raises(GitHubError, match="negative"):
        RestClient(token="test-token", repository="o/r", write_interval=-1)
