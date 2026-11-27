"""A GitHub API that lives in memory, for the tests of what is published (no network).

It keeps issues, comments and labels like the real one does for what is used here, hands out
numbers in order, and can be made to fail on chosen calls. ``fail`` maps a method name to the call
numbers (1 = the first call of that method) that raise ``GitHubError``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from advisory_runbook.github.api import Comment, GitHubError, Issue


@dataclass
class _StoredIssue:
    number: int
    title: str
    body: str
    state: Literal["open", "closed"]
    labels: tuple[str, ...]
    comments: list[Comment] = field(default_factory=list)


class MemoryGitHub:
    def __init__(
        self,
        fail: dict[str, Iterable[int]] | None = None,
        drop_labels: Iterable[str] = (),
    ) -> None:
        """``drop_labels`` are the names GitHub leaves off a new issue without a word (what it
        does when the token has no push access)."""
        self._drop_labels = {name.casefold() for name in drop_labels}
        self.issues: dict[int, _StoredIssue] = {}
        self.labels: list[str] = []
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []
        self._count: dict[str, int] = {}
        self._fail = {name: set(numbers) for name, numbers in (fail or {}).items()}
        self._next_issue = 1
        self._next_comment = 1000

    # -- helpers for the tests -------------------------------------------------------------

    def names(self) -> list[str]:
        return [name for name, _, _ in self.calls]

    def count(self, name: str) -> int:
        return self.names().count(name)

    def comments_of(self, number: int) -> list[Comment]:
        return list(self.issues[number].comments)

    def seed(
        self,
        body: str,
        *,
        title: str = "seeded",
        state: Literal["open", "closed"] = "open",
        labels: Sequence[str] = ("advisory-runbook",),
        comments: Sequence[str] = (),
    ) -> int:
        """Put an issue there as if an earlier run (or a person) had made it."""
        number = self._next_issue
        self._next_issue += 1
        stored = _StoredIssue(number, title, body, state, tuple(labels))
        for text in comments:
            stored.comments.append(self._comment(number, text))
        self.issues[number] = stored
        return number

    # -- the API ---------------------------------------------------------------------------

    def _enter(self, name: str, args: tuple[object, ...], kwargs: dict[str, object]) -> None:
        self.calls.append((name, args, kwargs))
        n = self._count.get(name, 0) + 1
        self._count[name] = n
        if n in self._fail.get(name, set()):
            raise GitHubError(f"{name} failed: HTTP 500 (injected, call {n})")

    def _view(self, s: _StoredIssue) -> Issue:
        return Issue(
            number=s.number,
            title=s.title,
            body=s.body,
            state=s.state,
            html_url=f"https://github.test/o/r/issues/{s.number}",
            labels=s.labels,
        )

    def _comment(self, number: int, body: str) -> Comment:
        cid = self._next_comment
        self._next_comment += 1
        return Comment(
            id=cid,
            body=body,
            html_url=f"https://github.test/o/r/issues/{number}#issuecomment-{cid}",
        )

    def list_issues(
        self, *, label: str, state: Literal["open", "closed", "all"] = "all"
    ) -> list[Issue]:
        self._enter("list_issues", (), {"label": label, "state": state})
        return [
            self._view(s)
            for s in self.issues.values()
            if label in s.labels and (state == "all" or s.state == state)
        ]

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue:
        self._enter("create_issue", (), {"title": title, "body": body, "labels": tuple(labels)})
        number = self._next_issue
        self._next_issue += 1
        kept = tuple(name for name in labels if name.casefold() not in self._drop_labels)
        stored = _StoredIssue(number, title, body, "open", kept)
        self.issues[number] = stored
        return self._view(stored)

    def update_issue(
        self,
        number: int,
        *,
        body: str | None = None,
        state: Literal["open", "closed"] | None = None,
    ) -> Issue:
        self._enter("update_issue", (number,), {"body": body, "state": state})
        stored = self.issues[number]
        if body is not None:
            stored.body = body
        if state is not None:
            stored.state = state
        return self._view(stored)

    def list_comments(self, number: int) -> list[Comment]:
        self._enter("list_comments", (number,), {})
        return list(self.issues[number].comments)

    def create_comment(self, number: int, body: str) -> Comment:
        self._enter("create_comment", (number, body), {})
        comment = self._comment(number, body)
        self.issues[number].comments.append(comment)
        return comment

    def ensure_label(self, name: str) -> None:
        self._enter("ensure_label", (name,), {})
        if name not in self.labels:
            self.labels.append(name)
