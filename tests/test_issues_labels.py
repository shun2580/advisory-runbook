"""An issue whose labels GitHub dropped silently is not a success.

GitHub puts labels on a new issue only when the token has push access, and says nothing when it
does not (``docs/ci.md`` section 3). The answer to the create call lists the labels the issue got;
every label asked for must be in it.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from advisory_runbook.events import AdvisoryUpdate, NewRelease
from advisory_runbook.github.api import Issue
from advisory_runbook.issues import PublishResult, publish_events
from tests.factories import advisory
from tests.issue_helpers import build
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import TEXT_A, TEXT_B, release_event, update_event

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"


def _published(tmp_path: Path, api: Any, *events: Any) -> PublishResult:
    report, result, _ = build(tmp_path, *events)
    return publish_events(report, result, api=api, lang="ja")


def _release(version: str = "1.2.4") -> NewRelease:
    return release_event(advisory(CVE_A, text=TEXT_A), version=version)


def _review_release(version: str = "1.2.5") -> NewRelease:
    return release_event(
        advisory(CVE_B, text=TEXT_B, reasons=("severity unclear",)), version=version
    )


def _update() -> AdvisoryUpdate:
    return update_event(advisory(CVE_A, text=TEXT_A))


def test_every_label_is_there_so_it_is_a_success(tmp_path: Path) -> None:
    api = MemoryGitHub()
    out = _published(tmp_path, api, _review_release())
    assert [r.status for r in out.results] == ["success"]
    assert set(api.issues[1].labels) == {"advisory-runbook", "product:nginx", "needs-review"}


def test_a_dropped_label_fails_the_event_and_names_the_label(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["needs-review"])
    out = _published(tmp_path, api, _review_release())
    item = out.results[0]
    assert (item.status, item.stage) == ("failed", "issue")
    assert item.action is None
    assert item.reason is not None and "needs-review" in item.reason
    assert "advisory-runbook" not in item.reason  # only what is missing is named
    assert "\n" not in item.reason
    # the issue exists, and the result says which one (so that a person can fix the labels)
    assert item.issue_number == 1
    assert item.issue_url == "https://github.test/o/r/issues/1"


def test_all_labels_dropped_are_all_named(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["advisory-runbook", "product:nginx", "needs-review"])
    item = _published(tmp_path, api, _review_release()).results[0]
    assert item.status == "failed"
    assert item.reason is not None
    for name in ("advisory-runbook", "product:nginx", "needs-review"):
        assert name in item.reason
    # the base label is what the next run finds the issue by: the reason says what follows
    assert "may make it again" in item.reason


def test_the_warning_of_a_second_issue_is_only_for_the_base_label(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["needs-review"])
    item = _published(tmp_path, api, _review_release()).results[0]
    assert item.reason is not None and "again" not in item.reason


def test_the_other_events_go_on(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["needs-review"])
    out = _published(tmp_path, api, _release("1.2.4"), _review_release("1.2.5"))
    assert [r.status for r in out.results] == ["success", "failed"]
    assert api.count("create_issue") == 2


def test_the_issue_of_an_update_alone_is_checked_too(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["advisory-update"])
    item = _published(tmp_path, api, _update()).results[0]
    assert item.status == "failed"
    assert item.reason is not None and "advisory-update" in item.reason


def test_a_comment_has_no_labels_to_check(tmp_path: Path) -> None:
    api = MemoryGitHub(drop_labels=["advisory-update"])
    _published(tmp_path / "0", api, _release())
    out = _published(tmp_path / "1", api, _update())  # goes to the release's issue as a comment
    assert (out.results[0].status, out.results[0].action) == ("success", "commented")


class _CanonicalCase(MemoryGitHub):
    """GitHub keeps the case a label was first made with, whatever case the call used."""

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue:
        return super().create_issue(title=title, body=body, labels=[n.upper() for n in labels])


def test_label_names_are_compared_without_regard_to_case(tmp_path: Path) -> None:
    api = _CanonicalCase()
    out = _published(tmp_path, api, _review_release())
    assert out.results[0].status == "success"
