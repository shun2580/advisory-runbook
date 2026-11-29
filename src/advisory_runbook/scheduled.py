"""The two ways to run the whole chain: ``run-scheduled`` and ``run-manual``. See
``docs/scheduled.md`` for the chain, the files each step makes and the exit codes.

``run_scheduled`` is the periodic run. In this order: ``check`` (the updated record goes to a
side file) -> the record of failures is read -> **before the skill is called**, every event is
looked up among the Issues (an Issue that carries its mark settles it) -> runbooks -> Issues ->
notices -> what failed is put in the record of failures -> the one failures Issue is written ->
the reminders and the notice of a new failures Issue -> the record of failures is saved -> the
record of what is processed is moved forward for the events that went through.

``run_manual`` builds the runbook of one named release: ``release`` -> look-up -> runbook -> Issue
-> notice. It reads and writes neither ``state.json`` nor ``failures.json``.

Neither function raises for a failing event, a failing destination or a failing step of the
chain: that is a line of the result and, for the scheduled run, an item of the record of failures.
"""

from __future__ import annotations

import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from advisory_runbook.commit import (
    ALREADY_THERE,
    CommitInputError,
    commit_state_files,
)
from advisory_runbook.events import AdvisoryUpdate, Event, NewRelease, Report
from advisory_runbook.failures import (
    FailureItem,
    Failures,
    FailuresError,
    HumanInfo,
    ItemKey,
    Observation,
    Observed,
    failure_issue_notice_title,
    load_failures,
    needs_human,
    renotify_notice_title,
    save_failures,
    sync_failure_issue,
    update_failures,
)
from advisory_runbook.failures.issue import FailureIssueResult
from advisory_runbook.generate import Generated, Skip, generate_and_publish
from advisory_runbook.github.api import GitHubApi, GitHubError
from advisory_runbook.http import HttpClient
from advisory_runbook.issues.model import NotificationRecord, PublishResult
from advisory_runbook.models import Product
from advisory_runbook.notices import issue_notices, send_notice
from advisory_runbook.notify import Notice, Notifier
from advisory_runbook.run import (
    ALL_PRODUCTS,
    SourceRegistry,
    run_check,
    run_release,
)
from advisory_runbook.runbook.inputs import event_version
from advisory_runbook.runbook.pipeline import Components, Lang, event_key
from advisory_runbook.runbook.rules import RuleSet
from advisory_runbook.state import StateError

# Exit codes of ``run-scheduled`` and ``run-manual``. They differ from the 2 / 3 of ``check``, the
# 4 / 5 of ``runbook``, the 6 / 7 of ``commit-state`` and the 64 that every command shares.
EXIT_OK: Final = 0  # everything went through, and nothing is failing
#: The run went through, but something failed or is still failing (a product could not be read, a
#: runbook or an Issue could not be made, a notice could not be sent, no login secret, an event
#: that needs a person). The workflow is red so that GitHub's own failure notice goes out.
EXIT_FAILED: Final = 8
#: Nothing was processed: the record of what is processed or of failures cannot be read, GitHub is
#: not set up, the rule files cannot be read, or the working folder cannot be written.
EXIT_NOT_STARTED: Final = 9
#: The run went through, but a record could not be saved (the old record is intact).
EXIT_NOT_RECORDED: Final = 10

#: The names ``runbook/claude.py`` hands to the child as a way to log in (its ``LOGIN_ENV_NAMES``
#: without ``CLAUDE_CONFIG_DIR``, which is where a login lives and not a secret).
#: ``ANTHROPIC_AUTH_TOKEN`` is counted too: with the subscription token it would mix the billing
#: routes just as the API key does.
LOGIN_SECRETS: Final = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
#: The variables that select a cloud provider as the way to log in. They rank first in Claude
#: Code's order of credentials (code.claude.com authentication page: "Cloud provider credentials,
#: when ``CLAUDE_CODE_USE_BEDROCK``, ``CLAUDE_CODE_USE_VERTEX``, or ``CLAUDE_CODE_USE_FOUNDRY`` is
#: set"). They count as **one** way to log in, together, and only when ``--pass-env`` hands them
#: to the child (``claude.py`` copies nothing else) and the value is not empty (the env-vars page:
#: "Claude Code treats the empty value as unset for provider selection").
CLOUD_ROUTES: Final = (
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)
NO_LOGIN: Final = (
    "no login secret is set (CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY, or a cloud provider "
    "variable handed over with --pass-env); Claude was not called"
)
_MANY_LOGINS: Final = (
    "more than one way to log in is set ({names}): only one of them is used, and it may not be the "
    "one meant, so the billing route could change without anyone noticing; set only one. "
    "Claude was not called"
)
STATE_FILE: Final = "state.json"
FAILURES_FILE: Final = "failures.json"
_MAX_REASON: Final = 300

