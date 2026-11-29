"""An incomplete issue replaced by a whole one says, on the old one, where the new one is."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.github.api import Comment, GitHubError
from advisory_runbook.issues import markers, publish_events
from advisory_runbook.issues.layout import words
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.runbook.pipeline import Lang
from tests.issue_helpers import build
from tests.memory_github import MemoryGitHub
from tests.runbook_helpers import good_answer
from tests.test_issues_body import _big_release, _live_issues, _stopped_run
from tests.test_issues_sanitize import live_refs

NEW_URL = "https://github.test/o/r/issues/2"


def _other(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
    doc = dict(good_answer(handed, workdir))
    for entry in doc["cves"]:
        entry["conditions"][0]["summary"] = "A different summary this time."
    return doc


class _NoAddress(MemoryGitHub):
    """The comment that gives the address of the new issue cannot be made."""

    def create_comment(self, number: int, body: str) -> Comment:
        if words("en").replaced_by.split("{url}")[0] in body:
            self._enter("create_comment_address", (number, body), {})
            raise GitHubError("create_comment failed: HTTP 500 (injected, the address)")
        return super().create_comment(number, body)


def _replace(tmp_path: Path, monkeypatch: Any, lang: Lang = "en") -> tuple[MemoryGitHub, Any]:
    api, event = _stopped_run(tmp_path, monkeypatch)
    report, result, _ = build(tmp_path / "2", event, answer=_other, lang=lang)
    out = publish_events(report, result, api=api, lang=lang).results[0]
    assert (out.status, out.action, out.issue_number) == ("success", "created", 2)
    assert out.issue_url == NEW_URL
    return api, (report, result)


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_the_old_issue_gets_a_comment_with_the_address_of_the_new_one(
    tmp_path: Path, monkeypatch: Any, lang: Lang
) -> None:
    api, _ = _replace(tmp_path, monkeypatch, lang)
    old = api.issues[1]
    assert old.state == "closed"
    assert markers.read_marks(old.body) == markers.Marks()  # the marks are off, as before
    address = api.comments_of(1)[-1]
    assert address.body == neutralize(words(lang).replaced_by.format(url=NEW_URL))
    assert NEW_URL in address.body
    assert _live_issues(api) == [2]


def test_only_one_address_is_left_and_the_new_issue_is_not_given_one(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api, _ = _replace(tmp_path, monkeypatch)
    have = [c for c in api.comments_of(1) if NEW_URL in c.body]
    assert len(have) == 1
    assert not any("replaced by a new one" in c.body for c in api.comments_of(2))
    assert "replaced by a new one" not in api.issues[2].body


def test_the_address_comment_does_not_wake_a_mention_or_a_reference(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api, _ = _replace(tmp_path, monkeypatch)
    assert live_refs(api.comments_of(1)[-1].body) == []


def test_the_next_run_finds_the_new_issue_and_adds_nothing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api, (report, result) = _replace(tmp_path, monkeypatch)
    before = api.count("create_comment")
    again = publish_events(report, result, api=api, lang="en").results[0]
    assert (again.action, again.issue_number, again.comment_urls) == ("already_exists", 2, ())
    assert api.count("create_comment") == before


def test_an_issue_made_the_ordinary_way_leaves_no_address_anywhere(tmp_path: Path) -> None:
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _big_release(3))
    publish_events(report, result, api=api, lang="en")
    assert not any("replaced by a new one" in c.body for c in api.comments_of(1))


def test_when_the_address_cannot_be_left_the_event_fails_and_says_so(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api = _NoAddress(fail={"create_comment": [2]})
    monkeypatch.setattr("advisory_runbook.issues.split.LIMIT_BYTES", 7000)
    event = _big_release(12)
    report, result, _ = build(tmp_path / "1", event)
    first = publish_events(report, result, api=api, lang="en").results[0]
    assert first.status == "failed" and first.issue_number == 1

    report2, result2, _ = build(tmp_path / "2", event, answer=_other)
    out = publish_events(report2, result2, api=api, lang="en").results[0]
    assert out.status == "failed" and out.stage == "issue"
    assert out.issue_number == 2 and out.issue_url == NEW_URL  # the new issue is named
    reason = out.reason or ""
    assert NEW_URL in reason and "#1" in reason and "\n" not in reason
    assert "could not be left" in reason
    assert api.issues[1].state == "closed"  # it was closed all the same
    assert api.count("create_comment_address") == 1

    # nothing is lost with it: the next run finds the whole new issue and counts the event done
    after = publish_events(report2, result2, api=api, lang="en").results[0]
    assert (after.status, after.action, after.issue_number) == ("success", "already_exists", 2)
    assert api.count("create_issue") == 2
