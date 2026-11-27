"""nginx: the security advisories XML, matched with the changes.xml of the release branches.

Sources (all official, all raw files of the nginx GitHub organisation, no token):

* ``nginx/nginx.org``  ``xml/en/security_advisories.xml``  -- one ``<item>`` per
  vulnerability: ``name``, ``cve`` (without the ``CVE-`` prefix), ``good`` (the fixed
  releases, ``1.31.10+, 1.30.8+``), ``vulnerable`` (the affected ranges).
  It carries no date and no severity.
* ``nginx/nginx``  ``docs/xml/nginx/changes.xml`` on ``master`` (the mainline releases,
  ``1.31.x``) and on ``stable-<X.Y>`` (the stable releases, ``1.30.x``). A change entry
  names its CVE in the English paragraph (``(CVE-2026-132779)``) and the ``<changes>``
  element carries the release version and date.

What this module decides (``docs/sources.md`` section 4 has the facts behind each):

* **Supported series.** nginx publishes no end dates. The two series that receive
  fixes are read from the ``good`` lists of the advisories: the newest series is the
  mainline (read from ``master``), the newest series with an even minor is the stable
  one (read from ``stable-<X.Y>``). Both come back as ``SeriesSupport`` with
  ``ends_on=None``. Fixes of older series are kept in the advisories but make no release.
* **Title and workaround.** ``title`` is the item's ``name`` (every item has one; it is required).
  The advisories XML has no workaround field, so ``workaround`` is always ``None``.
* **Matching by CVE number.** For an advisory the English text is taken from the change
  entry of one of its fixed releases (the branch of that series); failing that, from any
  entry of the files that names the same CVE. No entry at all keeps the advisory with
  ``evidence_text=None`` and a review reason: it is never dropped.
* **Nothing is guessed.** A broken ``good`` / ``vulnerable`` / ``cve`` value, a ``ver``
  that is not ``N.N.N``, a missing ``date`` -- all raise ``ParseError``. What the source
  legitimately does not give (an item without a CVE number such as ``CORE-2010-0121``,
  ``good="none"``, a CVE missing from changes.xml, a fixed release that changes.xml has
  not listed yet) is kept and carries a review reason. ``good="none"`` is the source saying
  outright that there is no fix: ``no_fix_stated=True`` (an unreadable fix would be ``False``).
* **changes.xml is read without any network access.** Its ``<!DOCTYPE ... SYSTEM
  "../../dtd/changes.dtd">`` is removed and the DTD's named entities (``&mdash;``) are
  replaced from the standard HTML entity table; any other DOCTYPE (an internal subset)
  is refused, so nothing can be defined or fetched by the document itself.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime

from advisory_runbook.errors import ParseError
from advisory_runbook.http import HttpClient
from advisory_runbook.models import (
    RELEASE_VERSION_RE,
    Advisory,
    Product,
    ProductSuccess,
    Release,
    SeriesSupport,
    series_of,
)
from advisory_runbook.sources import RawBundle, RawDocument

ADVISORIES_URL = (
    "https://raw.githubusercontent.com/nginx/nginx.org/master/xml/en/security_advisories.xml"
)
CHANGES_URL = "https://raw.githubusercontent.com/nginx/nginx/{ref}/docs/xml/nginx/changes.xml"
SITE = "https://nginx.org"

DOC_ADVISORIES = "advisories_xml"
DOC_CHANGES_MASTER = "changes_master"
DOC_CHANGES_STABLE = "changes_stable-{series}"

_ADVISORY_CVE_RE = re.compile(r"^\d{4}-\d{4,}$")
_GOOD_ENTRY_RE = re.compile(r"^(\d+\.\d+\.\d+)\+$")
_VULNERABLE_ENTRY_RE = re.compile(r"^(?:nginx/Windows )?\d+\.\d+\.\d+(?:-\d+\.\d+\.\d+)?$|^all$")
_CVE_IN_TEXT_RE = re.compile(r"CVE-\d{4}-\d{4,}")
_DOCTYPE_RE = re.compile(r"<!DOCTYPE\b[^>\[]*>")
_ENTITY_RE = re.compile(r"&(\w+);")
_XML_ENTITIES = frozenset({"lt", "gt", "amp", "quot", "apos"})
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# XML loading (no network, no entity definitions)
# ---------------------------------------------------------------------------


def _load_xml(body: bytes, what: str) -> ET.Element:
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParseError(f"{what}: not valid UTF-8: {exc}") from exc
    text = _DOCTYPE_RE.sub("", text, count=1)
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ParseError(f"{what}: unexpected DOCTYPE with an internal subset; refusing to parse")

    def entity(m: re.Match[str]) -> str:
        name = m.group(1)
        if name in _XML_ENTITIES:
            return m.group(0)
        resolved = html.unescape(m.group(0))
        if resolved == m.group(0):
            raise ParseError(f"{what}: unknown entity &{name};")
        return resolved

    text = _ENTITY_RE.sub(entity, text)
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise ParseError(f"{what}: not well-formed XML: {exc}") from exc


def _required(el: ET.Element, attr: str, what: str) -> str:
    value = el.get(attr)
    if value is None or not value.strip():
        raise ParseError(f"{what}: required attribute {attr!r} is missing")
    return value.strip()


# ---------------------------------------------------------------------------
# the advisories XML
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Item:
    name: str
    advisory_id: str
    cve_id: str | None
    affected: tuple[str, ...]
    fixed: tuple[str, ...]
    fixed_none: bool
    urls: tuple[str, ...]
    reasons: tuple[str, ...]


def _parse_items(body: bytes, doc_url: str) -> tuple[str, tuple[_Item, ...]]:
    """Return (the human page URL of the advisories, the items in document order)."""
    root = _load_xml(body, doc_url)
    if root.tag != "article":
        raise ParseError(f"{doc_url}: root element is <{root.tag}>, expected <article>")
    link = _required(root, "link", f"{doc_url} <article>")
    page_url = SITE + link if link.startswith("/") else link
    security = root.find("./section/security")
    if security is None:
        raise ParseError(f"{doc_url}: no <section><security> element")
    items: list[_Item] = []
    seen: set[str] = set()
    for el in security.findall("item"):
        what = f"{doc_url} <item name={el.get('name')!r}>"
        name = _required(el, "name", what)
        good = _required(el, "good", what)
        vulnerable = _required(el, "vulnerable", what)
        cve_attr = el.get("cve")
        core_attr = el.get("core")
        reasons: list[str] = []
        cve_id: str | None = None
        if cve_attr is not None:
            if not _ADVISORY_CVE_RE.match(cve_attr.strip()):
                raise ParseError(f"{what}: cve={cve_attr!r} is not <year>-<number>")
            cve_id = f"CVE-{cve_attr.strip()}"
            advisory_id = cve_id
        elif core_attr is not None and core_attr.strip():
            advisory_id = core_attr.strip()
            reasons.append(f"アドバイザリの項に CVE 番号が無い({advisory_id})")
        else:
            raise ParseError(f"{what}: neither 'cve' nor 'core' is given")
        if advisory_id in seen:
            raise ParseError(f"{doc_url}: advisory {advisory_id} appears twice")
        seen.add(advisory_id)

        fixed: list[str] = []
        fixed_none = good == "none"
        if fixed_none:
            reasons.append("修正版なし(good=none)")
        else:
            for part in good.split(","):
                m = _GOOD_ENTRY_RE.match(part.strip())
                if m is None:
                    raise ParseError(f"{what}: good={good!r} has an entry that is not 'N.N.N+'")
                fixed.append(m.group(1))
            if len(set(fixed)) != len(fixed):
                raise ParseError(f"{what}: good={good!r} lists a version twice")
        affected = tuple(p.strip() for p in vulnerable.split(","))
        for entry in affected:
            if not _VULNERABLE_ENTRY_RE.match(entry):
                raise ParseError(f"{what}: vulnerable={vulnerable!r}: unreadable entry {entry!r}")
        urls = [page_url]
        for attr in ("advisory", "href"):
            value = el.get(attr)
            if value and value.strip():
                urls.append(value.strip())
        items.append(
            _Item(
                name=name,
                advisory_id=advisory_id,
                cve_id=cve_id,
                affected=affected,
                fixed=tuple(fixed),
                fixed_none=fixed_none,
                urls=tuple(urls),
                reasons=tuple(reasons),
            )
        )
    if not items:
        raise ParseError(f"{doc_url}: no <item> in <security>")
    return page_url, tuple(items)


def _release_series(version: str) -> tuple[int, int]:
    major, minor, _patch = (int(x) for x in version.split("."))
    return (major, minor)


def supported_series(items: tuple[_Item, ...]) -> tuple[str, str]:
    """Return ``(mainline, stable)`` from the advisories' ``good`` lists.

    mainline = the newest series named; stable = the newest series with an even minor.
    Raises ``ParseError`` when nginx's naming rule (odd minor = mainline, even = stable)
    does not hold, instead of guessing.
    """
    series = {_release_series(v) for item in items for v in item.fixed}
    if not series:
        raise ParseError("advisories: no fixed version in any item")
    mainline = max(series)
    even = [s for s in series if s[1] % 2 == 0]
    if not even:
        raise ParseError("advisories: no stable (even minor) series among the fixed versions")
    stable = max(even)
    if mainline[1] % 2 == 0 or mainline == stable:
        raise ParseError(
            f"advisories: newest series {mainline[0]}.{mainline[1]} has an even minor; "
            "nginx's mainline/stable naming rule no longer holds"
        )
    return (f"{mainline[0]}.{mainline[1]}", f"{stable[0]}.{stable[1]}")


# ---------------------------------------------------------------------------
# changes.xml
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Change:
    kind: str | None
    cve_ids: tuple[str, ...]
    text: str | None


@dataclass(frozen=True)
class _Entry:
    version: str
    released_on: date
    changes: tuple[_Change, ...]


def _para_text(para: ET.Element) -> str:
    def walk(el: ET.Element) -> Iterator[str]:
        if el.text:
            yield el.text
        for child in el:
            if child.tag == "br":
                yield "\n"
            else:
                yield from walk(child)
            if child.tail:
                yield child.tail

    return re.sub(r"\s+", " ", "".join(walk(para))).strip()


def _parse_changes(body: bytes, doc_url: str) -> tuple[_Entry, ...]:
    root = _load_xml(body, doc_url)
    if root.tag != "change_log":
        raise ParseError(f"{doc_url}: root element is <{root.tag}>, expected <change_log>")
    entries: list[_Entry] = []
    seen: set[str] = set()
    for ch in root.findall("changes"):
        version = ch.get("ver", "")
        what = f"{doc_url} <changes ver={version!r}>"
        if not RELEASE_VERSION_RE.match(version):
            raise ParseError(f"{what}: ver is not N.N.N")
        raw_date = _required(ch, "date", what)
        if not _DATE_RE.match(raw_date):
            raise ParseError(f"{what}: date={raw_date!r} is not YYYY-MM-DD")
        try:
            released_on = date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ParseError(f"{what}: date={raw_date!r} is not a calendar date") from exc
        if version in seen:
            raise ParseError(f"{doc_url}: release {version} appears twice")
        seen.add(version)
        changes: list[_Change] = []
        for change in ch.findall("change"):
            paras = change.findall("para")
            en = [p for p in paras if p.get("lang") == "en"]
            text = _para_text(en[0]) if en else None
            if text == "":
                text = None
            cve_ids: list[str] = []
            for p in paras:
                for found in _CVE_IN_TEXT_RE.findall(_para_text(p)):
                    if found not in cve_ids:
                        cve_ids.append(found)
            changes.append(_Change(change.get("type"), tuple(cve_ids), text))
        entries.append(_Entry(version, released_on, tuple(changes)))
    if not entries:
        raise ParseError(f"{doc_url}: no <changes> entry")
    return tuple(entries)


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


def fetch(client: HttpClient, now: datetime) -> RawBundle:
    """Get the advisories XML, then the changes.xml of ``master`` and of the stable branch.

    The stable branch name (``stable-1.30``) is built from the advisories, so no GitHub
    API call is needed. A 404 for that branch is a ``FetchError`` from the client.
    """
    advisories = client.get(ADVISORIES_URL)
    _page, items = _parse_items(advisories.body, advisories.url)
    _mainline, stable = supported_series(items)
    master = client.get(CHANGES_URL.format(ref="master"))
    stable_doc = client.get(CHANGES_URL.format(ref=f"stable-{stable}"))
    return RawBundle.of(
        Product.NGINX,
        now,
        {
            DOC_ADVISORIES: RawDocument(advisories.url, advisories.body),
            DOC_CHANGES_MASTER: RawDocument(master.url, master.body),
            DOC_CHANGES_STABLE.format(series=stable): RawDocument(stable_doc.url, stable_doc.body),
        },
    )


# ---------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------


def _document(raw: RawBundle, name: str) -> RawDocument:
    doc = raw.documents.get(name)
    if doc is None:
        raise ParseError(f"nginx: document {name!r} was not fetched")
    return doc


def _find_text(
    item: _Item,
    branches: dict[str, tuple[str, dict[str, _Entry]]],
    ref_of_series: dict[str, str],
) -> tuple[str, str] | None:
    """Return ``(English text, changes.xml URL)`` for the item's CVE, or None.

    First the entry of a fixed release, in the branch of that release's series; then any
    entry of any branch file that names the same CVE (newest first).
    """
    cve = item.cve_id
    if cve is None:
        return None
    for version in item.fixed:
        ref = ref_of_series.get(series_of(Product.NGINX, version))
        if ref is None:
            continue
        url, entries = branches[ref]
        entry = entries.get(version)
        if entry is None:
            continue
        for change in entry.changes:
            if cve in change.cve_ids and change.text is not None:
                return change.text, url
    for url, entries in branches.values():
        for entry in entries.values():
            for change in entry.changes:
                if cve in change.cve_ids and change.text is not None:
                    return change.text, url
    return None


def parse(raw: RawBundle) -> ProductSuccess:
    """Turn the fetched documents into advisories, releases and the supported series."""
    adv_doc = _document(raw, DOC_ADVISORIES)
    page_url, items = _parse_items(adv_doc.body, adv_doc.url)
    mainline, stable = supported_series(items)

    master_doc = _document(raw, DOC_CHANGES_MASTER)
    stable_doc = _document(raw, DOC_CHANGES_STABLE.format(series=stable))
    # ref name -> (changes.xml URL, entries of that file by version); the two supported
    # series come from their own file, older entries of a file are kept for the CVE lookup.
    branches: dict[str, tuple[str, dict[str, _Entry]]] = {
        "master": (
            master_doc.url,
            {e.version: e for e in _parse_changes(master_doc.body, master_doc.url)},
        ),
        f"stable-{stable}": (
            stable_doc.url,
            {e.version: e for e in _parse_changes(stable_doc.body, stable_doc.url)},
        ),
    }
    ref_of_series = {mainline: "master", stable: f"stable-{stable}"}

    advisories: list[Advisory] = []
    for item in items:
        reasons = list(item.reasons)
        found = _find_text(item, branches, ref_of_series)
        urls = list(item.urls)
        if found is None:
            if item.cve_id is not None:
                reasons.append(
                    f"変更履歴(master・stable-{stable})に {item.cve_id} の項が無い"
                    "(成立条件の本文がない)"
                )
            else:
                reasons.append("CVE 番号が無いため変更履歴と突き合わせられず、成立条件の本文がない")
            text: str | None = None
        else:
            text, changes_url = found
            urls.append(changes_url)
        for version in item.fixed:
            ref = ref_of_series.get(series_of(Product.NGINX, version))
            if ref is None:
                continue
            entry = branches[ref][1].get(version)
            if entry is None:
                reasons.append(
                    f"修正版 {version} の項が変更履歴({ref})にまだ無い(反映の遅れの可能性)"
                )
            elif item.cve_id is not None and not any(
                item.cve_id in c.cve_ids for c in entry.changes
            ):
                reasons.append(f"修正版 {version} の変更履歴の項に {item.cve_id} が書かれていない")
        advisories.append(
            Advisory(
                product=Product.NGINX,
                advisory_id=item.advisory_id,
                cve_ids=(item.cve_id,) if item.cve_id is not None else (),
                severity=None,
                affected_versions=item.affected,
                fixed_versions=item.fixed,
                no_fix_stated=item.fixed_none,
                title=item.name,
                evidence_text=text,
                evidence_urls=tuple(dict.fromkeys(urls)),
                needs_review=bool(reasons),
                review_reasons=tuple(reasons),
            )
        )

    by_fixed: dict[str, list[Advisory]] = {}
    for adv in advisories:
        for version in adv.fixed_versions:
            by_fixed.setdefault(version, []).append(adv)

    releases: list[Release] = []
    for series, ref in ((mainline, "master"), (stable, f"stable-{stable}")):
        url, entries = branches[ref]
        for entry in entries.values():
            if series_of(Product.NGINX, entry.version) != series:
                continue
            linked = by_fixed.get(entry.version, [])
            security = [c for c in entry.changes if c.kind == "security"]
            has_fix = bool(linked) or bool(security)
            reasons = []
            linked_cves = {c for a in linked for c in a.cve_ids}
            if has_fix and not linked:
                named = sorted({c for ch in security for c in ch.cve_ids})
                reasons.append(
                    "変更履歴にセキュリティ修正があるが、アドバイザリ XML に対応する項が無い"
                    + (f"(変更履歴の CVE: {', '.join(named)})" if named else "(CVE 番号なし)")
                )
            elif linked:
                if not security:
                    reasons.append(
                        f"アドバイザリ XML は {entry.version} を修正版とするが、"
                        "変更履歴の項に security の変更が無い"
                    )
                extra = sorted({c for ch in security for c in ch.cve_ids} - linked_cves)
                if extra:
                    reasons.append(
                        "変更履歴の security 修正にあるがアドバイザリ XML に無い CVE: "
                        + ", ".join(extra)
                    )
                bare = [ch for ch in security if not ch.cve_ids]
                if bare:
                    reasons.append(f"CVE 番号のない security 修正が {len(bare)} 件ある")
            releases.append(
                Release(
                    product=Product.NGINX,
                    version=entry.version,
                    series=series,
                    released_on=entry.released_on,
                    has_security_fix=has_fix,
                    advisory_ids=tuple(sorted(a.advisory_id for a in linked)),
                    cve_ids=tuple(sorted(linked_cves)),
                    evidence_urls=(url,),
                    retrieved_at=raw.fetched_at,
                    needs_review=bool(reasons),
                    review_reasons=tuple(reasons),
                )
            )

    return ProductSuccess(
        product=Product.NGINX,
        fetched_at=raw.fetched_at,
        releases=tuple(releases),
        advisories=tuple(advisories),
        series=tuple(
            SeriesSupport(
                product=Product.NGINX,
                series=s,
                starts_on=None,
                ends_on=None,
                source_url=page_url,
            )
            for s in (mainline, stable)
        ),
        source_urls=(adv_doc.url, master_doc.url, stable_doc.url),
    )