_KIND_ORDER: Final = {"auth": 0, "fetch": 1, "runbook": 2, "issue": 3, "notify": 4}


@dataclass(frozen=True)
class Services:
    """What the run talks to. A test puts fakes here; the command line puts the real ones."""

    client: HttpClient
    registry: SourceRegistry
    components: Components
    api: GitHubApi
    notifiers: Sequence[Notifier]


def login_problem(environ: Mapping[str, str], pass_env: Collection[str] = ()) -> str | None:
    """Why Claude must not be called, or ``None`` when exactly one way to log in is set.

    The ways to log in are the secrets of ``LOGIN_SECRETS`` and, all together as one, the cloud
    provider variables of ``CLOUD_ROUTES`` that ``pass_env`` hands to the child and that have a
    value. A cloud variable that is not handed over never reaches the child, so it is not counted.

    Only whether a value is there is looked at (a secret of spaces only is not there; a cloud
    variable counts with any value that is not empty, since the pages do not say which values
    switch it off and counting more fails on the side of telling someone); the names are the only
    thing that ever reaches a message. None: nothing to log in with. Two or more: a cloud provider
    wins over the API key and the auth token, and those win over the subscription token, so the
    run would be billed to another route unnoticed. Only the names that are set are put in the
    message.
    """
    present = [name for name in LOGIN_SECRETS if environ.get(name, "").strip()]
    handed = frozenset(pass_env)
    cloud = [name for name in CLOUD_ROUTES if name in handed and environ.get(name, "")]
    ways = len(present) + (1 if cloud else 0)
    if ways == 0:
        return NO_LOGIN
    if ways > 1:
        named = [*present, *cloud]
        names = f"{', '.join(named[:-1])} and {named[-1]}"
        return _MANY_LOGINS.format(names=names)
    return None


def _log(message: str) -> None:
    print(f"advisory_runbook: {message}", file=sys.stderr)


def _one_line(text: str, limit: int = _MAX_REASON) -> str:
    return " ".join(text.split())[:limit] or "failed"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _subject(event: Event) -> str:
    if isinstance(event, AdvisoryUpdate):
        return event.advisory.advisory_id
    return event_version(event)


def _info(event: Event) -> HumanInfo:
    """The top of the runbook in short: what a person needs to start it by hand."""
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    cves = sorted({c for a in advisories for c in a.cve_ids})
    urls = {u for a in advisories for u in a.evidence_urls}
    if isinstance(event, NewRelease):
        urls.update(event.release.evidence_urls)
    return HumanInfo(version=_subject(event), cves=tuple(cves), urls=tuple(sorted(urls)))


# ---------------------------------------------------------------------------
# what the run saw -> the observation of failures
# ---------------------------------------------------------------------------


