"""Builders for fake product results. Used by the model and state tests (no network)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from advisory_runbook.models import (
    Advisory,
    Product,
    ProductSuccess,
    Release,
    SeriesSupport,
    Severity,
    series_of,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
TODAY = date(2026, 11, 27)
URL = "https://example.invalid/advisory"


def advisory(
    advisory_id: str = "CVE-2026-100001",
    *,
    product: Product = Product.NGINX,
    cve_ids: tuple[str, ...] | None = None,
    severity: Severity | None = Severity.HIGH,
    affected: tuple[str, ...] = ("1.0.0-1.2.3",),
    fixed: tuple[str, ...] = ("1.2.4",),
    text: str | None = "Something bad happens.",
    reasons: tuple[str, ...] = (),
    no_fix_stated: bool = False,
    title: str | None = None,
    workaround: str | None = None,
) -> Advisory:
    if cve_ids is None:
        cve_ids = (advisory_id,) if advisory_id.startswith("CVE-") else ()
    return Advisory(
        product=product,
        advisory_id=advisory_id,
        cve_ids=cve_ids,
        severity=severity,
        affected_versions=affected,
        fixed_versions=fixed,
        no_fix_stated=no_fix_stated,
        title=title,
        workaround=workaround,
        evidence_text=text,
        evidence_urls=(URL,),
        needs_review=bool(reasons),
        review_reasons=reasons,
    )


def release(
    version: str = "1.2.4",
    *,
    product: Product = Product.NGINX,
    advisories: tuple[Advisory, ...] = (),
    security: bool | None = None,
    released_on: date | None = date(2026, 11, 20),
    reasons: tuple[str, ...] = (),
) -> Release:
    has_fix = bool(advisories) if security is None else security
    cves = tuple(sorted({c for a in advisories for c in a.cve_ids}))
    return Release(
        product=product,
        version=version,
        series=series_of(product, version),
        released_on=released_on,
        has_security_fix=has_fix,
        advisory_ids=tuple(sorted(a.advisory_id for a in advisories)),
        cve_ids=cves,
        evidence_urls=(URL,),
        retrieved_at=NOW,
        needs_review=bool(reasons),
        review_reasons=reasons,
    )


def series(
    name: str = "1.2",
    *,
    product: Product = Product.NGINX,
    starts_on: date | None = None,
    ends_on: date | None = None,
) -> SeriesSupport:
    return SeriesSupport(
        product=product, series=name, starts_on=starts_on, ends_on=ends_on, source_url=URL
    )


def success(
    product: Product = Product.NGINX,
    *,
    releases: tuple[Release, ...] = (),
    advisories: tuple[Advisory, ...] = (),
    series_list: tuple[SeriesSupport, ...] | None = None,
) -> ProductSuccess:
    if series_list is None:
        names = sorted({r.series for r in releases})
        series_list = tuple(series(n, product=product) for n in names)
    return ProductSuccess(
        product=product,
        fetched_at=NOW,
        releases=releases,
        advisories=advisories,
        series=series_list,
        source_urls=(URL,),
    )
