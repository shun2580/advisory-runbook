"""What the rest of the tool needs from GitHub Issues, and nothing more.

``GitHubApi`` is a protocol: the REST client (``client.RestClient``) and the test doubles
implement it. Every method either returns what it promises or raises ``GitHubError``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    #: An API value of ``null`` becomes ``""``.
    body: str
    state: Literal["open", "closed"]
    html_url: str
    labels: tuple[str, ...]


@dataclass(frozen=True)
class Comment:
    id: int
    body: str
    html_url: str


class GitHubError(Exception):
    """One line of reason. It never contains the token."""


class GitHubApi(Protocol):
    def list_issues(
        self, *, label: str, state: Literal["open", "closed", "all"] = "all"
    ) -> list[Issue]:
        """Issues carrying ``label``, every page, pull requests left out.

        The search API is not used (its index lags behind).
        """
        ...

    def create_issue(self, *, title: str, body: str, labels: Sequence[str]) -> Issue: ...

    def update_issue(
        self,
        number: int,
        *,
        body: str | None = None,
        state: Literal["open", "closed"] | None = None,
    ) -> Issue: ...

    def list_comments(self, number: int) -> list[Comment]:
        """Every comment of the Issue, every page."""
        ...

    def create_comment(self, number: int, body: str) -> Comment: ...

    def ensure_label(self, name: str) -> None:
        """Create the label when it does not exist."""
        ...
