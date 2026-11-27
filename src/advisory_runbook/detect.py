"""New-arrival detection for one product: a pure function of (record, result, dates)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date

from pydantic import AwareDatetime

from advisory_runbook.events import (
    END_WARNING_DAYS,
    AdvisoryUpdate,
    Event,
    FieldChange,
    NewCve,
    NewRelease,
    SeriesStatus,
)
from advisory_runbook.models import (
    Advisory,
    Product,
    ProductSuccess,
    Release,
    SeriesSupport,
    series_of,
)
from advisory_runbook.state import (
    AdvisoryRecord,
    ProductState,
    ReleaseRecord,
    advisory_record,
    release_record,
    text_digest,
)

_UNREAD_FIX_NOTE = (
    "no fixed version could be read from the source: check the advisory (see review_reasons)"
)
_UNDATED_RELEASE_NOTE = (
    "the release date is not published, and this product was first read after the tool's "
    "first run: it may have come out since, so it is reported to be checked"
)
_UNDATED_ADVISORY_NOTE = (
    "the advisory has no date and no release in the source's list: this product was first "
    "read after the tool's first run, so it is reported to be checked"
)


@dataclass(frozen=True)
class Detection:
    events: tuple[Event, ...]
    state: ProductState
    #: ``True`` = the product had no record before. Recorded only on the tool's first run;
    #: read for the first time later, it still reports what came out since (see ``detect``).
    initialized: bool


def series_status(series: str, support: dict[str, SeriesSupport], today: date) -> SeriesStatus:
    """Status of ``series`` at ``today``.

    A series missing from the support table is ``"unknown"`` and is reported (see
    ``is_reportable``): dropping it would hide a security release only because a table
    lacks a row. A series that is over / not started is ``"ended"`` / ``"not_started"``.
    """
    entry = support.get(series)
    if entry is None:
        return SeriesStatus(
            series=series, support="unknown", ends_on=None, days_until_end=None, ending_soon=False
        )
    if entry.starts_on is not None and today < entry.starts_on:
        return SeriesStatus(
            series=series,
            support="not_started",
            ends_on=entry.ends_on,
            days_until_end=None,
            ending_soon=False,
        )
    if not entry.is_supported(today):
        return SeriesStatus(
            series=series,
            support="ended",
            ends_on=entry.ends_on,
            days_until_end=entry.days_until_end(today),
            ending_soon=False,
        )
    days = entry.days_until_end(today)
    return SeriesStatus(
        series=series,
        support="supported",
        ends_on=entry.ends_on,
        days_until_end=days,
        ending_soon=days is not None and days <= END_WARNING_DAYS,
    )


def is_reportable(status: SeriesStatus) -> bool:
    """Supported or unknown series are reported; ended / not-yet-started ones are not."""
    return status.support in ("supported", "unknown")


def _changes(old: AdvisoryRecord, new: Advisory) -> tuple[FieldChange, ...]:
    out: list[FieldChange] = []

    def add(name: str, a: object, b: object) -> None:
        if a != b:
            out.append(FieldChange(field=name, old=_show(a), new=_show(b)))

    add("severity", old.severity.value if old.severity else None, new.severity)
    add("cve_ids", old.cve_ids, tuple(sorted(new.cve_ids)))
    add("affected_versions", old.affected_versions, new.affected_versions)
    add("fixed_versions", old.fixed_versions, tuple(sorted(new.fixed_versions)))
    add("no_fix_stated", old.no_fix_stated, new.no_fix_stated)
    add("title", old.title, new.title)
    old_workaround = old.workaround_sha256
    new_workaround = text_digest(new.workaround)
    if old_workaround != new_workaround:
        out.append(
            FieldChange(
                field="workaround",
                old=_digest_label(old_workaround),
                new=_digest_label(new_workaround),
            )
        )
    old_digest = old.evidence_text_sha256
    new_digest = text_digest(new.evidence_text)
    if old_digest != new_digest:
        out.append(
            FieldChange(
                field="evidence_text",
                old=_digest_label(old_digest),
                new=_digest_label(new_digest),
            )
        )
    add("evidence_urls", old.evidence_urls, tuple(sorted(new.evidence_urls)))
    add("review_reasons", old.review_reasons, tuple(sorted(new.review_reasons)))
    if not out:
        out.append(FieldChange(field="content_hash", old=old.content_hash, new=new.content_hash()))
    return tuple(out)


def _digest_label(d: str | None) -> str | None:
    return None if d is None else f"sha256:{d[:12]}"


def _show(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, tuple):
        return ", ".join(str(v) for v in value) if value else "(none)"
    return str(getattr(value, "value", value))


def detect(
    prev: ProductState | None,
    result: ProductSuccess,
    *,
    now: AwareDatetime,
    today: date,
    tool_first_run: AwareDatetime | None = None,
) -> Detection:
    """Compare ``result`` with the record ``prev`` and return events and the new record.

    * ``prev is None`` and ``tool_first_run is None`` (the tool's very first run): record
      only, no events.
    * ``prev is None`` and ``tool_first_run`` is set (the product's earlier fetches
      failed): not a first run. Releases published on or after the day of the tool's first
      run are reported; an undated release or advisory is reported for review.
    * Only releases with a security fix are recorded and reported.
    * Releases / advisories of a series that is over (or not started) are recorded but
      not reported.
    * The returned record is ``prev`` plus everything seen now; nothing is ever removed.
    """
    product: Product = result.product
    support = {s.series: s for s in result.series}
    sec_releases = [r for r in result.releases if r.has_security_fix]

    if prev is None and tool_first_run is not None:
        return _first_read_after_the_tool_started(result, now, today, tool_first_run)

    if prev is None:
        state = ProductState(
            initialized_at=now,
            updated_at=now,
            releases={r.version: release_record(r, now) for r in sec_releases},
            advisories={
                a.advisory_id: advisory_record(a, first_seen_at=now, updated_at=now)
                for a in result.advisories
            },
        )
        return Detection(events=(), state=state, initialized=True)

    adv_by_id = {a.advisory_id: a for a in result.advisories}
    events: list[Event] = []
    new_releases: dict[str, ReleaseRecord] = {}
    covered: set[str] = set()

    for r in sorted(sec_releases, key=lambda x: _version_key(x.version)):
        if r.version in prev.releases:
            continue
        new_releases[r.version] = release_record(r, now)
        status = series_status(r.series, support, today)
        if not is_reportable(status):
            continue
        advisories = tuple(adv_by_id[i] for i in r.advisory_ids)
        covered.update(r.advisory_ids)
        events.append(NewRelease(product=product, release=r, advisories=advisories, series=status))

    advisories_state: dict[str, AdvisoryRecord] = {}
    for a in sorted(result.advisories, key=lambda x: x.advisory_id):
        old = prev.advisories.get(a.advisory_id)
        if old is not None and old.content_hash == a.content_hash():
            continue
        advisories_state[a.advisory_id] = advisory_record(
            a, first_seen_at=old.first_seen_at if old else now, updated_at=now
        )
        if a.advisory_id in covered:
            continue
        statuses = _reportable_series(product, a, support, today)
        if statuses is None:
            continue
        versions = _linked_versions(a, sec_releases)
        note = None if a.fixed_versions else _UNREAD_FIX_NOTE
        if old is None:
            events.append(
                NewCve(
                    product=product,
                    advisory=a,
                    release_versions=versions,
                    series=statuses,
                    review_note=note,
                )
            )
        else:
            events.append(
                AdvisoryUpdate(
                    product=product,
                    advisory=a,
                    changes=_changes(old, a),
                    release_versions=versions,
                    series=statuses,
                    review_note=note,
                )
            )

    changed = bool(new_releases or advisories_state)
    state = ProductState(
        initialized_at=prev.initialized_at,
        updated_at=now if changed else prev.updated_at,
        releases={**prev.releases, **new_releases},
        advisories={**prev.advisories, **advisories_state},
    )
    return Detection(events=tuple(events), state=state, initialized=False)


def _reportable_series(
    product: Product, advisory: Advisory, support: dict[str, SeriesSupport], today: date
) -> tuple[SeriesStatus, ...] | None:
    """Series fixed by the advisory that are not over, or ``None`` = nothing to report.

    * The source **states** there is no fix (``no_fix_stated``): ``None``. There is no
      release to act on; the advisory is recorded only.
    * No fixed version could be **read** (empty, not stated): an empty tuple. That is not
      "nothing to report": the advisory is reported for review, never dropped.
    * Otherwise the series that are not over; ``None`` if all of them are.
    """
    if not advisory.fixed_versions:
        return None if advisory.no_fix_stated else ()
    names = sorted({series_of(product, v) for v in advisory.fixed_versions})
    found = tuple(s for s in (series_status(n, support, today) for n in names) if is_reportable(s))
    return found or None


def _first_read_after_the_tool_started(
    result: ProductSuccess, now: AwareDatetime, today: date, tool_first_run: AwareDatetime
) -> Detection:
    """A product read successfully for the first time, but not on the tool's first run.

    Its earlier fetches failed, so what was published meanwhile was never reported.
    Reported, on the side of missing nothing:

    * a security release dated on or after the UTC day of the tool's first run (the same
      day counts: the time of day of a release is not known);
    * a security release with no date (Node.js), as a review item;
    * an advisory that no release explains (no date to tell) and one whose fixed version
      could not be read, as review items.

    Everything is recorded, so each is reported once.
    """
    product = result.product
    since = tool_first_run.astimezone(UTC).date()
    support = {s.series: s for s in result.series}
    sec_releases = [r for r in result.releases if r.has_security_fix]
    adv_by_id = {a.advisory_id: a for a in result.advisories}
    linked_ids = {i for r in sec_releases for i in r.advisory_ids}
    events: list[Event] = []
    covered: set[str] = set()

    for r in sorted(sec_releases, key=lambda x: _version_key(x.version)):
        if r.released_on is not None and r.released_on < since:
            continue
        status = series_status(r.series, support, today)
        if not is_reportable(status):
            continue
        covered.update(r.advisory_ids)
        events.append(
            NewRelease(
                product=product,
                release=r,
                advisories=tuple(adv_by_id[i] for i in r.advisory_ids),
                series=status,
                review_note=_UNDATED_RELEASE_NOTE if r.released_on is None else None,
            )
        )

    for a in sorted(result.advisories, key=lambda x: x.advisory_id):
        if a.advisory_id in covered:
            continue
        statuses = _reportable_series(product, a, support, today)
        if statuses is None:
            continue
        unread = not a.fixed_versions
        if not unread and a.advisory_id in linked_ids:
            continue  # dated through its release, which was too old to report
        events.append(
            NewCve(
                product=product,
                advisory=a,
                release_versions=_linked_versions(a, sec_releases),
                series=statuses,
                review_note=_UNREAD_FIX_NOTE if unread else _UNDATED_ADVISORY_NOTE,
            )
        )

    state = ProductState(
        initialized_at=now,
        updated_at=now,
        releases={r.version: release_record(r, now) for r in sec_releases},
        advisories={
            a.advisory_id: advisory_record(a, first_seen_at=now, updated_at=now)
            for a in result.advisories
        },
    )
    return Detection(events=tuple(events), state=state, initialized=True)


def _linked_versions(advisory: Advisory, releases: list[Release]) -> tuple[str, ...]:
    return tuple(
        sorted(
            (r.version for r in releases if advisory.advisory_id in r.advisory_ids),
            key=_version_key,
        )
    )


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))
