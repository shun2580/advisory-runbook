"""Apache httpd: the per-CVE JSON files of ``apache/httpd-site`` (``content/security/json/``).

Sources (official, no token; ``docs/sources.md`` section 5 has the facts behind each):

* the directory listing, from the GitHub git-trees API (one call):
  ``https://api.github.com/repos/apache/httpd-site/git/trees/main:content/security/json``.
  A ``truncated`` listing is a ``FetchError`` -- a partial list would hide advisories.
* every ``CVE-YYYY-NNNN.json`` of the listing, from ``raw.githubusercontent.com``.

Two formats live side by side and both are read:

* **CVE JSON 4.0** (``data_type: "CVE"``): the old records. Date = ``CVE_data_meta.DATE_PUBLIC``
  is not used; the release row of ``timeline`` is.
* **CVE JSON 5.0 / 5.1** (``dataType: "CVE_RECORD"``): all records since 2023. They have no
  ``datePublished``; the fixed release and its date exist only in the free-text row
  ``timeline[]``: ``{"value": "2.4.69 released", "time": "2026-10-01T12:00:00.000Z"}``.

Decisions (all in the direction of not dropping and not guessing):

* **2.4 only.** A record is in scope when a timeline row says ``2.4.x released`` or an affected
  version names ``2.4.x``. Records about 1.3 / 2.0 / 2.2 only are left out. Only 2.4 versions
  go into ``fixed_versions``.
* **The release row is read strictly**: exactly ``<N.N.N> released``. A record in scope whose
  timeline has no such row (the real cases: ``2.4.49 release``, ``released in 2.4.54``) is kept
  with empty ``fixed_versions`` and a review reason that quotes the timeline. No version or date
  is filled in.
* **Conflicting dates.** If two records give different dates for the same release, the release
  takes the earliest date, is marked for review, and so is every record whose own date differs.
* **Severity** is the source's word (``low/moderate/important/critical``). A missing or other
  word (``n/a``) gives ``severity=None`` and a review reason.
* **Title and workaround** are carried when the source gives them: ``title`` from ``title``
  (5.x) / ``CVE_data_meta.TITLE`` (4.0); ``workaround`` from ``work_around`` (4.0) and
  ``workarounds`` (5.x), English entries only, joined by a blank line. Neither is required; the
  saved records have a title in all 291, a workaround in 2 (both 4.0), and none in 5.x.
* **Required** (``ParseError``, the product fails): the format marker, the CVE id matching the file
  name, an English description, at least one affected version of ``Apache HTTP Server``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.http import HttpClient
from advisory_runbook.models import (
    Advisory,
    Product,
    ProductSuccess,
    Release,
    SeriesSupport,
    Severity,
)
from advisory_runbook.sources import RawBundle, RawDocument

LISTING_URL = "https://api.github.com/repos/apache/httpd-site/git/trees/main:content/security/json"
RAW_URL = "https://raw.githubusercontent.com/apache/httpd-site/main/content/security/json/{name}"
PAGE_URL = "https://httpd.apache.org/security/vulnerabilities_24.html"
LISTING_HEADERS = {"Accept": "application/vnd.github+json"}

DOC_LISTING = "listing"
DOC_JSON = "json:{name}"

PRODUCT_NAME = "Apache HTTP Server"
SERIES = "2.4"

_FILE_RE = re.compile(r"^(CVE-\d{4}-\d{4,})\.json$")
_RELEASED_RE = re.compile(r"^(\d+\.\d+\.\d+) released$")
_TIME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)?$")
_V24_RE = re.compile(r"(?<![\d.])2\.4\.\d+")
_SEVERITIES = {s.value for s in Severity if s.value in {"low", "moderate", "important", "critical"}}


# ---------------------------------------------------------------------------
# listing
# ---------------------------------------------------------------------------


def _listing_names(body: bytes, url: str) -> tuple[str, ...]:
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ParseError(f"{url}: listing is not JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("tree"), list):
        raise ParseError(f"{url}: listing has no 'tree' array")
    if data.get("truncated") is not False:
        raise FetchError(f"{url}: listing is truncated or has no 'truncated' flag; refusing")
    names: list[str] = []
    for entry in data["tree"]:
        path = entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(path, str) or entry.get("type") != "blob" or not _FILE_RE.match(path):
            raise ParseError(f"{url}: unexpected entry in the listing: {entry!r}")
        names.append(path)
    if not names:
        raise ParseError(f"{url}: the listing is empty")
    if len(set(names)) != len(names):
        raise ParseError(f"{url}: duplicate file name in the listing")
    return tuple(names)


def fetch(client: HttpClient, now: datetime, *, github_token: str | None = None) -> RawBundle:
    """Get the listing (one API call), then every CVE JSON it names (raw files).

    ``github_token`` is optional; when given it is sent only with the listing call to
    ``api.github.com`` (never to ``raw.githubusercontent.com``). A 401 or 403 is a
    ``FetchError`` like any other status: the call is not repeated without the token.
    This module never reads the environment itself.
    """
    headers = dict(LISTING_HEADERS)
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    listing = client.get(LISTING_URL, headers=headers)
    names = _listing_names(listing.body, listing.url)
    documents = {DOC_LISTING: RawDocument(listing.url, listing.body)}
    for name in names:
        response = client.get(RAW_URL.format(name=name))
        documents[DOC_JSON.format(name=name)] = RawDocument(response.url, response.body)
    return RawBundle.of(Product.APACHE, now, documents)


# ---------------------------------------------------------------------------
# one record
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Record:
    cve_id: str
    url: str
    title: str | None
    workaround: str | None
    description: str
    severity: Severity | None
    affected: tuple[str, ...]
    releases: tuple[tuple[str, date], ...]  # strict "N.N.N released" rows, all series
    timeline_values: tuple[str, ...]
    reasons: tuple[str, ...]


def _get(obj: Any, path: tuple[str | int, ...], what: str) -> Any:
    cur = obj
    for key in path:
        try:
            cur = cur[key]
        except (KeyError, IndexError, TypeError) as exc:
            raise ParseError(
                f"{what}: required field {'.'.join(map(str, path))} is missing"
            ) from exc
    return cur


def _english(entries: Any, key: str, what: str) -> str:
    if not isinstance(entries, list):
        raise ParseError(f"{what}: descriptions is not a list")
    for entry in entries:
        if isinstance(entry, dict) and str(entry.get("lang", "")).startswith("en"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                return value
    raise ParseError(f"{what}: no English description")


def _texts(entries: Any, key: str = "value") -> str | None:
    """Join the English ``value`` texts of a ``[{lang, value}]`` list, or ``None`` if none."""
    if not isinstance(entries, list):
        return None
    found = [
        e[key].strip()
        for e in entries
        if isinstance(e, dict)
        and str(e.get("lang", "")).startswith("en")
        and isinstance(e.get(key), str)
        and e[key].strip()
    ]
    return "\n\n".join(found) if found else None


def _title(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _timeline(raw: Any, what: str) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(t, dict) for t in raw):
        raise ParseError(f"{what}: timeline is not a list of objects")
    return raw


def _severity(word: Any, reasons: list[str]) -> Severity | None:
    if isinstance(word, str) and word in _SEVERITIES:
        return Severity(word)
    reasons.append(f"深刻度が読めない(取得元の値: {word!r})")
    return None


def _parse_record(name: str, doc: RawDocument) -> _Record:
    what = doc.url
    stem = _FILE_RE.match(name)
    if stem is None:  # pragma: no cover - the listing was validated
        raise ParseError(f"{what}: bad file name {name!r}")
    try:
        data = json.loads(doc.body)
    except ValueError as exc:
        raise ParseError(f"{what}: not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ParseError(f"{what}: top level is not an object")
    reasons: list[str] = []
    affected: list[str] = []
    if data.get("dataType") == "CVE_RECORD" and data.get("dataVersion") in {"5.0", "5.1"}:
        cve_id = _get(data, ("cveMetadata", "cveId"), what)
        cna = _get(data, ("containers", "cna"), what)
        description = _english(_get(cna, ("descriptions",), what), "value", what)
        metrics = cna.get("metrics")
        word = None
        if isinstance(metrics, list) and metrics and isinstance(metrics[0], dict):
            word = ((metrics[0].get("other") or {}).get("content") or {}).get("text")
        severity = _severity(word, reasons)
        entries = _get(cna, ("affected",), what)
        if not isinstance(entries, list):
            raise ParseError(f"{what}: affected is not a list")
        for entry in entries:
            if entry.get("product") != PRODUCT_NAME:
                raise ParseError(f"{what}: unexpected product {entry.get('product')!r}")
            if entry.get("defaultStatus") != "unaffected":
                reasons.append(
                    f"defaultStatus が {entry.get('defaultStatus')!r}(unaffected ではない)で、"
                    "影響版の範囲を読み切れない"
                )
            for v in entry.get("versions", []):
                if v.get("status") != "affected":
                    continue
                low = _get(v, ("version",), what)
                if "lessThanOrEqual" in v and "lessThan" in v:
                    raise ParseError(f"{what}: a version has both lessThan and lessThanOrEqual")
                if "lessThanOrEqual" in v:
                    affected.append(f">= {low}, <= {v['lessThanOrEqual']}")
                elif "lessThan" in v:
                    affected.append(f">= {low}, < {v['lessThan']}")
                else:
                    affected.append(f"= {low}")
        timeline = _timeline(cna.get("timeline"), what)
        title = _title(cna.get("title"))
        workaround = _texts(cna.get("workarounds"))
    elif data.get("data_type") == "CVE" and data.get("data_version") == "4.0":
        cve_id = _get(data, ("CVE_data_meta", "ID"), what)
        description = _english(_get(data, ("description", "description_data"), what), "value", what)
        impact = data.get("impact")
        word = None
        if isinstance(impact, list) and impact and isinstance(impact[0], dict):
            word = impact[0].get("other")
        severity = _severity(word, reasons)
        vendors = _get(data, ("affects", "vendor", "vendor_data"), what)
        for vendor in vendors:
            for product in vendor["product"]["product_data"]:
                if product.get("product_name") != PRODUCT_NAME:
                    raise ParseError(f"{what}: unexpected product {product.get('product_name')!r}")
                for v in product["version"]["version_data"]:
                    op = _get(v, ("version_affected",), what)
                    affected.append(f"{op} {_get(v, ('version_value',), what)}")
        timeline = _timeline(data.get("timeline"), what)
        title = _title(data["CVE_data_meta"].get("TITLE"))
        workaround = _texts(data.get("work_around"))
    else:
        raise ParseError(
            f"{what}: unknown record format "
            f"(dataType={data.get('dataType')!r} dataVersion={data.get('dataVersion')!r} "
            f"data_type={data.get('data_type')!r} data_version={data.get('data_version')!r})"
        )

    if cve_id != stem.group(1):
        raise ParseError(f"{what}: the record's id {cve_id!r} does not match the file name")
    if not affected:
        raise ParseError(f"{what}: no affected version")
    if any(a.startswith("?=") for a in affected):
        reasons.append(
            "影響版に「?=」(取得元の言う『影響するかもしれぬが、誰も確かめていない』)を含む"
        )

    releases: list[tuple[str, date]] = []
    values: list[str] = []
    for row in timeline:
        value = row.get("value")
        if not isinstance(value, str):
            raise ParseError(f"{what}: a timeline row has no text value")
        values.append(value)
        m = _RELEASED_RE.match(value)
        if m is None:
            continue
        t = _TIME_RE.match(str(row.get("time", "")))
        if t is None:
            reasons.append(
                f"timeline の「{value}」の time が日付として読めない({row.get('time')!r})"
            )
            continue
        releases.append((m.group(1), date.fromisoformat(t.group(1))))
    return _Record(
        cve_id=cve_id,
        url=doc.url,
        title=title,
        workaround=workaround,
        description=description,
        severity=severity,
        affected=tuple(affected),
        releases=tuple(releases),
        timeline_values=tuple(values),
        reasons=tuple(reasons),
    )


# ---------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------


def _in_scope(rec: _Record) -> bool:
    return any(v.startswith(f"{SERIES}.") for v, _d in rec.releases) or any(
        _V24_RE.search(a) for a in rec.affected
    )


def parse(raw: RawBundle) -> ProductSuccess:
    """Turn the fetched listing and CVE JSON files into advisories and 2.4 releases."""
    listing = raw.documents.get(DOC_LISTING)
    if listing is None:
        raise ParseError("apache: document 'listing' was not fetched")
    names = _listing_names(listing.body, listing.url)
    records: list[_Record] = []
    for name in names:
        doc = raw.documents.get(DOC_JSON.format(name=name))
        if doc is None:
            raise ParseError(f"apache: {name} is in the listing but was not fetched")
        rec = _parse_record(name, doc)
        if _in_scope(rec):
            records.append(rec)
    if not records:
        raise ParseError("apache: no record concerns the 2.4 series")

    # release -> {date: [cve ids]} from the strict rows of the 2.4 series
    rows: dict[str, dict[date, list[str]]] = {}
    row_urls: dict[str, list[str]] = {}
    for rec in records:
        for version, day in rec.releases:
            if version.startswith(f"{SERIES}."):
                rows.setdefault(version, {}).setdefault(day, []).append(rec.cve_id)
                row_urls.setdefault(version, []).append(rec.url)
    chosen = {v: min(days) for v, days in rows.items()}
    conflicting = {v for v, days in rows.items() if len(days) > 1}

    advisories: list[Advisory] = []
    for rec in sorted(records, key=lambda r: r.cve_id):
        reasons = list(rec.reasons)
        fixed = tuple(dict.fromkeys(v for v, _d in rec.releases if v.startswith(f"{SERIES}.")))
        if not fixed:
            reasons.append(
                "timeline に「2.4.x released」の行が読めず、修正版を決められない"
                f"(timeline: {'; '.join(rec.timeline_values) or '(空)'})"
            )
        for version, day in rec.releases:
            if version in conflicting and day != chosen[version]:
                reasons.append(
                    f"{version} の公開日がこの記録({day})と他の記録({chosen[version]})で食い違う"
                )
        advisories.append(
            Advisory(
                product=Product.APACHE,
                advisory_id=rec.cve_id,
                cve_ids=(rec.cve_id,),
                title=rec.title,
                workaround=rec.workaround,
                severity=rec.severity,
                affected_versions=rec.affected,
                fixed_versions=fixed,
                evidence_text=rec.description,
                evidence_urls=(rec.url, PAGE_URL),
                needs_review=bool(reasons),
                review_reasons=tuple(reasons),
            )
        )

    by_fixed: dict[str, list[Advisory]] = {}
    for adv in advisories:
        for version in adv.fixed_versions:
            by_fixed.setdefault(version, []).append(adv)
    releases: list[Release] = []
    for version in sorted(rows, key=lambda v: tuple(int(x) for x in v.split("."))):
        linked = by_fixed[version]
        reasons = []
        if version in conflicting:
            days = ", ".join(sorted(d.isoformat() for d in rows[version]))
            reasons.append(f"公開日が記録ごとに食い違う({days})。最も早い日を採った")
        releases.append(
            Release(
                product=Product.APACHE,
                version=version,
                series=SERIES,
                released_on=chosen[version],
                has_security_fix=True,
                advisory_ids=tuple(sorted(a.advisory_id for a in linked)),
                cve_ids=tuple(sorted(c for a in linked for c in a.cve_ids)),
                evidence_urls=(PAGE_URL, *dict.fromkeys(sorted(row_urls[version]))),
                retrieved_at=raw.fetched_at,
                needs_review=bool(reasons),
                review_reasons=tuple(reasons),
            )
        )
    return ProductSuccess(
        product=Product.APACHE,
        fetched_at=raw.fetched_at,
        releases=tuple(releases),
        advisories=tuple(advisories),
        series=(
            SeriesSupport(
                product=Product.APACHE,
                series=SERIES,
                starts_on=None,
                ends_on=None,
                source_url=PAGE_URL,
            ),
        ),
        source_urls=(listing.url, RAW_URL.format(name="")),
    )
