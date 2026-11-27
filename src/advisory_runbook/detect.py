"""New-arrival detection for one product: a pure function of (record, result, dates)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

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


@dataclass(frozen=True)
class Detection:
    events: tuple[Event, ...]
    state: ProductState
    #: ``True`` = first time this product was seen: recorded only, no events by design.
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
) -> Detection:
    """Compare ``result`` with the record ``prev`` and return events and the new record.

    * ``prev is None`` (first run for the product): record only, no events.
    * Only releases with a security fix are recorded and reported.
    * Releases / advisories of a series that is over (or not started) are recorded but
      not reported.
    * The returned record is ``prev`` plus everything seen now; nothing is ever removed.
    """
    product: Product = result.product
    support = {s.series: s for s in result.series}
    sec_releases = [r for r in result.releases if r.has_security_fix]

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
        statuses = _relevant_series(product, a, support, today)
        if not statuses:
            continue
        versions = _linked_versions(a, sec_releases)
        if old is None:
            events.append(
                NewCve(product=product, advisory=a, release_versions=versions, series=statuses)
            )
        else:
            events.append(
                AdvisoryUpdate(
                    product=product,
                    advisory=a,
                    changes=_changes(old, a),
                    release_versions=versions,
                    series=statuses,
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


def _relevant_series(
    product: Product, advisory: Advisory, support: dict[str, SeriesSupport], today: date
) -> tuple[SeriesStatus, ...]:
    """Series fixed by the advisory that are not over. Empty = nothing to report
    (also when the advisory names no fixed version: there is no release to act on)."""
    names = sorted({series_of(product, v) for v in advisory.fixed_versions})
    found = (series_status(n, support, today) for n in names)
    return tuple(s for s in found if is_reportable(s))


def _linked_versions(advisory: Advisory, releases: list[Release]) -> tuple[str, ...]:
    return tuple(
        sorted(
            (r.version for r in releases if advisory.advisory_id in r.advisory_ids),
            key=_version_key,
        )
    )


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))
