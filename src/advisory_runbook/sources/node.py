"""Node.js: nodejs/security-wg ``vuln/core/index.json`` + nodejs/Release ``schedule.json``.

``fetch`` only downloads; ``parse`` is pure. See ``docs/sources.md`` section 2.

What the sources give and what this module decides:

* The vulnerability DB has **no release version and no date**. A release is derived from
  an entry's ``patched`` field: ``^22.23.4 || ^24.22.1`` means "22.23.4 and 24.22.1 are the
  first releases that fix it". Each such version becomes a ``Release`` with
  ``released_on=None`` (the source gives none) and ``has_security_fix=True``.
* ``advisory_id`` is ``node-vuln-<key>`` always (the DB's own sequential key). It never
  changes when an entry is updated; a CVE number added later (``cve: []`` -> ``[...]``)
  is then an *update* of the same advisory, not a new one. (A CVE can appear in two
  entries, e.g. CVE-2024-27980, so the CVE id is not a usable key.)
* ``evidence_text`` is the entry's ``description`` (a one-line title) and ``overview`` (the
  body), joined by a blank line, plus one ``Affected environments:`` line when the entry
  is not for ``all`` environments. Neither ``description`` nor ``overview`` -> ``None`` with
  a review reason.
* ``title`` is the entry's ``description`` (stripped). About half of the entries (107 of
  204 in the saved document) have none: the source gives no title, so ``title=None``
  (not a review reason: the entry is complete without it; ``overview`` still goes to
  ``evidence_text``).
* ``workaround`` is always ``None``: the DB has no workaround / mitigation field (the
  keys are ``cve``, ``ref``, ``vulnerable``, ``patched``, ``description``, ``overview``,
  ``affectedEnvironments``, ``severity`` and a few old ones). Any such words sit inside
  ``overview``, which is kept whole in ``evidence_text``.
* Required (missing -> the product fails): ``cve``, ``vulnerable``, ``patched``,
  ``severity``, ``affectedEnvironments`` in every entry; ``start`` and ``end`` in every
  schedule series.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from advisory_runbook.errors import ParseError
from advisory_runbook.http import HttpClient
from advisory_runbook.models import (
    CVE_ID_RE,
    RELEASE_VERSION_RE,
    Advisory,
    Product,
    ProductSuccess,
    Release,
    SeriesSupport,
    Severity,
    series_of,
)
from advisory_runbook.sources import RawBundle, RawDocument
from advisory_runbook.sources._jsonutil import (
    as_object,
    document_text,
    iso_date,
    load_json,
    opt_str,
    req_str,
    req_str_array,
)

VULN_URL = "https://raw.githubusercontent.com/nodejs/security-wg/main/vuln/core/index.json"
SCHEDULE_URL = "https://raw.githubusercontent.com/nodejs/Release/main/schedule.json"

_VERSION_IN_TEXT_RE = re.compile(r"\d+\.\d+\.\d+")
_SERIES_KEY_RE = re.compile(r"^v(\d+(?:\.\d+)?)$")
_ENTRY_KEY_RE = re.compile(r"^\d+$")
_SEVERITIES = {
    "critical": Severity.CRITICAL,
    "high": Severity.HIGH,
    "medium": Severity.MEDIUM,
    "low": Severity.LOW,
    "unknown": Severity.UNKNOWN,
}


def fetch(client: HttpClient, now: datetime) -> RawBundle:
    """Download the vulnerability DB (``vuln_core``) and the release schedule (``schedule``)."""
    return RawBundle.of(
        Product.NODE,
        now,
        {
            "vuln_core": RawDocument(VULN_URL, client.get(VULN_URL).body),
            "schedule": RawDocument(SCHEDULE_URL, client.get(SCHEDULE_URL).body),
        },
    )


def _parse_schedule(text: str) -> tuple[SeriesSupport, ...]:
    what = "node schedule.json"
    data = as_object(load_json(text, what), what)
    out: list[SeriesSupport] = []
    for key, value in data.items():
        w = f"{what} {key}"
        m = _SERIES_KEY_RE.match(key)
        if m is None:
            raise ParseError(f"{w}: key is not a series like 'v22'")
        obj = as_object(value, w)
        out.append(
            SeriesSupport(
                product=Product.NODE,
                series=m.group(1),
                starts_on=iso_date(req_str(obj, "start", w), f"{w}.start"),
                ends_on=iso_date(req_str(obj, "end", w), f"{w}.end"),
                source_url=SCHEDULE_URL,
            )
        )
    if not out:
        raise ParseError(f"{what}: empty object")
    return tuple(out)


def _parse_entry(key: str, value: Any) -> Advisory:
    w = f"node vuln/core entry {key}"
    obj = as_object(value, w)
    reasons: list[str] = []

    cve_ids = tuple(c.strip() for c in req_str_array(obj, "cve", w))
    for c in cve_ids:
        if not CVE_ID_RE.match(c):
            raise ParseError(f"{w}: bad CVE id {c!r}")
    if not cve_ids:
        reasons.append("the entry has no CVE id (it may be assigned later)")

    severity_word = req_str(obj, "severity", w)
    severity = _SEVERITIES.get(severity_word)
    if severity is None:
        raise ParseError(f"{w}: unknown severity {severity_word!r}")

    affected = tuple(
        part.strip() for part in req_str(obj, "vulnerable", w).split("||") if part.strip()
    )
    if not affected:
        raise ParseError(f"{w}: 'vulnerable' lists no version")

    patched = req_str(obj, "patched", w)
    fixed: list[str] = []
    for version in _VERSION_IN_TEXT_RE.findall(patched):
        if version not in fixed:
            fixed.append(version)
    if not fixed:
        reasons.append(
            f"the fix is not stated: no version could be read from 'patched' ({patched!r})"
        )

    environments = req_str_array(obj, "affectedEnvironments", w)
    description = opt_str(obj, "description", w)
    overview = opt_str(obj, "overview", w)
    parts = [p.strip() for p in (description, overview) if p is not None and p.strip()]
    text: str | None = None
    if parts:
        if environments != ["all"]:
            parts.append("Affected environments: " + ", ".join(environments))
        text = "\n\n".join(parts)
    else:
        reasons.append("the entry has neither 'description' nor 'overview' text")

    title = description.strip() if description is not None and description.strip() else None

    ref = opt_str(obj, "ref", w)
    ref = ref.strip() if ref else None
    if ref is not None and (not ref.startswith(("https://", "http://")) or " " in ref):
        reasons.append(f"'ref' is not an http(s) URL: {ref!r}")
        ref = None
    # No ref (8 old entries): the DB itself is the only place the entry is stated.
    urls = (ref,) if ref else (VULN_URL,)

    return Advisory(
        product=Product.NODE,
        advisory_id=f"node-vuln-{key}",
        cve_ids=cve_ids,
        severity=severity,
        affected_versions=affected,
        fixed_versions=tuple(fixed),
        title=title,
        evidence_text=text,
        evidence_urls=urls,
        needs_review=bool(reasons),
        review_reasons=tuple(reasons),
    )


def _version_key(version: str) -> tuple[int, int, int]:
    m = RELEASE_VERSION_RE.match(version)
    assert m is not None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def parse(raw: RawBundle) -> ProductSuccess:
    """Turn the raw bundle into a ``ProductSuccess``. Raises ``ParseError`` (never guesses)."""
    if raw.product is not Product.NODE:
        raise ParseError(f"node.parse got a bundle for {raw.product.value}")
    try:
        series = _parse_schedule(document_text(raw, "schedule"))

        what = "node vuln/core index.json"
        data = as_object(load_json(document_text(raw, "vuln_core"), what), what)
        if not data:
            raise ParseError(f"{what}: empty object")
        advisories: list[Advisory] = []
        for key in sorted(data, key=lambda k: int(k) if _ENTRY_KEY_RE.match(k) else -1):
            if _ENTRY_KEY_RE.match(key) is None:
                raise ParseError(f"{what}: key {key!r} is not a number")
            advisories.append(_parse_entry(key, data[key]))

        by_version: dict[str, list[Advisory]] = {}
        for adv in advisories:
            for version in adv.fixed_versions:
                by_version.setdefault(version, []).append(adv)

        releases = tuple(
            _build_release(version, by_version[version], raw.fetched_at)
            for version in sorted(by_version, key=_version_key, reverse=True)
        )
        return ProductSuccess(
            product=Product.NODE,
            fetched_at=raw.fetched_at,
            releases=releases,
            advisories=tuple(advisories),
            series=series,
            source_urls=(VULN_URL, SCHEDULE_URL),
        )
    except ValidationError as exc:
        raise ParseError(f"node: parsed data failed validation: {exc}") from exc


def _build_release(version: str, advisories: list[Advisory], fetched_at: datetime) -> Release:
    linked = sorted(advisories, key=lambda a: a.advisory_id)
    urls = sorted({u for a in linked for u in a.evidence_urls})
    return Release(
        product=Product.NODE,
        version=version,
        series=series_of(Product.NODE, version),
        released_on=None,
        has_security_fix=True,
        advisory_ids=tuple(a.advisory_id for a in linked),
        cve_ids=tuple(sorted({c for a in linked for c in a.cve_ids})),
        evidence_urls=tuple(urls),
        retrieved_at=fetched_at,
        needs_review=False,
        review_reasons=(),
    )
