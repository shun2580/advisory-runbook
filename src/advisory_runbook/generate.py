"""The step that both ``run-scheduled`` and ``run-manual`` share: look up, build, publish.

For the events of one report:

1. **Look up what was made before** (no skill is run for this). ``publish_events`` is called with
   a runbook result that has no entry: an event whose Issue (or update comment) carries its mark
   is ``success`` / ``already_exists`` there, and nothing is made. So an event whose Issue exists
   (an earlier run stopped after making it, a person ran the event by hand, a person made the Issue
   by hand and put the mark in it) never spends a call of the skill. The list of Issues is read
   once and shared (``IssueIndex``).
2. **Build the runbooks** of the events that are left, except those the caller names in
   ``blocked`` (no login secret; three failures in a row). A blocked event is not run and is
   reported as skipped.
3. **Publish** those runbooks (the second call of ``publish_events``, on the events that were
   built).

Nothing here sends a notification, reads or writes a record of what is processed or what is
failing, or decides what counts as a failure of the run: the callers do (``docs/scheduled.md``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from advisory_runbook.events import Event, Report
from advisory_runbook.github.api import GitHubApi, GitHubError
from advisory_runbook.issues.index import IssueIndex
from advisory_runbook.issues.model import PublishItem, PublishResult
from advisory_runbook.issues.publish import publish_events
from advisory_runbook.runbook.pipeline import (
    EXIT_OK,
    Components,
    Lang,
    RunbookResult,
    event_key,
    run_runbook,
)
from advisory_runbook.runbook.rules import RuleSet


@dataclass(frozen=True)
class Skip:
    """Why the skill is not run for an event (one line each; no secret value in them)."""

    stage: str
    reason: str


@dataclass(frozen=True)
class Generated:
    #: The runbooks that were built: only the events the skill (or the update builder) ran for.
    result: RunbookResult
    #: One entry per event of the report, in the report's order. ``notifications`` is empty.
    publish: PublishResult
    #: Events whose Issue (or update comment) was already there: no runbook was made for them.
    settled: frozenset[str]
    #: Events that were not run, and why (only what the caller named in ``blocked``).
    skipped: Mapping[str, Skip]
    #: Set when the list of Issues could not be read: nothing was run or published.
    listing_error: str | None = None


def _line(text: str, limit: int = 300) -> str:
    return " ".join(text.split())[:limit] or "failed"


def _sub(report: Report, events: Sequence[Event]) -> Report:
    return report.model_copy(update={"events": tuple(events)})


def _empty_result(lang: Lang) -> RunbookResult:
    return RunbookResult(lang=lang, exit_code=EXIT_OK, results=())


def generate_and_publish(
    report: Report,
    *,
    api: GitHubApi,
    lang: Lang,
    out_dir: Path,
    plugin_dir: Path,
    rules: RuleSet,
    components: Components,
    now: datetime,
    timeout_s: float,
    record_dir: Path | None,
    blocked: Mapping[str, Skip],
) -> Generated:
    """Look up, build and publish every event of ``report`` (see the module doc).

    A failure of one event does not stop another. A ``GitHubError`` while reading the list of
    Issues stops everything (nothing is built: it could not be told what exists, and an Issue made
    without looking could be a second one); every event is then a ``failed`` item of the Issue step.
    """
    if not report.events:  # nothing to look up: GitHub is not asked
        return Generated(
            result=_empty_result(lang),
            publish=PublishResult(results=()),
            settled=frozenset(),
            skipped={},
        )
    index = IssueIndex(api)
    try:
        index.entries()
    except GitHubError as exc:
        reason = _line(f"could not list the Issues: {exc}")
        items = tuple(
            PublishItem(
                event_key=event_key(e),
                kind=e.kind,
                product=e.product,
                status="failed",
                stage="issue",
                reason=reason,
            )
            for e in report.events
        )
        return Generated(
            result=_empty_result(lang),
            publish=PublishResult(results=items),
            settled=frozenset(),
            skipped={},
            listing_error=reason,
        )

    first = publish_events(report, _empty_result(lang), api=api, lang=lang, index=index)
    by_key: dict[str, PublishItem] = {i.event_key: i for i in first.results}
    settled = frozenset(k for k, i in by_key.items() if i.status == "success")

    to_run: list[Event] = []
    skipped: dict[str, Skip] = {}
    for event in report.events:
        key = event_key(event)
        if key in settled:
            continue
        if key in blocked:
            skipped[key] = blocked[key]
        else:
            to_run.append(event)

    if not to_run:
        return Generated(
            result=_empty_result(lang),
            publish=PublishResult(results=tuple(by_key[event_key(e)] for e in report.events)),
            settled=settled,
            skipped=skipped,
        )

    sub = _sub(report, to_run)
    result = run_runbook(
        sub,
        out_dir=out_dir,
        lang=lang,
        plugin_dir=plugin_dir,
        rules=rules,
        components=components,
        now=now,
        timeout_s=timeout_s,
        record_dir=record_dir,
    )
    second = publish_events(sub, result, api=api, lang=lang, index=index)
    for item in second.results:
        by_key[item.event_key] = item
    return Generated(
        result=result,
        publish=PublishResult(results=tuple(by_key[event_key(e)] for e in report.events)),
        settled=settled,
        skipped=skipped,
    )
