"""Make the GitHub issues (and update comments) of a run. See ``docs/issue.md``.

``publish_events`` and ``IssueIndex`` are loaded when they are first asked for, so that reading
the result model (``issues.model``) or the title of an issue does not need the GitHub client.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from advisory_runbook.issues.layout import issue_title
from advisory_runbook.issues.model import (
    Action,
    NotificationRecord,
    PublishItem,
    PublishResult,
)

if TYPE_CHECKING:
    from advisory_runbook.issues.index import IssueIndex
    from advisory_runbook.issues.publish import publish_events

__all__ = [
    "Action",
    "IssueIndex",
    "NotificationRecord",
    "PublishItem",
    "PublishResult",
    "issue_title",
    "publish_events",
]


def __getattr__(name: str) -> Any:
    if name == "publish_events":
        from advisory_runbook.issues.publish import publish_events

        return publish_events
    if name == "IssueIndex":
        from advisory_runbook.issues.index import IssueIndex

        return IssueIndex
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
