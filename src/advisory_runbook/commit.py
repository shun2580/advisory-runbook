"""Move the processed record forward for the events that went all the way through.

``check --no-write-state --pending-state pending.json`` leaves the real record alone and writes
the whole *updated* record to a side file. Once the runbooks (``result.json``) and the Issues
(``publish.json``) are made, ``commit_state`` takes from that side file only what is safe:

* an event that failed **anywhere** (runbook, validation, Issue) keeps its old record (no record
  at all if there was none), so the next ``check`` reports it again;
* every other record moves to the value in the side file: the records of the events that went
  through, and the records that never became an event (an ended series, "no fix stated", the
  tool's first reading);
* a product that failed to be read is not changed at all.

The rules and the whole chain are in ``docs/state.md`` §7. Nothing here talks to the network.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from advisory_runbook.events import Event, NewCve, NewRelease, Report
from advisory_runbook.issues.model import PublishResult
from advisory_runbook.models import Product
from advisory_runbook.runbook.pipeline import EventResult, RunbookResult
from advisory_runbook.state import (
    ProductState,
    State,
    StateError,
    load_state,
    parse_state,
    save_state,
)

# Exit codes of ``commit-state`` (also in docs/state.md). They differ from the 2 / 3 of
# ``check``, the 4 / 5 of ``runbook`` and the shared 64.
EXIT_COMMIT_INPUT: Final = 6  # an input cannot be read, is not valid, or the inputs disagree
EXIT_COMMIT_WRITE: Final = 7  # the record could not be written (the old one is still there)

SUMMARY_SCHEMA_VERSION: Final = 1


class CommitInputError(Exception):
    """An input of ``commit-state`` is unreadable, invalid, or does not fit the others.

    Nothing is written. One line, no secret values (none are ever read here)."""


# ---------------------------------------------------------------------------
# what is read of the Issue step's result
# ---------------------------------------------------------------------------

#: A publish ``action`` that means "the Issue (or comment) was already there": it was made by an
#: earlier run, from a runbook that passed every check. So the event's runbook and Issue have both
#: gone through at some time, even if this run made no runbook for it.
ALREADY_THERE: Final = frozenset({"already_exists", "update_issue_exists", "comment_exists"})


class PublishEntry(Protocol):
    """What is read of one event of the Issue step's result (``PublishResult.results[i]``)."""

    @property
    def event_key(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def product(self) -> Product: ...
    @property
    def status(self) -> str: ...
    @property
    def action(self) -> str | None: ...
    @property
    def stage(self) -> str | None: ...
    @property
    def reason(self) -> str | None: ...


class PublishLike(Protocol):
    """The Issue step's result, as far as it is read here. Notifications are not read at all:
    the Issue is the work, and a notification that fails never holds the record back."""

    @property
    def results(self) -> Sequence[PublishEntry]: ...


# ---------------------------------------------------------------------------
# reading the other inputs
# ---------------------------------------------------------------------------


def read_report(path: Path) -> Report:
    try:
        report = Report.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CommitInputError(f"cannot use the report {path}: {_line(exc)}") from exc
    if report.mode != "check":
        raise CommitInputError(
            f"the report {path} is a {report.mode!r} report: only a 'check' report moves the record"
        )
    return report


def read_result(path: Path) -> RunbookResult:
    try:
        return RunbookResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CommitInputError(f"cannot use the runbook result {path}: {_line(exc)}") from exc


def read_publish(path: Path) -> PublishResult:
    """``publish.json`` as the Issue step writes it (its own model: a changed form is loud)."""
    try:
        return PublishResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CommitInputError(f"cannot use the publish file {path}: {_line(exc)}") from exc


def read_pending(path: Path) -> State:
    try:
        return parse_state(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, StateError) as exc:
        raise CommitInputError(f"cannot use the pending record {path}: {_line(exc)}") from exc


def _line(exc: BaseException) -> str:
    return " ".join(str(exc).split()) or type(exc).__name__


# ---------------------------------------------------------------------------
# events and the records they touch
# ---------------------------------------------------------------------------


def event_key(event: Event) -> str:
    """Who an event is, the same text as the runbook step gives it (a test holds them equal)."""
    product = event.product.value
    if isinstance(event, NewRelease):
        return f"{product}:release:{event.release.version}"
    if isinstance(event, NewCve):
        return f"{product}:cve:{event.advisory.advisory_id}"
    return f"{product}:update:{event.advisory.advisory_id}"


@dataclass(frozen=True)
class Touched:
    """The records one event stands for: ``releases[version]`` and ``advisories[id]``."""

    releases: frozenset[str]
    advisories: frozenset[str]


def touched_by(event: Event) -> Touched:
    """``new_release``: the release and each of its advisories. ``new_cve`` and
    ``advisory_update``: that one advisory."""
    if isinstance(event, NewRelease):
        return Touched(
            frozenset({event.release.version}),
            frozenset(a.advisory_id for a in event.advisories),
        )
    return Touched(frozenset(), frozenset({event.advisory.advisory_id}))


# ---------------------------------------------------------------------------
# the decision
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Held:
    """An event whose records were **not** moved, and why (one line)."""

    event_key: str
    reason: str


@dataclass(frozen=True)
class CommitOutcome:
    state: State
    #: The events whose records moved (their Issue, or comment, exists).
    advanced: tuple[str, ...]
    #: The events whose records stayed as they were. They come out of the next ``check`` again.
    held: tuple[Held, ...]


def _decide(
    report: Report, result: RunbookResult, publish: PublishLike
) -> tuple[list[str], list[Held]]:
    """Check the three files against each other and sort the events into moved and held.

    An event that has **no row** in the result or in the publish file is held (the record stays
    as it was): some runs leave events out on purpose, and what was not done is not a success. A
    row for an event the report does not have is a different matter: the files do not come from
    the same run, so nothing is written.
    """
    events = report.events
    keys = [event_key(e) for e in events]
    if len(set(keys)) != len(keys):
        raise CommitInputError("the report has two events with the same event_key")
    by_key = dict(zip(keys, events, strict=True))

    made: dict[str, EventResult] = {}
    for entry in result.results:
        if entry.event_key in made:
            raise CommitInputError(f"the runbook result has {entry.event_key!r} twice")
        event = by_key.get(entry.event_key)
        if event is None:
            raise CommitInputError(
                f"the runbook result has an event the report lacks: {entry.event_key!r}"
            )
        if entry.kind != event.kind or entry.product is not event.product:
            raise CommitInputError(
                f"the runbook result disagrees with the report on {entry.event_key}"
            )
        made[entry.event_key] = entry

    posted: dict[str, PublishEntry] = {}
    for item in publish.results:
        if item.event_key in posted:
            raise CommitInputError(f"the publish file has {item.event_key!r} twice")
        event = by_key.get(item.event_key)
        if event is None:
            raise CommitInputError(
                f"the publish file has an event the report lacks: {item.event_key!r}"
            )
        if item.kind != event.kind or item.product is not event.product:
            raise CommitInputError(
                f"the publish file disagrees with the report on {item.event_key}"
            )
        posted[item.event_key] = item

    moved: list[str] = []
    held: list[Held] = []
    for key in keys:
        reason = _why_held(made.get(key), posted.get(key))
        if reason is None:
            moved.append(key)
        else:
            held.append(Held(key, reason))
    return moved, held


def _why_held(made: EventResult | None, posted: PublishEntry | None) -> str | None:
    """``None`` = the event went through. Otherwise one line on why its record stays.

    It went through when the Issue step succeeded **and** either the runbook was made in this run
    or the Issue (comment) was already there (see ``ALREADY_THERE``).
    """
    if posted is None:
        return "the Issue step has no entry for it"
    if posted.status == "failed":
        detail = f" ({posted.stage}): {posted.reason}" if posted.reason else ""
        return f"Issue step failed{detail}"
    if posted.status == "not_attempted":
        if made is None:
            return "no runbook was made for it, and the Issue step did not run it"
        if made.status == "failed":
            return f"runbook failed ({made.stage}): {made.reason}"
        return "the Issue step did not run it"
    if made is not None and made.status == "success":
        return None
    if posted.action in ALREADY_THERE:
        return None
    if made is None:
        return "no runbook was made for it, and its Issue is not already there"
    return f"runbook failed ({made.stage}): {made.reason}"


def _check_pending_fits(report: Report, old: State, pending: State) -> None:
    """The side file must come from this report: a record from another run, or a hand-made
    one, is refused rather than mixed in."""
    for event in report.events:
        key = event_key(event)
        held_record = pending.products.get(event.product)
        if held_record is None:
            raise CommitInputError(f"the pending record has no {event.product.value} ({key})")
        touched = touched_by(event)
        for version in sorted(touched.releases):
            if version not in held_record.releases:
                raise CommitInputError(f"the pending record lacks the release of {key}")
        advisories = (
            {a.advisory_id: a for a in event.advisories}
            if isinstance(event, NewRelease)
            else {event.advisory.advisory_id: event.advisory}
        )
        for advisory_id in sorted(touched.advisories):
            record = held_record.advisories.get(advisory_id)
            if record is None or record.content_hash != advisories[advisory_id].content_hash():
                raise CommitInputError(
                    f"the pending record does not hold {advisory_id} as the report has it ({key})"
                )
    for name, outcome in report.products.items():
        if outcome.status != "ok" and pending.products.get(name) != old.products.get(name):
            raise CommitInputError(
                f"the pending record changes {name.value}, which the report did not read"
            )
    for name, product_record in pending.products.items():
        if name not in report.products and product_record != old.products.get(name):
            raise CommitInputError(
                f"the pending record changes {name.value}, which the report does not list"
            )


def plan_commit(
    old: State, pending: State, report: Report, result: RunbookResult, publish: PublishLike
) -> CommitOutcome:
    """The record after the events that went through are applied, and which events those are.

    Pure: nothing is read or written. Raises ``CommitInputError`` when the inputs do not fit
    each other. A product the report says failed is copied from ``old``, never from ``pending``.
    """
    moved, held = _decide(report, result, publish)
    _check_pending_fits(report, old, pending)

    held_keys = {h.event_key for h in held}
    blocked_releases: dict[Product, set[str]] = {}
    blocked_advisories: dict[Product, set[str]] = {}
    for event in report.events:
        if event_key(event) in held_keys:
            touched = touched_by(event)
            blocked_releases.setdefault(event.product, set()).update(touched.releases)
            blocked_advisories.setdefault(event.product, set()).update(touched.advisories)

    products: dict[Product, ProductState] = dict(old.products)
    for product, outcome in report.products.items():
        if outcome.status != "ok":
            continue  # not read this time: the record is not changed at all
        new = pending.products.get(product)
        if new is None:
            raise CommitInputError(f"the pending record lacks {product.value}, which was read")
        before = old.products.get(product)
        if before is None:
            # A product not recorded yet. If any of its events is held, it stays out of the record
            # altogether: the next run reads it as a first reading again and reports the held
            # events with the same notes (a partial record would report them without the notes).
            if product in blocked_releases or product in blocked_advisories:
                continue
            products[product] = new
            continue
        releases = dict(before.releases)
        for version, record in new.releases.items():
            if record != before.releases.get(version) and version not in blocked_releases.get(
                product, set()
            ):
                releases[version] = record
        advisories = dict(before.advisories)
        for advisory_id, advisory_record in new.advisories.items():
            if advisory_record != before.advisories.get(
                advisory_id
            ) and advisory_id not in blocked_advisories.get(product, set()):
                advisories[advisory_id] = advisory_record
        changed = releases != before.releases or advisories != before.advisories
        products[product] = ProductState(
            initialized_at=before.initialized_at,
            updated_at=new.updated_at if changed else before.updated_at,
            releases=releases,
            advisories=advisories,
        )

    state = State(
        initialized_at=old.initialized_at
        if old.initialized_at is not None
        else pending.initialized_at,
        products=products,
    )
    return CommitOutcome(state=state, advanced=tuple(moved), held=tuple(held))


def commit_state(
    old: State, pending: State, report: Report, result: RunbookResult, publish: PublishLike
) -> State:
    """The processed record after the events that went through are applied (pure).

    For a caller that holds the five inputs in memory; ``plan_commit`` also says which events
    were held, and ``commit_state_files`` does the reading and the writing.
    """
    return plan_commit(old, pending, report, result, publish).state


# ---------------------------------------------------------------------------
# the command
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CommitSummary:
    state_written: bool
    advanced: tuple[str, ...]
    held: tuple[Held, ...]

    def to_json(self) -> str:
        data: Mapping[str, object] = {
            "schema_version": SUMMARY_SCHEMA_VERSION,
            "state_written": self.state_written,
            "advanced": list(self.advanced),
            "held": [{"event_key": h.event_key, "reason": h.reason} for h in self.held],
        }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def commit_state_files(
    *,
    state_path: Path,
    pending_path: Path,
    report_path: Path,
    result_path: Path,
    publish_path: Path,
) -> CommitSummary:
    """Read the five files, move the record for the events that went through, and write it if
    it changed.

    Raises ``CommitInputError`` (nothing written) or ``OSError`` (the write failed; the old record
    is intact: the write is atomic).
    """
    try:
        old = load_state(state_path)
    except StateError as exc:
        raise CommitInputError(str(exc)) from exc
    pending = read_pending(pending_path)
    report = read_report(report_path)
    result = read_result(result_path)
    publish = read_publish(publish_path)
    outcome = plan_commit(old, pending, report, result, publish)
    written = save_state(state_path, outcome.state)
    return CommitSummary(state_written=written, advanced=outcome.advanced, held=outcome.held)


__all__ = [
    "ALREADY_THERE",
    "EXIT_COMMIT_INPUT",
    "EXIT_COMMIT_WRITE",
    "CommitInputError",
    "CommitOutcome",
    "CommitSummary",
    "Held",
    "PublishEntry",
    "PublishLike",
    "commit_state",
    "commit_state_files",
    "event_key",
    "plan_commit",
    "read_pending",
    "read_publish",
    "read_report",
    "read_result",
    "touched_by",
]
