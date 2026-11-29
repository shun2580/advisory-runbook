"""What ``publish_events`` returns: one entry per event of the report, and (filled in later by the
caller) the notifications that were sent. It is written as ``publish.json``; the recorded-state
step reads ``results`` to decide which events count as done."""

from __future__ import annotations

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from advisory_runbook.models import Product

PUBLISH_SCHEMA_VERSION: Final = 1

Status = Literal["success", "failed", "not_attempted"]
#: What was done for a successful event.
#:
#: * ``created``: a new issue was made.  ``already_exists``: an issue with the event's mark was
#:   found (it may be closed), nothing was made.
#: * ``commented``: an update was posted as a comment on the issue of its advisory.
#:   ``comment_exists``: that very update was already posted there.
#: * ``update_issue_created``: no issue carried the advisory, so an issue of the update alone was
#:   made.  ``update_issue_exists``: that update-only issue was already there.
Action = Literal[
    "created",
    "already_exists",
    "commented",
    "comment_exists",
    "update_issue_created",
    "update_issue_exists",
]
Kind = Literal["new_release", "new_cve", "advisory_update"]


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class PublishItem(_Out):
    """How one event went.

    * ``success``: ``action``, ``issue_number`` and ``issue_url`` are set; ``comment_urls`` are
      the comments made in this run (continuations included), empty when nothing was posted.
      ``caught_up_urls`` are those of them that bring an issue found for the event up to date
      with a change of its advisory (``action`` stays ``already_exists``); they are what makes a
      notice of the kind ``update_commented`` for it. Empty for everything else.
    * ``failed``: ``stage`` is ``issue`` and ``reason`` is one line (no secret in it). The issue
      may exist (``issue_number`` set) when the failure came after it was made.
    * ``not_attempted``: the runbook of the event failed, so no issue was made.
    """

    event_key: str
    kind: Kind
    product: Product
    status: Status
    action: Action | None = None
    issue_number: int | None = None
    issue_url: str | None = None
    comment_urls: tuple[str, ...] = ()
    caught_up_urls: tuple[str, ...] = ()
    stage: Literal["issue"] | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> PublishItem:
        if self.status == "success":
            if self.action is None or self.issue_number is None or self.issue_url is None:
                raise ValueError("a success has an action, an issue number and an issue url")
            if self.stage is not None or self.reason is not None:
                raise ValueError("a success has no stage or reason")
            if self.caught_up_urls and (
                self.action != "already_exists"
                or not set(self.caught_up_urls) <= set(self.comment_urls)
            ):
                raise ValueError(
                    "caught-up comments belong to an already_exists success and are among"
                    " its comment urls"
                )
        elif self.status == "failed":
            if self.stage is None or not self.reason or "\n" in self.reason:
                raise ValueError("a failure has a stage and a one-line reason")
            if self.caught_up_urls:
                raise ValueError("a failure has no caught-up comments")
            if self.action is not None:
                raise ValueError("a failure has no action")
        else:
            if (
                self.action is not None
                or self.issue_number is not None
                or self.issue_url is not None
                or self.comment_urls
                or self.caught_up_urls
                or self.stage is not None
                or self.reason is not None
            ):
                raise ValueError("an event that was not attempted has nothing else set")
        return self


class NotificationRecord(_Out):
    """One notification that was sent or failed (the caller fills these in)."""

    target: Literal["slack", "generic"]
    kind: Literal["issue_created", "update_commented", "failure_issue", "failure_renotify"]
    event_key: str | None
    status: Literal["sent", "failed"]
    reason: str | None = None


class PublishResult(_Out):
    """The whole result: one item per event of the report, in the report's order."""

    schema_version: Literal[1] = PUBLISH_SCHEMA_VERSION
    results: tuple[PublishItem, ...]
    notifications: tuple[NotificationRecord, ...] = ()

    @property
    def failed(self) -> tuple[PublishItem, ...]:
        return tuple(r for r in self.results if r.status == "failed")
