"""PHP: php.net release list + php-src GitHub Security Advisories + php.net branches.

``fetch`` only downloads; ``parse`` is pure (no network, no clock) and turns the raw
bodies into a ``ProductSuccess`` or raises ``ParseError``.

Decisions (implementation owner's, on the side that loses nothing -- see docs/sources.md):

* A release **has a security fix** when php.net tags it ``security`` **or** a php-src
  GHSA names its version in ``patched_versions``. When the two disagree the release
  is kept and flagged ``needs_review`` with the reason (``8.4.1``: tagged, no GHSA;
  ``8.4.25``: GHSA, tag ``[""]``).
* GHSA ``patched_versions`` is cleaned (spaces, commas, a trailing dot) into ``N.N.N``
  entries. An entry that is not a version does not fail the product; it is kept in the
  advisory as a review reason, so nothing is hidden.
* GHSA ``description`` is stored with ``\\r\\n`` turned into ``\\n`` (the one text that is
  handed on and later quoted); nothing else in it is touched.
* ``title`` is the GHSA's own ``summary`` (stripped, nothing else changed); a GHSA with
  no ``summary`` keeps ``title=None`` and a review reason.
* ``workaround`` is always ``None`` here: the GHSA API has **no workaround field**. A
  mitigation, when the maintainers wrote one, is a free-form section of ``description``
  under a heading that varies (``Mitigation`` 20x, ``Workarounds`` 4x in the saved
  document, and ``Mitigation`` often mixes "upgrade" and a description of the fix), so
  cutting it out would be a guess. It is not lost: the whole ``description`` is in
  ``evidence_text``.
* Required fields missing (``ghsa_id``, ``severity``, ``html_url``, a release ``date``
  or ``tags``, a branch's ``security_support_end``, ...) fail the whole product.
"""

from __future__ import annotations

import re
import urllib.parse
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from pydantic import ValidationError

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.http import HttpClient, HttpResponse
from advisory_runbook.models import (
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
    as_array,
    as_object,
    document_text,
    iso_date,
    load_json,
    opt_str,
    req_array,
    req_str,
)

BRANCHES_URL = "https://www.php.net/releases/branches.php"
RELEASES_URL = "https://www.php.net/releases/index.php?json&version={major}&max=-1"
GHSA_URL = (
    "https://api.github.com/repos/php/php-src/security-advisories"
    "?per_page=100&sort=published&direction=desc"
)
GHSA_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}
MAX_GHSA_PAGES = 20

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
        start=1,
    )
}
_RELEASE_DATE_RE = re.compile(r"^(\d{1,2}) ([A-Z][a-z]{2}) (\d{4})$")
_BRANCH_RE = re.compile(r"^\d+\.\d+$")
_NEXT_LINK_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')
_GHSA_SEVERITIES = {
    "critical": Severity.CRITICAL,
    "high": Severity.HIGH,
    "medium": Severity.MEDIUM,
    "low": Severity.LOW,
}


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


def _bust(url: str, now: datetime) -> str:
    """php.net answers are CDN-cached for 30 days; a new query string is a new cache key."""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}_={int(now.timestamp())}"


def _supported_majors(branches_json: str, today: date) -> list[str]:
    majors: set[str] = set()
    for item in as_array(load_json(branches_json, "php branches.php"), "php branches.php"):
        obj = as_object(item, "php branches.php item")
        end = iso_date(
            req_str(obj, "security_support_end", "php branches.php item"),
            "php branches.php security_support_end",
        )
        if end >= today:
            branch = req_str(obj, "branch", "php branches.php item")
            if _BRANCH_RE.match(branch) is None:
                raise ParseError(f"php branches.php: unexpected branch name {branch!r}")
            majors.add(branch.split(".")[0])
    if not majors:
        raise ParseError("php branches.php: no branch is in its security support period")
    return sorted(majors, key=int)


