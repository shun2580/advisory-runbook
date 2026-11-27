"""What the tool reports: events and the run report (the JSON output).

Three kinds of event are kept apart on purpose:

* ``new_release``   a security release not recorded before (carries its advisories);
* ``new_cve``       an advisory not recorded before that is *not* part of a new release
                    (a CVE attached later to an already-recorded release);
* ``advisory_update`` an advisory already recorded whose content changed (severity,
                    affected / fixed versions, CVE added later, text ...).

An advisory that arrives with a new release is reported once, inside the release.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from advisory_runbook.models import Advisory, Product, Release

REPORT_SCHEMA_VERSION: Final = 1

#: A series is marked "ending soon" from this many days before its end date (spec: 90).
END_WARNING_DAYS = 90

# Exit codes (also in docs/state.md).
EXIT_OK = 0  # run completed; events (possibly none) are in the report
EXIT_PRODUCT_FAILED = 2  # at least one product failed; the others were processed
EXIT_STATE_ERROR = 3  # the state file is unreadable / invalid; nothing was written
EXIT_USAGE = 64  # bad command line


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class SeriesStatus(_Out):
    """Support status of one series at ``today``.

    ``support``: ``"supported"`` (listed, and today is inside its window), ``"unknown"``
    (the source's support table has no entry for it: reported rather than dropped),
    ``"ended"`` or ``"not_started"`` (never in a ``check`` event; only a manual run of a
    named release can show them).
    ``ends_on`` is ``None`` when the source publishes no end date; then ``days_until_end``
    is ``None`` and ``ending_soon`` is ``False``.
    """

    series: str
    support: Literal["supported", "unknown", "ended", "not_started"]
    ends_on: date | None
    days_until_end: int | None
    ending_soon: bool


class FieldChange(_Out):
    """One changed field of an advisory. Text changes show digests, not the text."""

    field: str
    old: str | None
    new: str | None


class NewRelease(_Out):
    kind: Literal["new_release"] = "new_release"
    product: Product
    release: Release
    advisories: tuple[Advisory, ...]
    series: SeriesStatus
    #: Why a maintainer should look closer (see ``NewCve``); ``None`` = nothing special.
    review_note: str | None = None


class NewCve(_Out):
    kind: Literal["new_cve"] = "new_cve"
    product: Product
    advisory: Advisory
    release_versions: tuple[str, ...]
    #: Series fixed by the advisory. **Empty** when no fixed version could be read: the
    #: advisory is then reported for review (see ``review_note``), not dropped.
    series: tuple[SeriesStatus, ...]
    #: Why a maintainer should look closer: no fixed version could be read, or the date
    #: is unknown for a product read for the first time after the tool's first run.
    review_note: str | None = None


class AdvisoryUpdate(_Out):
    kind: Literal["advisory_update"] = "advisory_update"
    product: Product
    advisory: Advisory
    changes: tuple[FieldChange, ...]
    release_versions: tuple[str, ...]
    series: tuple[SeriesStatus, ...]
    review_note: str | None = None


Event = Annotated[NewRelease | NewCve | AdvisoryUpdate, Field(discriminator="kind")]


class ProductOutcome(_Out):
    """How one product went in this run."""

    status: Literal["ok", "failed"]
    #: ``True`` when the product had no record before this run. On the tool's first run
    #: it is only recorded (no events by design); a product read for the first time later
    #: reports what was published since the tool's first run.
    initialized: bool = False
    events: int = 0
    recorded_releases: int | None = None
    recorded_advisories: int | None = None
    failure_stage: str | None = None
    failure_reason: str | None = None


class EndingSeries(_Out):
    product: Product
    series: str
    ends_on: date
    days_until_end: int


class Report(_Out):
    """The whole output of one run."""

    schema_version: Literal[1] = REPORT_SCHEMA_VERSION
    mode: Literal["check", "release"]
    generated_at: AwareDatetime
    today: date
    exit_code: int
    state_written: bool
    products: dict[Product, ProductOutcome]
    events: tuple[Event, ...]
    #: Every supported series within ``END_WARNING_DAYS`` of its end, whether or not
    #: any event concerns it.
    ending_series: tuple[EndingSeries, ...]
    notes: tuple[str, ...] = ()