def observe(
    report: Report,
    gen: Generated,
    notifications: Sequence[NotificationRecord],
    *,
    login_problem: str | None,
    configured: frozenset[str],
) -> Observation:
    """The failures of this run, and the events whose runbook is known to work.

    * a product that could not be read: ``fetch``;
    * a runbook that failed: ``runbook`` (counted toward "three in a row" only when the skill was
      called); an event the skill was not run for (a person is needed; no login secret):
      ``runbook`` that is not counted;
    * an Issue that could not be made: ``issue`` (an event that was only not run is not an Issue
      failure; it is already a ``runbook`` item);
    * a notice that could not be sent: ``notify``;
    * no login secret: ``auth``.

    An event whose Issue was found without building anything, or whose runbook was built and
    checked, has its count of failed runbooks dropped.
    """
    events: dict[str, Event] = {event_key(e): e for e in report.events}
    published = {i.event_key: i for i in gen.publish.results}
    failures: list[Observed] = []
    succeeded: set[str] = set(gen.settled)
    fetch_failed: set[Product] = set()

    for product, outcome in report.products.items():
        if outcome.status == "failed":
            fetch_failed.add(product)
            failures.append(
                Observed(
                    kind="fetch",
                    stage=outcome.failure_stage or "fetch",
                    reason=outcome.failure_reason or "the product could not be read",
                    product=product,
                )
            )

    for built in gen.result.results:
        item = published.get(built.event_key)
        if built.status == "success":
            succeeded.add(built.event_key)
        elif item is not None and item.status == "success" and item.action in ALREADY_THERE:
            succeeded.add(built.event_key)  # the Issue turned up meanwhile: it is settled
        else:
            failures.append(
                Observed(
                    kind="runbook",
                    stage=built.stage or "claude",
                    reason=built.reason or "the runbook could not be made",
                    product=built.product,
                    event_key=built.event_key,
                    info=_info(events[built.event_key]),
                    attempted=built.claude_called,
                )
            )

    for key, skip in gen.skipped.items():
        event = events[key]
        failures.append(
            Observed(
                kind="runbook",
                stage=skip.stage,
                reason=skip.reason,
                product=event.product,
                event_key=key,
                info=_info(event),
                attempted=False,
            )
        )

    for item in gen.publish.failed:
        failures.append(
            Observed(
                kind="issue",
                stage="issue",
                reason=item.reason or "the Issue could not be made",
                product=item.product,
                event_key=item.event_key,
            )
        )

    failures.extend(_notify_failures(notifications, events))

    if login_problem is not None:
        failures.append(Observed(kind="auth", stage="claude", reason=login_problem))

    targets_ok = frozenset(
        t
        for t in ("slack", "generic")
        if t not in configured or any(n.target == t and n.status == "sent" for n in notifications)
    )
    return Observation(
        failures=tuple(failures),
        generation_succeeded=frozenset(succeeded),
        fetch_failed=frozenset(fetch_failed),
        notify_targets_ok=targets_ok,
    )


def _notify_failures(
    notifications: Sequence[NotificationRecord], events: Mapping[str, Event]
) -> list[Observed]:
    out: list[Observed] = []
    for n in notifications:
        if n.status != "failed":
            continue
        event = events.get(n.event_key) if n.event_key is not None else None
        out.append(
            Observed(
                kind="notify",
                stage=n.target,
                reason=n.reason or "the notice could not be sent",
                product=event.product if event is not None else None,
                event_key=n.event_key,
            )
        )
    return out


def add_late_failures(
    prev: Failures, record: Failures, late: Sequence[Observed], now: datetime
) -> Failures:
    """Put failures found **after** ``update_failures`` into ``record``.

    These come from the notices about the failures themselves (the new failures Issue, a
    reminder) and from writing the failures Issue: they could not be seen before the record was
    made. A failure already in ``record`` is left as it is (it is already counted this run). A
    new one continues what ``prev`` had for it (first time, count + 1) or starts at 1.
    """
    if not late:
        return record
    now_items = {i.key: i for i in record.items}
    before = {i.key: i for i in prev.items}
    for o in late:
        if o.key in now_items:
            continue
        old = before.get(o.key)
        now_items[o.key] = FailureItem(
            kind=o.kind,
            product=o.product,
            event_key=o.event_key,
            stage=o.stage,
            reason=_one_line(o.reason),
            first_failed_at=old.first_failed_at if old else now,
            last_failed_at=now,
            consecutive=old.consecutive + 1 if old else 1,
            renotified=old.renotified if old else False,
            needs_human=False,
            info=o.info,
        )
    ordered = sorted(
        now_items.values(),
        key=lambda i: (
            _KIND_ORDER[i.kind],
            i.product.value if i.product else "",
            i.event_key or "",
            i.stage,
        ),
    )
    return record.model_copy(update={"items": tuple(ordered)})


def clear_delivered_notify_items(
    record: Failures, late_records: Sequence[NotificationRecord], *, issue_written: bool
) -> Failures:
    """Drop the ``notify`` items of a destination that the notices about the failures reached.

    ``late_records`` are the notices sent after the failures Issue was written (the new failures
    Issue, the reminders). A destination is cleared only when **all three** hold:

    1. the failures Issue was written (``issue_written``): the items are already in its body, so
       nothing is hidden by dropping them from the record;
    2. at least one of those notices went to that destination and **every** one of them to it was
       ``sent`` (a ``failed`` among them, or none at all, keeps the items);
    3. the items are of that destination only: a Slack notice that arrived does not clear the
       items of the generic webhook, and the other way round.

    Every ``notify`` item of that destination goes, the ones of this run and the ones carried over
    from an earlier run. Items of any other kind are never touched. This does not change the exit
    code: a run in which a notice failed stays red (see ``run_scheduled``).
    """
    if not issue_written:
        return record
    reached = {n.target for n in late_records if n.status == "sent"}
    broken = {n.target for n in late_records if n.status != "sent"}
    clear = reached - broken
    if not clear:
        return record
    kept = tuple(i for i in record.items if not (i.kind == "notify" and i.stage in clear))
    if len(kept) == len(record.items):
        return record
    return record.model_copy(update={"items": kept})