def fetch(
    client: HttpClient,
    now: datetime,
    *,
    github_token: str | None = None,
) -> RawBundle:
    """Download branches, the release list of every supported major, and all GHSA pages.

    Documents: ``branches``, ``releases_<major>`` (one per supported major) and
    ``ghsa_p<n>`` (page 1, 2, ... newest first).

    ``github_token`` is optional; when given it is sent only to ``api.github.com``
    (GitHub Actions' ``GITHUB_TOKEN``: 1,000 requests/hour/repository instead of 60/hour/IP).
    This module never reads the environment itself.
    """
    docs: dict[str, RawDocument] = {}

    def get(name: str, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        response = client.get(url, headers=headers)
        docs[name] = RawDocument(url=url, body=response.body)
        return response

    branches = get("branches", _bust(BRANCHES_URL, now)).text()
    for major in _supported_majors(branches, now.date()):
        get(f"releases_{major}", _bust(RELEASES_URL.format(major=major), now))

    headers = dict(GHSA_HEADERS)
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"
    page = 0
    url: str | None = GHSA_URL
    while url is not None:
        if page >= MAX_GHSA_PAGES:
            raise FetchError(f"php-src GHSA: more than {MAX_GHSA_PAGES} pages; refusing to go on")
        page += 1
        response = get(f"ghsa_p{page}", url, headers)
        url = _next_page(response.headers)
    return RawBundle.of(Product.PHP, now, docs)


def _next_page(headers: Mapping[str, str]) -> str | None:
    link = {k.lower(): v for k, v in headers.items()}.get("link")
    if not link:
        return None
    m = _NEXT_LINK_RE.search(link)
    if m is None:
        return None
    nxt = m.group(1)
    if urllib.parse.urlsplit(nxt).netloc != "api.github.com":
        raise FetchError(f"php-src GHSA: next page is not on api.github.com: {nxt!r}")
    return nxt


# ---------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------


def _release_date(text: str, what: str) -> date:
    m = _RELEASE_DATE_RE.match(text.strip())
    if m is None or m.group(2) not in _MONTHS:
        raise ParseError(f"{what}: release date is not 'DD Mon YYYY': {text!r}")
    try:
        return date(int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
    except ValueError as exc:
        raise ParseError(f"{what}: release date is not a calendar date: {text!r}") from exc


def _version_key(version: str) -> tuple[int, int, int]:
    m = RELEASE_VERSION_RE.match(version)
    assert m is not None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _clean_patched(text: str | None) -> tuple[list[str], list[str], bool]:
    """``patched_versions`` -> (clean ``N.N.N`` versions, unreadable entries, said "None").

    ``None`` is php-src's word (a string, not JSON null) for "the source states there is
    no fix". A null / empty / blank value is *not* that: the fix was not stated, which
    the caller must flag, not read as "no fix".
    """
    versions: list[str] = []
    junk: list[str] = []
    said_none = False
    if text is None:
        return versions, junk, said_none
    for part in text.split(","):
        token = part.strip().rstrip(".").strip()
        if not token:
            continue
        if token.lower() == "none":
            said_none = True
        elif RELEASE_VERSION_RE.match(token):
            if token not in versions:
                versions.append(token)
        else:
            junk.append(token)
    return versions, junk, said_none


def _parse_branches(text: str) -> tuple[SeriesSupport, ...]:
    what = "php branches.php"
    out: list[SeriesSupport] = []
    for i, item in enumerate(as_array(load_json(text, what), what)):
        w = f"{what}[{i}]"
        obj = as_object(item, w)
        branch = req_str(obj, "branch", w)
        if _BRANCH_RE.match(branch) is None:
            raise ParseError(f"{w}: unexpected branch name {branch!r}")
        initial = opt_str(obj, "initial_release", w)
        out.append(
            SeriesSupport(
                product=Product.PHP,
                series=branch,
                starts_on=iso_date(initial, f"{w}.initial_release") if initial else None,
                ends_on=iso_date(
                    req_str(obj, "security_support_end", w), f"{w}.security_support_end"
                ),
                source_url=BRANCHES_URL,
            )
        )
    if not out:
        raise ParseError(f"{what}: empty list")
    return tuple(out)


@dataclass(frozen=True)
class _RawRelease:
    version: str
    released_on: date
    tagged_security: bool
    announcement_url: str | None


def _parse_releases(bodies: tuple[str, ...]) -> list[_RawRelease]:
    out: dict[str, _RawRelease] = {}
    for n, body in enumerate(bodies):
        what = f"php releases (body {n})"
        data = as_object(load_json(body, what), what)
        if "error" in data and len(data) == 1:
            raise ParseError(f"{what}: php.net answered an error: {data['error']!r}")
        for version, value in data.items():
            w = f"{what} {version}"
            if RELEASE_VERSION_RE.match(version) is None:
                raise ParseError(f"{w}: key is not a release version (N.N.N)")
            if version in out:
                raise ParseError(f"{w}: listed twice")
            obj = as_object(value, w)
            tags = req_array(obj, "tags", w)
            for tag in tags:
                if not isinstance(tag, str):
                    raise ParseError(f"{w}: every tag must be a string")
            out[version] = _RawRelease(
                version=version,
                released_on=_release_date(req_str(obj, "date", w), w),
                tagged_security="security" in tags,
                announcement_url=_announcement_url(obj.get("announcement")),
            )
    if not out:
        raise ParseError("php releases: no release in the response")
    return sorted(out.values(), key=lambda r: _version_key(r.version), reverse=True)


def _announcement_url(value: Any) -> str | None:
    if isinstance(value, dict):
        path = value.get("English")
        if isinstance(path, str) and path.startswith("/") and " " not in path:
            return f"https://www.php.net{path}"
    return None


def _parse_ghsa(pages: tuple[str, ...], known_versions: set[str]) -> list[Advisory]:
    seen: set[str] = set()
    out: list[Advisory] = []
    for n, body in enumerate(pages):
        what = f"php-src GHSA page {n}"
        for i, item in enumerate(as_array(load_json(body, what), what)):
            w = f"{what}[{i}]"
            obj = as_object(item, w)
            ghsa_id = req_str(obj, "ghsa_id", w)
            w = f"GHSA {ghsa_id}"
            if ghsa_id in seen:
                raise ParseError(f"{w}: listed twice (the list changed while paging?)")
            seen.add(ghsa_id)
            out.append(_parse_one_ghsa(obj, w, known_versions))
    return out


def _parse_one_ghsa(obj: dict[str, Any], w: str, known_versions: set[str]) -> Advisory:
    reasons: list[str] = []

    severity_word = req_str(obj, "severity", w)
    severity = _GHSA_SEVERITIES.get(severity_word)
    if severity is None:
        raise ParseError(f"{w}: unknown severity {severity_word!r}")

    cve = opt_str(obj, "cve_id", w)
    cve_ids: tuple[str, ...] = (cve.strip(),) if cve and cve.strip() else ()
    if not cve_ids:
        reasons.append("the GHSA has no CVE id yet (it may be assigned later)")

    html_url = req_str(obj, "html_url", w)

    ranges: list[str] = []
    fixed: list[str] = []
    junk: list[str] = []
    unstated: list[str] = []  # ranges whose patched_versions is null / empty / blank
    said_none = False
    for j, row in enumerate(req_array(obj, "vulnerabilities", w)):
        r = as_object(row, f"{w}.vulnerabilities[{j}]")
        vrange = opt_str(r, "vulnerable_version_range", f"{w}.vulnerabilities[{j}]")
        clean_range = vrange.strip() if vrange else ""
        if clean_range and clean_range not in ranges:
            ranges.append(clean_range)
        patched = opt_str(r, "patched_versions", f"{w}.vulnerabilities[{j}]")
        versions, bad, row_none = _clean_patched(patched)
        said_none = said_none or row_none
        if patched is None or not patched.strip():
            unstated.append(clean_range or f"row {j}")
        for v in versions:
            if v not in fixed:
                fixed.append(v)
        junk.extend(t for t in bad if t not in junk)
    if not ranges:
        raise ParseError(f"{w}: no vulnerable_version_range in any vulnerabilities row")
    for token in junk:
        reasons.append(
            f"patched_versions has an entry that could not be read as a version: {token!r}"
        )
    for vrange in unstated:
        reasons.append(f"the fix is not stated: patched_versions is empty for the range {vrange!r}")
    if not fixed and not said_none:
        reasons.append("no patched version could be read, so the GHSA cannot be tied to a release")
    # all rows said "None" and nothing is unreadable: the source states there is no fix.
    # That is a fact (no_fix_stated), kept with fixed_versions=(), not a review reason.
    no_fix_stated = not fixed and said_none and not junk and not unstated
    for v in fixed:
        if v not in known_versions:
            reasons.append(f"patched version {v} is not in the php.net release list")

    description = opt_str(obj, "description", w)
    text: str | None = None
    if description is not None and description.strip():
        text = description.replace("\r\n", "\n").replace("\r", "\n")
    else:
        reasons.append("the GHSA has no description text")

    summary = opt_str(obj, "summary", w)
    title = summary.strip() if summary is not None and summary.strip() else None
    if title is None:
        reasons.append("the GHSA has no summary (title)")

    if obj.get("withdrawn_at") is not None:
        reasons.append(f"the GHSA is marked withdrawn (withdrawn_at={obj['withdrawn_at']!r})")

    return Advisory(
        product=Product.PHP,
        advisory_id=req_str(obj, "ghsa_id", w),
        cve_ids=cve_ids,
        severity=severity,
        affected_versions=tuple(ranges),
        fixed_versions=tuple(fixed),
        no_fix_stated=no_fix_stated,
        title=title,
        evidence_text=text,
        evidence_urls=(html_url,),
        needs_review=bool(reasons),
        review_reasons=tuple(reasons),
    )


def _documents(raw: RawBundle, prefix: str) -> tuple[str, ...]:
    """Bodies of the documents ``<prefix><n>``, in numeric order (``ghsa_p1``, ``ghsa_p2``...)."""
    names = [n for n in raw.documents if re.fullmatch(re.escape(prefix) + r"\d+", n)]
    if not names:
        raise ParseError(f"raw documents {prefix}* are missing (fetch did not bring them)")
    names.sort(key=lambda n: int(n[len(prefix) :]))
    return tuple(document_text(raw, n) for n in names)


def parse(raw: RawBundle) -> ProductSuccess:
    """Turn the raw bundle into a ``ProductSuccess``. Raises ``ParseError`` (never guesses)."""
    if raw.product is not Product.PHP:
        raise ParseError(f"php.parse got a bundle for {raw.product.value}")
    try:
        series = _parse_branches(document_text(raw, "branches"))
        raw_releases = _parse_releases(_documents(raw, "releases_"))
        known = {r.version for r in raw_releases}
        advisories = _parse_ghsa(_documents(raw, "ghsa_p"), known)

        by_release: dict[str, list[Advisory]] = defaultdict(list)
        for adv in advisories:
            for version in adv.fixed_versions:
                by_release[version].append(adv)

        releases = tuple(
            _build_release(r, by_release.get(r.version, []), raw.fetched_at) for r in raw_releases
        )
        return ProductSuccess(
            product=Product.PHP,
            fetched_at=raw.fetched_at,
            releases=releases,
            advisories=tuple(advisories),
            series=series,
            source_urls=(
                BRANCHES_URL,
                *(RELEASES_URL.format(major=m) for m in _majors_of(raw_releases)),
                GHSA_URL,
            ),
        )
    except ValidationError as exc:
        raise ParseError(f"php: parsed data failed validation: {exc}") from exc


def _majors_of(releases: list[_RawRelease]) -> list[str]:
    return sorted({r.version.split(".")[0] for r in releases}, key=int)


def _build_release(raw: _RawRelease, advisories: list[Advisory], fetched_at: datetime) -> Release:
    reasons: list[str] = []
    linked = sorted(advisories, key=lambda a: a.advisory_id)
    has_fix = raw.tagged_security or bool(linked)
    if raw.tagged_security and not linked:
        reasons.append(
            "php.net tags this release as security, "
            "but no php-src GHSA names it as a patched version"
        )
    if linked and not raw.tagged_security:
        reasons.append(
            "a php-src GHSA names this release as a patched version, "
            "but php.net does not tag it security"
        )
    cves = sorted({c for a in linked for c in a.cve_ids})
    urls = [RELEASES_URL.format(major=raw.version.split(".")[0])]
    if raw.announcement_url:
        urls.append(raw.announcement_url)
    return Release(
        product=Product.PHP,
        version=raw.version,
        series=series_of(Product.PHP, raw.version),
        released_on=raw.released_on,
        has_security_fix=has_fix,
        advisory_ids=tuple(a.advisory_id for a in linked),
        cve_ids=tuple(cves),
        evidence_urls=tuple(urls),
        retrieved_at=fetched_at,
        needs_review=bool(reasons),
        review_reasons=tuple(reasons),
    )
