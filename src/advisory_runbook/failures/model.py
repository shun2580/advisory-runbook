"""The record of what is failing right now (``failures.json``).

The file lives next to ``state.json`` (format in ``docs/state.md``, section "the record of
failures"). It holds one item per failing thing, plus how many times in a row the runbook of an
event has failed to be generated. All functions here are pure except ``load_failures`` and
``save_failures``.

Reading is strict, like the processed-record file: an unreadable or invalid file raises
``FailuresError`` and nothing is written. Starting over silently would forget the counts that
keep a failing event from calling Claude again and again.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from advisory_runbook.models import Product

SCHEMA_VERSION: Final = 1

#: After this many failures in a row to generate the runbook of one ``event_key``, Claude is not
#: called for it any more (the next run, the fourth, only reports it as "needs a human").
MAX_GENERATION_FAILURES: Final = 3

#: An item that has been failing this long since its *first* failure is reported again, once.
RENOTIFY_AFTER: Final = timedelta(hours=24)

#: A reason is one line; a longer one is cut (the full text is in the Actions log).
MAX_REASON_CHARS: Final = 300

FailureKind = Literal["fetch", "runbook", "issue", "notify", "auth"]

_KIND_ORDER: Final[dict[str, int]] = {
    "auth": 0,
    "fetch": 1,
    "runbook": 2,
    "issue": 3,
    "notify": 4,
}

#: What identifies an item between runs: ``(kind, product, event_key, target)``. ``target`` is the
#: stage only for ``notify`` (Slack and the generic webhook fail on their own); for every other
#: kind the stage may change while it is still the same failing thing.
ItemKey = tuple[str, str | None, str | None, str | None]


class FailuresError(Exception):
    """The failures file cannot be read or is not valid. Never fixed up silently."""


class _Rec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


def one_line(text: str, limit: int = MAX_REASON_CHARS) -> str:
    """Whitespace collapsed to single spaces; cut with ``…`` past ``limit`` characters."""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def make_key(kind: str, product: str | None, event_key: str | None, stage: str | None) -> ItemKey:
    return (kind, product, event_key, stage if kind == "notify" else None)


class HumanInfo(_Rec):
    """What a person needs to start the runbook by hand (the top of the runbook, in short)."""

    version: str | None = None
    cves: tuple[str, ...] = ()
    urls: tuple[str, ...] = ()


class FailureItem(_Rec):
    kind: FailureKind
    product: Product | None
    event_key: str | None
    stage: str
    reason: str
    first_failed_at: AwareDatetime
    last_failed_at: AwareDatetime
    #: How many runs in a row this item was seen failing (1 on the first).
    consecutive: int = Field(ge=1)
    #: The 24-hour reminder has been sent for this item (it is sent once per item).
    renotified: bool = False
    #: Three generations in a row failed: Claude is not called until a person runs it by hand.
    needs_human: bool = False
    info: HumanInfo | None = None

    @property
    def key(self) -> ItemKey:
        return make_key(self.kind, self.product, self.event_key, self.stage)


class Failures(_Rec):
    #: All three fields are required when reading: ``{}`` is a wrong shape, not an empty record.
    schema_version: Literal[1]
    items: tuple[FailureItem, ...]
    #: ``event_key`` -> runs in a row in which its runbook could not be generated (never 0).
    generation_failures: dict[str, int]

    @model_validator(mode="after")
    def _check(self) -> Failures:
        keys = [i.key for i in self.items]
        if len(set(keys)) != len(keys):
            raise ValueError("two items name the same failure")
        if any(n < 1 for n in self.generation_failures.values()):
            raise ValueError("a generation count must be 1 or more")
        return self


def empty_failures() -> Failures:
    return Failures(schema_version=SCHEMA_VERSION, items=(), generation_failures={})


@dataclass(frozen=True)
class Observed:
    """One failure seen in this run (T5 builds these from the results of each stage).

    ``attempted`` decides whether a ``runbook`` failure adds to the count of failed generations.
    It is true only when the result of the event is ``failed`` **and** ``claude_called`` is true.
    It is false when Claude was not called: no authentication secret, or the event was skipped
    because ``needs_human`` was already true, or the input could not be prepared. The item is
    still kept (it is still failing) but the count does not go up.
    """

    kind: FailureKind
    stage: str
    reason: str
    product: Product | None = None
    event_key: str | None = None
    info: HumanInfo | None = None
    attempted: bool = True

    @property
    def key(self) -> ItemKey:
        return make_key(self.kind, self.product, self.event_key, self.stage)


@dataclass(frozen=True)
class Observation:
    """Everything this run saw: its failures, and the events whose generation worked."""

    failures: tuple[Observed, ...] = ()
    #: ``event_key`` of every runbook that was generated and verified this run, or whose Issue
    #: was found (the record moves on). Its count of failed generations is dropped.
    generation_succeeded: frozenset[str] = frozenset()
    #: Products whose fetch failed this run. Their events could not be looked at, so their
    #: items of any other kind (``runbook``, ``issue``, ``notify``) are carried over unchanged
    #: instead of being taken as fixed.
    fetch_failed: frozenset[Product] = frozenset()
    #: Notification targets (``"slack"``, ``"generic"``) that sent successfully this run, or are
    #: no longer configured. A ``notify`` item that is not seen failing again stays until its
    #: target is in this set (a failed notification is not retried, so it would otherwise be
    #: forgotten at once).
    notify_targets_ok: frozenset[str] = frozenset()


@dataclass(frozen=True)
class FailureUpdate:
    record: Failures
    #: Items past 24 hours since their first failure that were not reminded yet. They are
    #: already marked ``renotified`` in ``record`` (the mark is set when the reminder is tried,
    #: so it goes out once; if sending fails, that shows up as a ``notify`` item).
    renotify: tuple[FailureItem, ...]


def _sort_key(item: FailureItem) -> tuple[int, str, str, str]:
    return (
        _KIND_ORDER[item.kind],
        item.product.value if item.product else "",
        item.event_key or "",
        item.stage,
    )


def update_failures(prev: Failures, observation: Observation, now: AwareDatetime) -> FailureUpdate:
    """The record after this run, and the items to remind about.

    * An item not seen this run is gone (it was fixed), with two exceptions that are carried
      over unchanged: an item (not ``fetch``) of a product in ``observation.fetch_failed``, and a
      ``notify`` item whose target is not in ``observation.notify_targets_ok``. An item seen
      again keeps its first failure time and its ``renotified`` flag; the other fields are the
      latest.
    * A runbook failure that was attempted adds one to the count of its ``event_key``; a
      success removes the count; an event not mentioned keeps its count (it is dropped only by
      a success or by ``clear_generation_count``).
    * ``needs_human`` is true on a runbook item whose count has reached
      ``MAX_GENERATION_FAILURES``.

    If the same failure is observed twice in one run, the later one wins.
    """
    overlap = {
        o.event_key
        for o in observation.failures
        if o.kind == "runbook" and o.attempted and o.event_key
    } & observation.generation_succeeded
    if overlap:
        raise ValueError(f"an event both succeeded and failed to generate: {sorted(overlap)}")

    counts = dict(prev.generation_failures)
    for event_key in observation.generation_succeeded:
        counts.pop(event_key, None)
    attempted_now = {
        o.event_key
        for o in observation.failures
        if o.kind == "runbook" and o.attempted and o.event_key
    }
    for event_key in attempted_now:
        counts[event_key] = counts.get(event_key, 0) + 1

    before = {i.key: i for i in prev.items}
    items: dict[ItemKey, FailureItem] = {}
    for o in observation.failures:
        old = before.get(o.key)
        needs = (
            o.kind == "runbook"
            and o.event_key is not None
            and counts.get(o.event_key, 0) >= MAX_GENERATION_FAILURES
        )
        items[o.key] = FailureItem(
            kind=o.kind,
            product=o.product,
            event_key=o.event_key,
            stage=o.stage,
            reason=one_line(o.reason),
            first_failed_at=old.first_failed_at if old else now,
            last_failed_at=now,
            consecutive=old.consecutive + 1 if old else 1,
            renotified=old.renotified if old else False,
            needs_human=needs,
            info=o.info,
        )
    for old in prev.items:
        if old.key in items or old.kind in ("fetch", "auth"):
            continue
        if old.kind == "notify":
            carried = old.stage not in observation.notify_targets_ok
        else:
            carried = old.product is not None and old.product in observation.fetch_failed
        if carried:
            items[old.key] = old
    marked: dict[ItemKey, FailureItem] = {}
    due: list[FailureItem] = []
    for key, item in items.items():
        if not item.renotified and now - item.first_failed_at >= RENOTIFY_AFTER:
            item = item.model_copy(update={"renotified": True})
            due.append(item)
        marked[key] = item
    ordered = tuple(sorted(marked.values(), key=_sort_key))
    record = Failures(
        schema_version=SCHEMA_VERSION,
        items=ordered,
        generation_failures=dict(sorted(counts.items())),
    )
    return FailureUpdate(record=record, renotify=tuple(sorted(due, key=_sort_key)))


def needs_human(failures: Failures, event_key: str) -> bool:
    """True once the runbook of ``event_key`` failed to generate 3 runs in a row.

    The caller must then not call Claude for it (it reports the item as needing a person).
    """
    return failures.generation_failures.get(event_key, 0) >= MAX_GENERATION_FAILURES


def clear_generation_count(failures: Failures, event_key: str) -> Failures:
    """The record without the count of ``event_key`` (a manual run produced its Issue)."""
    if event_key not in failures.generation_failures:
        return failures
    counts = {k: v for k, v in failures.generation_failures.items() if k != event_key}
    return failures.model_copy(update={"generation_failures": counts})


def dump_failures(failures: Failures) -> str:
    """Stable text form: sorted keys, 2-space indent, final newline (small git diffs)."""
    data = json.loads(failures.model_dump_json())
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def parse_failures(text: str) -> Failures:
    try:
        return Failures.model_validate_json(text)
    except ValidationError as exc:
        raise FailuresError(f"failures file is not valid: {exc}") from exc


def load_failures(path: Path) -> Failures:
    """Return the record in ``path``; a **missing** file is the empty record.

    Anything else wrong with the file raises ``FailuresError``.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return empty_failures()
    except (OSError, UnicodeDecodeError) as exc:
        raise FailuresError(f"cannot read failures file {path}: {exc}") from exc
    try:
        return parse_failures(text)
    except FailuresError as exc:
        raise FailuresError(f"{path}: {exc}") from exc


def save_failures(path: Path, failures: Failures) -> bool:
    """Write atomically; return ``False`` (file untouched) if the text would not change."""
    text = dump_failures(failures)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except (FileNotFoundError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True