# ---------------------------------------------------------------------------
# the scheduled run
# ---------------------------------------------------------------------------


def _blocked(report: Report, prev: Failures, *, login_problem: str | None) -> dict[str, Skip]:
    """The events the skill must not be run for, and why."""
    old = {i.event_key: i for i in prev.items if i.kind == "runbook" and i.event_key}
    blocked: dict[str, Skip] = {}
    for event in report.events:
        key = event_key(event)
        if needs_human(prev, key):
            item = old.get(key)
            blocked[key] = Skip(
                stage=item.stage if item else "claude",
                reason=item.reason
                if item
                else "the runbook failed to be made three times in a row",
            )
        elif login_problem is not None and not isinstance(event, AdvisoryUpdate):
            blocked[key] = Skip(stage="claude", reason=login_problem)
    return blocked


def _send_all(notifiers: Sequence[Notifier], notices: Sequence[Notice]) -> list[NotificationRecord]:
    records: list[NotificationRecord] = []
    for notice in notices:
        records.extend(send_notice(notifiers, notice))
    return records


def run_scheduled(
    *,
    state_dir: Path,
    out_dir: Path,
    lang: Lang,
    plugin_dir: Path,
    rules: RuleSet,
    record_dir: Path | None,
    timeout_s: float,
    services: Services,
    environ: Mapping[str, str],
    now: datetime,
    pass_env: Sequence[str] = (),
) -> int:
    """One periodic run (see the module doc). Returns the exit code (``EXIT_*``). ``pass_env`` is
    the names handed to the skill call (``--pass-env``); it decides whether a cloud provider
    variable counts as a way to log in."""
    state_path = state_dir / STATE_FILE
    failures_path = state_dir / FAILURES_FILE
    report_path = out_dir / "report.json"
    pending_path = out_dir / "pending.json"
    result_path = out_dir / "result.json"
    publish_path = out_dir / "publish.json"
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        prev = load_failures(failures_path)
    except FailuresError as exc:
        _log(f"run-scheduled: the record of failures cannot be used: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED
    except OSError as exc:
        _log(f"run-scheduled: cannot prepare the working folder: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED

    # 1. detect: the real record is left alone (the tool's very first run is written by check)
    try:
        report = run_check(
            ALL_PRODUCTS,
            client=services.client,
            state_path=state_path,
            now=now,
            today=now.date(),
            registry=services.registry,
            write_state=False,
            pending_state_path=pending_path,
        )
        _write(report_path, report.model_dump_json(indent=2) + "\n")
    except StateError as exc:
        _log(f"run-scheduled: the record cannot be used: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED
    except OSError as exc:
        _log(f"run-scheduled: cannot write the detection files: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED
    for product, outcome in report.products.items():
        if outcome.status == "failed":
            _log(f"{product.value} FAILED ({outcome.failure_stage}): {outcome.failure_reason}")

    # 2. look up, build, publish (no skill is called for an event whose Issue exists)
    problem = login_problem(environ, pass_env)
    if problem is not None:
        _log(f"run-scheduled: {problem}")
    gen = generate_and_publish(
        report,
        api=services.api,
        lang=lang,
        out_dir=out_dir,
        plugin_dir=plugin_dir,
        rules=rules,
        components=services.components,
        now=now,
        timeout_s=timeout_s,
        record_dir=record_dir,
        blocked=_blocked(report, prev, login_problem=problem),
    )
    for built in gen.result.failed:
        _log(f"{built.product.value} {built.subject} FAILED ({built.stage}): {built.reason}")
    for item in gen.publish.failed:
        _log(f"{item.event_key} Issue FAILED ({item.stage}): {item.reason}")

    # 3. tell about the Issues and comments that were made
    notifications = _send_all(
        services.notifiers, issue_notices(report, gen.publish, gen.result, lang=lang, now=now)
    )

    # 4. what failed -> the record of failures -> the failures Issue
    configured = frozenset(n.name for n in services.notifiers)
    observation = observe(report, gen, notifications, login_problem=problem, configured=configured)
    update = update_failures(prev, observation, now)
    record = update.record
    sync, sync_error = _sync(services.api, record, now, lang)
    late: list[Observed] = []
    late_notices: list[Notice] = []
    if sync_error is not None:
        _log(f"run-scheduled: the failures Issue could not be written: {sync_error}")
        late.append(
            Observed(
                kind="issue",
                stage="failure_issue",
                reason=f"the failures Issue could not be written: {sync_error}",
            )
        )
    url = sync.url if sync is not None and not sync.closed else None
    if sync is not None and sync.created and url is not None:
        late_notices.append(
            Notice(
                kind="failure_issue",
                event_key=None,
                product=None,
                version=None,
                title=failure_issue_notice_title(record, lang),
                cves=(),
                needs_review=False,
                issue_url=url,
                generated_at=now,
            )
        )
    unsent: set[ItemKey] = set()
    for due in update.renotify:
        if url is None:
            unsent.add(due.key)  # no Issue to point to: the reminder is tried again next run
            continue
        late_notices.append(
            Notice(
                kind="failure_renotify",
                event_key=due.event_key,
                product=due.product.value if due.product is not None else None,
                version=None,
                title=renotify_notice_title(due, lang),
                cves=(),
                needs_review=False,
                issue_url=url,
                generated_at=now,
            )
        )
    if unsent:
        record = record.model_copy(
            update={
                "items": tuple(
                    i.model_copy(update={"renotified": False}) if i.key in unsent else i
                    for i in record.items
                )
            }
        )
    late_records = _send_all(services.notifiers, late_notices)
    notifications.extend(late_records)
    late.extend(_notify_failures(late_records, {event_key(e): e for e in report.events}))
    record = add_late_failures(prev, record, late, now)
    record = clear_delivered_notify_items(
        record, late_records, issue_written=sync_error is None and url is not None
    )
    for n in late_records:
        if n.status == "failed":
            _log(f"run-scheduled: a {n.kind} notice to {n.target} failed: {n.reason}")

    # 5. save the record of failures, then move the record of what is processed
    not_recorded = False
    try:
        save_failures(failures_path, record)
    except OSError as exc:
        _log(f"run-scheduled: cannot save the record of failures: {_one_line(str(exc))}")
        not_recorded = True
    published = PublishResult(results=gen.publish.results, notifications=tuple(notifications))
    state_written = report.state_written  # true on the tool's very first run (check wrote it)
    advanced: tuple[str, ...] = ()
    try:
        _write(result_path, gen.result.model_dump_json(indent=2) + "\n")
        _write(publish_path, published.model_dump_json(indent=2) + "\n")
        summary = commit_state_files(
            state_path=state_path,
            pending_path=pending_path,
            report_path=report_path,
            result_path=result_path,
            publish_path=publish_path,
        )
        state_written, advanced = state_written or summary.state_written, summary.advanced
        for held in summary.held:
            _log(f"record kept as it was for {held.event_key}: {held.reason}")
    except CommitInputError as exc:
        _log(f"run-scheduled: the record was not moved: {_one_line(str(exc))}")
        not_recorded = True
    except OSError as exc:
        _log(f"run-scheduled: the record could not be written: {_one_line(str(exc))}")
        not_recorded = True

    _log(_summary("scheduled", report, gen, notifications, record, state_written, advanced))
    if not_recorded:
        return EXIT_NOT_RECORDED
    # red when something is still failing, and also when a notice was lost in this very run, even
    # if its items were just cleared: the loss must not be hidden from the Actions screen
    lost = any(n.status == "failed" for n in notifications)
    return EXIT_FAILED if record.items or lost else EXIT_OK


def _sync(
    api: GitHubApi, record: Failures, now: datetime, lang: Lang
) -> tuple[FailureIssueResult | None, str | None]:
    try:
        return sync_failure_issue(api, record, now, lang), None
    except GitHubError as exc:
        return None, _one_line(str(exc))
    except Exception as exc:  # the rest of the run must still go on
        return None, f"unexpected error: {type(exc).__name__}"


def _summary(
    mode: str,
    report: Report,
    gen: Generated,
    notifications: Sequence[NotificationRecord],
    record: Failures | None,
    state_written: bool,
    advanced: Sequence[str],
) -> str:
    """One line for the Actions log. Counts only; the first run is told by ``events=0``,
    ``claude_called=0`` and ``issues_created=0``."""
    items = gen.publish.results
    created = sum(1 for i in items if i.action in ("created", "update_issue_created"))
    # an update comment written on an Issue found for the event (``already_exists`` brought up to
    # date) is a comment too: it is counted with ``commented``, as the notices count it
    commented = sum(1 for i in items if i.action == "commented" or i.caught_up_urls)
    called = sum(1 for r in gen.result.results if r.claude_called)
    sent = sum(1 for n in notifications if n.status == "sent")
    lost = sum(1 for n in notifications if n.status == "failed")
    parts = [
        f"{mode} run:",
        f"events={len(report.events)}",
        f"claude_called={called}",
        f"issues_created={created}",
        f"comments={commented}",
        f"already_there={len(gen.settled)}",
        f"not_run={len(gen.skipped)}",
        f"notices_sent={sent}",
        f"notices_failed={lost}",
    ]
    if record is not None:
        parts.append(f"failing_items={len(record.items)}")
        parts.append(f"state_written={'true' if state_written else 'false'}")
        parts.append(f"events_recorded={len(advanced)}")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# the manual run
# ---------------------------------------------------------------------------


def run_manual(
    *,
    product: Product,
    version: str,
    out_dir: Path,
    lang: Lang,
    plugin_dir: Path,
    rules: RuleSet,
    record_dir: Path | None,
    timeout_s: float,
    services: Services,
    environ: Mapping[str, str],
    now: datetime,
    pass_env: Sequence[str] = (),
) -> int:
    """One manual run for a named release. Neither ``state.json`` nor ``failures.json`` is read
    or written. Returns ``EXIT_OK`` or ``EXIT_FAILED`` (always ``EXIT_FAILED`` when the ways to
    log in are set wrongly; ``EXIT_NOT_STARTED`` when the working folder cannot be written).
    ``pass_env`` is as for ``run_scheduled``."""
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _log(f"run-manual: cannot prepare the working folder: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED
    report = run_release(
        product,
        version,
        client=services.client,
        now=now,
        today=now.date(),
        registry=services.registry,
    )
    problems = 0
    for name, outcome in report.products.items():
        if outcome.status == "failed":
            problems += 1
            _log(f"{name.value} FAILED ({outcome.failure_stage}): {outcome.failure_reason}")
    for note in report.notes:
        _log(note)
    try:
        _write(out_dir / "report.json", report.model_dump_json(indent=2) + "\n")
    except OSError as exc:
        _log(f"run-manual: cannot write the report: {_one_line(str(exc))}")
        return EXIT_NOT_STARTED

    problem = login_problem(environ, pass_env)
    if problem is not None:
        # A wrong login setup is a failure on its own, also when every Issue is found already:
        # whoever tries a manual run must see it red, not hidden behind a green exit.
        problems += 1
        _log(f"run-manual: {problem}")
    blocked = (
        {
            event_key(e): Skip(stage="claude", reason=problem)
            for e in report.events
            if not isinstance(e, AdvisoryUpdate)
        }
        if problem is not None
        else {}
    )
    gen = generate_and_publish(
        report,
        api=services.api,
        lang=lang,
        out_dir=out_dir,
        plugin_dir=plugin_dir,
        rules=rules,
        components=services.components,
        now=now,
        timeout_s=timeout_s,
        record_dir=record_dir,
        blocked=blocked,
    )
    for built in gen.result.failed:
        problems += 1
        _log(f"{built.product.value} {built.subject} FAILED ({built.stage}): {built.reason}")
    for item in gen.publish.failed:
        problems += 1
        _log(f"{item.event_key} Issue FAILED ({item.stage}): {item.reason}")
    for key, skip in gen.skipped.items():
        problems += 1
        _log(f"{key} was not run: {skip.reason}")

    notifications = _send_all(
        services.notifiers, issue_notices(report, gen.publish, gen.result, lang=lang, now=now)
    )
    for n in notifications:
        if n.status == "failed":
            problems += 1
            _log(f"run-manual: a {n.kind} notice to {n.target} failed: {n.reason}")
    published = PublishResult(results=gen.publish.results, notifications=tuple(notifications))
    try:
        _write(out_dir / "result.json", gen.result.model_dump_json(indent=2) + "\n")
        _write(out_dir / "publish.json", published.model_dump_json(indent=2) + "\n")
    except OSError as exc:
        _log(f"run-manual: cannot write the result files: {_one_line(str(exc))}")
        problems += 1
    _log(_summary("manual", report, gen, notifications, None, False, ()))
    return EXIT_FAILED if problems else EXIT_OK
