"""The failures Issue against the fake GitHub API over HTTP (the real client, no network)."""

from __future__ import annotations

from datetime import timedelta

from advisory_runbook.github.client import RestClient

from advisory_runbook.failures import (
    FAILURE_LABEL,
    FAILURE_MARKER,
    Observation,
    Observed,
    empty_failures,
    sync_failure_issue,
    update_failures,
)
from advisory_runbook.models import Product
from tests.factories import NOW
from tests.fake_github.fixtures import fake_github  # noqa: F401
from tests.fake_github.server import FakeGitHub


def _fetch_failed() -> Observation:
    return Observation(
        failures=(Observed(kind="fetch", stage="fetch", reason="HTTP 503", product=Product.PHP),),
        fetch_failed=frozenset({Product.PHP}),
    )


def test_one_issue_is_made_rewritten_and_closed_over_http(
    fake_github: FakeGitHub,  # noqa: F811
) -> None:
    api = RestClient.from_env(fake_github.env())
    rec = update_failures(empty_failures(), _fetch_failed(), NOW).record

    first = sync_failure_issue(api, rec, NOW, "ja")
    assert first.created and first.number == 1

    for n in (1, 2):  # still failing: the same Issue, its body rewritten, no comment
        at = NOW + timedelta(hours=6 * n)
        rec = update_failures(rec, _fetch_failed(), at).record
        again = sync_failure_issue(api, rec, at, "ja")
        assert again.action == "updated" and again.number == 1

    stored = fake_github.issue(1)
    assert stored.state == "open" and FAILURE_LABEL in stored.labels
    body = stored.body or ""
    assert body.startswith(FAILURE_MARKER) and "HTTP 503" in body
    assert len(fake_github.issues()) == 1
    assert fake_github.comments(1) == []

    rec = update_failures(rec, Observation(), NOW + timedelta(hours=18)).record
    done = sync_failure_issue(api, rec, NOW + timedelta(hours=18), "ja")
    assert done.closed and done.number == 1
    assert fake_github.issue(1).state == "closed"
    assert len(fake_github.comments(1)) == 1 and "回復した" in fake_github.comments(1)[0].body
