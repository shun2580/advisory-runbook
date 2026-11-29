"""Make the notices of a run from what was published, and send them.

A notice is sent for an Issue that was made in this run (``created``, ``update_issue_created``)
and for an update comment that was written (``commented``, or ``already_exists`` with
``caught_up_urls``: an Issue found for the event that was brought up to date with a change of its
advisory, which says the same thing as ``commented``). Nothing else is sent for an event whose
Issue or comment was already there (``already_exists`` and the like, a part added to a text that
had stopped, a comment that was found): it was told about when it was made. A notice is a
title, the CVE ids with the source's own severity word, whether the runbook needs review and the
URL of the Issue; the runbook itself is never sent.

One rule gives "needs review": the runbook that was made in this run says so. When this run made
no runbook for the event (an update comment, or a caught-up change on an Issue that an earlier run
made), the Issue carries a runbook built from an earlier text of the advisory, so the notice says
"needs review" (true) rather than claim that nothing needs it.

A notice that cannot be sent never stops the run: each try is a ``NotificationRecord`` (sent or
failed, with a one-line reason that holds no URL or key; the parts of ``notify`` see to that), and
the next notice and the next destination are tried. Nothing is retried.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from advisory_runbook.events import AdvisoryUpdate, Event, NewRelease, Report
from advisory_runbook.issues.layout import issue_title
from advisory_runbook.issues.model import NotificationRecord, PublishItem, PublishResult
from advisory_runbook.notify import Lang, Notice, NoticeKind, Notifier, NotifyError
from advisory_runbook.runbook.inputs import event_version
from advisory_runbook.runbook.pipeline import RunbookResult, event_key

#: What was done for an event -> the kind of notice it gives (nothing for the rest).
_KIND_OF_ACTION: dict[str, NoticeKind] = {
    "created": "issue_created",
    "update_issue_created": "issue_created",
    "commented": "update_commented",
}


def _one_line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit] or "failed"


def _subject(event: Event) -> str:
    if isinstance(event, AdvisoryUpdate):
        return event.advisory.advisory_id
    return event_version(event)


def _cves(event: Event) -> tuple[tuple[str, str | None], ...]:
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    found: dict[str, str | None] = {}
    for adv in advisories:
        word = adv.severity.value if adv.severity is not None else None
        for cve in adv.cve_ids:
            if found.get(cve) is None:
                found[cve] = word
    return tuple(sorted(found.items()))


def issue_notices(
    report: Report,
    publish: PublishResult,
    result: RunbookResult,
    *,
    lang: Lang,
    now: datetime,
) -> list[Notice]:
    """The notices for the Issues and comments that this run made, in the report's order."""
    items: dict[str, PublishItem] = {i.event_key: i for i in publish.results}
    made = {r.event_key: r for r in result.results}
    notices: list[Notice] = []
    for event in report.events:
        key = event_key(event)
        item = items.get(key)
        if item is None or item.status != "success" or item.action is None:
            continue
        kind = _KIND_OF_ACTION.get(item.action)
        if kind is None and item.action == "already_exists" and item.caught_up_urls:
            kind = "update_commented"
        if kind is None or item.issue_url is None:
            continue
        built = made.get(key)
        notices.append(
            Notice(
                kind=kind,
                event_key=key,
                product=event.product.value,
                version=_subject(event),
                title=issue_title(event, lang),
                cves=_cves(event),
                needs_review=True if built is None else bool(built.needs_review),
                issue_url=item.issue_url,
                generated_at=now,
            )
        )
    return notices


def send_notice(notifiers: Sequence[Notifier], notice: Notice) -> list[NotificationRecord]:
    """Send ``notice`` to every destination; one record per destination, in order."""
    records: list[NotificationRecord] = []
    for notifier in notifiers:
        status = "sent"
        reason: str | None = None
        try:
            notifier.send(notice)
        except NotifyError as exc:
            status, reason = "failed", _one_line(str(exc))
        except Exception as exc:  # a broken destination must not stop the others
            status, reason = "failed", f"{notifier.name}: unexpected error: {type(exc).__name__}"
        records.append(
            NotificationRecord.model_validate(
                {
                    "target": notifier.name,
                    "kind": notice.kind,
                    "event_key": notice.event_key,
                    "status": status,
                    "reason": reason,
                }
            )
        )
    return records
