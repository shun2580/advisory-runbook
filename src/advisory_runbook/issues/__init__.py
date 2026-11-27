"""Make the GitHub issues (and update comments) of a run. See ``docs/issue.md``.

``publish_events`` is loaded when it is first asked for, so that reading the result model
(``issues.model``) does not need the GitHub client.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from advisory_runbook.issues.model import (
    Action,
    NotificationRecord,
    PublishItem,
    PublishResult,
)

if TYPE_CHECKING:
    from advisory_runbook.issues.publish import publish_events

__all__ = [
    "Action",
    "NotificationRecord",
    "PublishItem",
    "PublishResult",
    "publish_events",
]


def __getattr__(name: str) -> Any:
    if name == "publish_events":
        from advisory_runbook.issues.publish import publish_events

        return publish_events
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
