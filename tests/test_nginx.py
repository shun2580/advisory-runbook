"""nginx source: parsing the saved real documents, and the failure cases. No network.

The expected values in ``RELEASES`` were derived independently of the parser, with a regular
expression over the raw ``security_advisories.xml`` (release -> CVEs from the ``good`` lists) and
over the raw ``changes_*.xml`` (release dates), not with the code under test.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.http import HttpResponse
from advisory_runbook.models import Product, ProductSuccess
from advisory_runbook.sources import RawBundle, RawDocument, nginx

FIXTURES = Path(__file__).parent / "fixtures" / "nginx"
NOW = datetime(2026, 11, 27, 10, 9, tzinfo=UTC)
STABLE_DOC = "changes_stable-1.30"
MASTER_URL = nginx.CHANGES_URL.format(ref="master")
STABLE_URL = nginx.CHANGES_URL.format(ref="stable-1.30")

# version, date, CVEs fixed by that release first (empty = a release without a security fix)
RELEASES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("1.31.10", "2026-11-23", ("CVE-2026-132779",)),
    (
        "1.31.9",
        "2026-11-18",
        (
            "CVE-2026-113425",
            "CVE-2026-118899",
            "CVE-2026-120967",
            "CVE-2026-120993",
            "CVE-2026-121810",
            "CVE-2026-123007",
            "CVE-2026-123633",
            "CVE-2026-123634",
            "CVE-2026-123640",
            "CVE-2026-125283",
        ),
    ),
    ("1.31.8", "2026-10-21", ()),
    (
        "1.31.7",
        "2026-10-14",
        ("CVE-2026-15176", "CVE-2026-93479", "CVE-2026-95101", "CVE-2026-97205", "CVE-2026-97629"),
    ),
    ("1.31.6", "2026-09-15", ("CVE-2026-90439",)),
    ("1.31.5", "2026-09-02", ()),
    ("1.31.4", "2026-08-19", ()),
    ("1.31.3", "2026-07-15", ("CVE-2026-42533", "CVE-2026-56434", "CVE-2026-60005")),
    ("1.31.2", "2026-06-17", ("CVE-2026-42055", "CVE-2026-42530", "CVE-2026-48142")),
    ("1.31.1", "2026-05-22", ("CVE-2026-9256",)),
    (
        "1.31.0",
        "2026-05-13",
        (
            "CVE-2026-40460",
            "CVE-2026-40701",
            "CVE-2026-42926",
            "CVE-2026-42934",
            "CVE-2026-42945",
            "CVE-2026-42946",
        ),
    ),
    ("1.30.8", "2026-11-23", ("CVE-2026-132779",)),
    (
        "1.30.7",
        "2026-11-18",
        (
            "CVE-2026-113425",
            "CVE-2026-118899",
            "CVE-2026-120967",
            "CVE-2026-121810",
            "CVE-2026-123007",
            "CVE-2026-123633",
            "CVE-2026-123634",
            "CVE-2026-123640",
            "CVE-2026-125283",
        ),
    ),
    (
        "1.30.6",
        "2026-10-14",
        ("CVE-2026-15176", "CVE-2026-93479", "CVE-2026-95101", "CVE-2026-97205", "CVE-2026-97629"),
    ),
    ("1.30.5", "2026-09-15", ("CVE-2026-90439",)),
    ("1.30.4", "2026-07-15", ("CVE-2026-42533", "CVE-2026-56434", "CVE-2026-60005")),
    ("1.30.3", "2026-06-17", ("CVE-2026-42055", "CVE-2026-48142")),
    ("1.30.2", "2026-05-22", ("CVE-2026-9256",)),
    (
        "1.30.1",
        "2026-05-13",
        (
            "CVE-2026-40460",
            "CVE-2026-40701",
            "CVE-2026-42926",
            "CVE-2026-42934",
            "CVE-2026-42945",
            "CVE-2026-42946",
        ),
    ),
    ("1.30.0", "2026-04-14", ()),
)

# advisories whose CVE (or CORE id) is not in either changes.xml: they stay, marked for review
NOT_IN_CHANGES = {
    "CVE-2009-2629",
    "CVE-2009-3555",
    "CVE-2009-3896",
    "CVE-2009-3898",
    "CVE-2009-4487",
    "CVE-2010-2263",
    "CVE-2010-2266",
    "CVE-2011-4315",
    "CVE-2011-4963",
    "CVE-2012-1180",
    "CVE-2013-2070",
    "CORE-2010-0121",
}


def _bytes(name: str) -> dict[str, bytes]:
    return {
        "advisories": (FIXTURES / "security_advisories.xml").read_bytes(),
        "master": (FIXTURES / "changes_master.xml").read_bytes(),
        "stable": (FIXTURES / "changes_stable-1.30.xml").read_bytes(),
    }


def _bundle(
    advisories: bytes | None = None,
    master: bytes | None = None,
    stable: bytes | None = None,
) -> RawBundle:
    saved = _bytes("")
    return RawBundle.of(
        Product.NGINX,
        NOW,
        {
            nginx.DOC_ADVISORIES: RawDocument(
                nginx.ADVISORIES_URL, advisories or saved["advisories"]
            ),
            nginx.DOC_CHANGES_MASTER: RawDocument(MASTER_URL, master or saved["master"]),
            STABLE_DOC: RawDocument(STABLE_URL, stable or saved["stable"]),
        },
    )


def _text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def result() -> ProductSuccess:
    return nginx.parse(_bundle())


def _advisory(result: ProductSuccess, advisory_id: str):  # type: ignore[no-untyped-def]
    return next(a for a in result.advisories if a.advisory_id == advisory_id)


# ---------------------------------------------------------------------------
# the real documents
# ---------------------------------------------------------------------------


def test_counts_and_series(result: ProductSuccess) -> None:
    assert result.product is Product.NGINX
    assert result.fetched_at == NOW
    assert len(result.advisories) == 79
    assert len(result.releases) == 20
    assert [(s.series, s.starts_on, s.ends_on) for s in result.series] == [
        ("1.31", None, None),
        ("1.30", None, None),
    ]


def test_every_release_matches_the_independent_table(result: ProductSuccess) -> None:
    got = {r.version: r for r in result.releases}
    assert set(got) == {v for v, _d, _c in RELEASES}
    for version, day, cves in RELEASES:
        rel = got[version]
        assert rel.released_on == date.fromisoformat(day), version
        assert rel.cve_ids == cves, version
        assert rel.has_security_fix is bool(cves), version
        assert len(rel.advisory_ids) == len(cves), version
        assert not rel.needs_review, (version, rel.review_reasons)
        assert rel.retrieved_at == NOW


def test_releases_without_a_security_fix_carry_nothing(result: ProductSuccess) -> None:
    quiet = [r for r in result.releases if not r.has_security_fix]
    assert [r.version for r in quiet] == ["1.31.8", "1.31.5", "1.31.4", "1.30.0"]
    for rel in quiet:
        assert rel.advisory_ids == () and rel.cve_ids == ()


def test_mainline_only_cve_is_in_the_mainline_release_only(result: ProductSuccess) -> None:
    adv = _advisory(result, "CVE-2026-120993")
    assert adv.fixed_versions == ("1.31.9",)
    assert adv.affected_versions == ("1.31.4-1.31.8",)
    assert adv.needs_review is False
    assert adv.evidence_text is not None and "CVE-2026-120993" in adv.evidence_text
    by = {r.version: r for r in result.releases}
    assert "CVE-2026-120993" in by["1.31.9"].cve_ids
    assert "CVE-2026-120993" not in by["1.30.7"].cve_ids


def test_cve_in_both_branches_is_in_both_releases(result: ProductSuccess) -> None:
    adv = _advisory(result, "CVE-2026-132779")
    assert adv.fixed_versions == ("1.31.10", "1.30.8")
    assert adv.affected_versions == ("1.21.4-1.31.9",)
    assert adv.severity is None
    assert adv.evidence_text == (
        'when using the "ssl_early_data" directive a client might cause excessive CPU usage '
        "(CVE-2026-132779)."
    )
    assert adv.evidence_urls == (
        "https://nginx.org/en/security_advisories.html",
        "https://my.f5.com/manage/s/article/K000163947",
        MASTER_URL,
    )
    by = {r.version: r for r in result.releases}
    assert by["1.31.10"].advisory_ids == by["1.30.8"].advisory_ids == ("CVE-2026-132779",)


def test_every_advisory_carries_the_items_name_as_its_title(result: ProductSuccess) -> None:
    names = re.findall(r'<item\s+name="([^"]*)"', _text("security_advisories.xml"))
    assert len(names) == 79
    assert [a.title for a in result.advisories] == [html.unescape(n) for n in names]
    assert _advisory(result, "CVE-2026-132779").title == (
        "Excessive CPU usage in TLS 1.3 with ssl_early_data"
    )
    assert (
        _advisory(result, "CVE-2026-125283").title
        == "Buffer overflow when using alias with try_files"
    )
    assert (
        _advisory(result, "CORE-2010-0121").title
        == "Vulnerabilities with Windows 8.3 filename pseudonyms"
    )
    assert all(a.workaround is None for a in result.advisories)  # the source has no such field


def test_a_changed_title_changes_the_hash() -> None:
    text = _text("security_advisories.xml").replace(
        "Excessive CPU usage in TLS 1.3 with ssl_early_data", "Excessive CPU usage (renamed)"
    )
    changed = nginx.parse(_bundle(advisories=text.encode()))
    assert _advisory(changed, "CVE-2026-132779").title == "Excessive CPU usage (renamed)"
    before = {a.advisory_id: a.content_hash() for a in nginx.parse(_bundle()).advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == ["CVE-2026-132779"]


def test_text_with_line_breaks_is_one_line_of_english(result: ProductSuccess) -> None:
    adv = _advisory(result, "CVE-2026-125283")
    assert adv.evidence_text == (
        "a buffer overflow might occur in a worker process when using the "
        '"try_files" and "alias" directives in certain configurations (CVE-2026-125283). '
        "Thanks to Marc Luchian and Liviu-Alexandru Bud."
    )


def test_cve_missing_from_changes_is_kept_and_marked(result: ProductSuccess) -> None:
    marked = {a.advisory_id for a in result.advisories if a.needs_review}
    assert marked == NOT_IN_CHANGES
    adv = _advisory(result, "CVE-2009-3898")
    assert adv.evidence_text is None
    assert adv.needs_review is True
    assert "CVE-2009-3898" in adv.review_reasons[0] and "本文がない" in adv.review_reasons[0]
    assert adv.fixed_versions == ("0.8.17", "0.7.63")


def test_item_without_cve_number_is_kept(result: ProductSuccess) -> None:
    adv = _advisory(result, "CORE-2010-0121")
    assert adv.cve_ids == ()
    assert adv.evidence_text is None and adv.needs_review
    assert any("CVE 番号が無い" in r for r in adv.review_reasons)
    assert adv.affected_versions == ("nginx/Windows 0.7.52-0.8.32",)
    assert adv.fixed_versions == ("0.8.33", "0.7.65")
    assert "http://www.coresecurity.com/content/filename-pseudonyms-vulnerabilities" in (
        adv.evidence_urls
    )


def test_good_none_is_kept_with_no_fixed_version(result: ProductSuccess) -> None:
    adv = _advisory(result, "CVE-2009-4487")
    assert adv.fixed_versions == ()
    assert adv.affected_versions == ("all",)
    assert adv.no_fix_stated is True  # the source says outright that there is no fix
    assert any("good=none" in r for r in adv.review_reasons)
    others = [a for a in result.advisories if a.advisory_id != "CVE-2009-4487"]
    assert not any(a.no_fix_stated for a in others)
    # every other advisory names a fixed version; none is "unreadable"
    assert all(a.fixed_versions for a in others)


def test_windows_and_multi_range_affected_text_is_kept_as_published(
    result: ProductSuccess,
) -> None:
    assert _advisory(result, "CVE-2011-4963").affected_versions == ("nginx/Windows 0.7.52-1.3.0",)
    multi = [a for a in result.advisories if len(a.affected_versions) > 1]
    assert len(multi) == 10  # 6 'range, range' + 4 'range, single'
    assert all(", " not in v for a in multi for v in a.affected_versions)


def test_old_series_fixes_make_no_release(result: ProductSuccess) -> None:
    assert {r.series for r in result.releases} == {"1.31", "1.30"}
    assert _advisory(result, "CVE-2013-2070").fixed_versions == ("1.5.0", "1.4.1", "1.2.9")


def test_parsing_twice_gives_the_same_hashes(result: ProductSuccess) -> None:
    again = nginx.parse(_bundle())
    assert [a.content_hash() for a in again.advisories] == [
        a.content_hash() for a in result.advisories
    ]
    assert again == result


# ---------------------------------------------------------------------------
# legitimate gaps in the data: kept and marked, never dropped
# ---------------------------------------------------------------------------


def _drop_release(changes: str, version: str) -> bytes:
    pattern = re.compile(rf'<changes ver="{re.escape(version)}".*?</changes>\s*', re.S)
    cut, n = pattern.subn("", changes)
    assert n == 1
    return cut.encode()


def test_fixed_release_not_yet_in_changes_is_marked_on_the_advisory() -> None:
    result = nginx.parse(_bundle(master=_drop_release(_text("changes_master.xml"), "1.31.10")))
    assert "1.31.10" not in {r.version for r in result.releases}
    assert "1.30.8" in {r.version for r in result.releases}
    adv = _advisory(result, "CVE-2026-132779")
    assert adv.needs_review
    assert any("1.31.10" in r and "まだ無い" in r for r in adv.review_reasons)
    assert adv.evidence_text is not None  # still found, in the stable file


def test_cve_missing_from_both_files_loses_only_its_text() -> None:
    master = _text("changes_master.xml").replace("CVE-2026-132779", "CVE-2026-000001")
    stable = _text("changes_stable-1.30.xml").replace("CVE-2026-132779", "CVE-2026-000001")
    result = nginx.parse(_bundle(master=master.encode(), stable=stable.encode()))
    adv = _advisory(result, "CVE-2026-132779")
    assert adv.evidence_text is None and adv.needs_review
    by = {r.version: r for r in result.releases}
    assert by["1.31.10"].needs_review  # the changes entry names a CVE the advisories lack
    assert any("CVE-2026-000001" in r for r in by["1.31.10"].review_reasons)
    assert by["1.31.10"].cve_ids == ("CVE-2026-132779",)


def test_security_release_with_no_advisory_item_is_kept_and_marked() -> None:
    advisories = _text("security_advisories.xml")
    item = re.compile(r'<item name="Excessive CPU usage in TLS 1.3[^>]*>\s*</item>\s*', re.S)
    cut, n = item.subn("", advisories)
    assert n == 1
    result = nginx.parse(_bundle(advisories=cut.encode()))
    by = {r.version: r for r in result.releases}
    for version in ("1.31.10", "1.30.8"):
        assert by[version].has_security_fix is True
        assert by[version].advisory_ids == () and by[version].cve_ids == ()
        assert by[version].needs_review
        assert "CVE-2026-132779" in by[version].review_reasons[0]


# ---------------------------------------------------------------------------
# a broken required field fails the product
# ---------------------------------------------------------------------------


def _advisories_with(old: str, new: str) -> bytes:
    text = _text("security_advisories.xml")
    assert text.count(old) == 1, old
    return text.replace(old, new).encode()


FIRST_ITEM_GOOD = 'good="1.31.10+, 1.30.8+"'


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (FIRST_ITEM_GOOD, "", "'good' is missing"),
        (FIRST_ITEM_GOOD, 'good="1.31.10, 1.30.8"', "not 'N.N.N+'"),
        (FIRST_ITEM_GOOD, 'good="1.31.10+, 1.31.10+"', "lists a version twice"),
        ('vulnerable="1.21.4-1.31.9"', "", "'vulnerable' is missing"),
        ('vulnerable="1.21.4-1.31.9"', 'vulnerable="1.21.4 to 1.31.9"', "unreadable entry"),
        ('cve="2026-132779"', 'cve="2026-12"', "is not <year>-<number>"),
        ('cve="2026-132779"', "", "neither 'cve' nor 'core'"),
        ('cve="2026-132779"', 'cve="2026-123634"', "appears twice"),
        ('name="Excessive CPU usage in TLS 1.3 with ssl_early_data"', "", "'name' is missing"),
        ('link="/en/security_advisories.html"', "", "'link' is missing"),
    ],
)
def test_broken_advisory_field_raises(old: str, new: str, message: str) -> None:
    with pytest.raises(ParseError, match=re.escape(message)):
        nginx.parse(_bundle(advisories=_advisories_with(old, new)))


def test_no_item_at_all_raises() -> None:
    text = re.sub(r"<item\b.*?</item>", "", _text("security_advisories.xml"), flags=re.S)
    with pytest.raises(ParseError, match="no <item>"):
        nginx.parse(_bundle(advisories=text.encode()))


def test_advisories_without_a_security_section_raise() -> None:
    text = _text("security_advisories.xml").replace("security>", "securitee>")
    with pytest.raises(ParseError, match=re.escape("no <section><security>")):
        nginx.parse(_bundle(advisories=text.encode()))


def test_advisories_that_are_not_xml_raise() -> None:
    with pytest.raises(ParseError, match="not well-formed XML"):
        nginx.parse(_bundle(advisories=b"<article><section>"))
    with pytest.raises(ParseError, match="not valid UTF-8"):
        nginx.parse(_bundle(advisories=b"\xff\xfe"))
    with pytest.raises(ParseError, match="expected <article>"):
        nginx.parse(_bundle(advisories=b"<html/>"))


def _changes_with(name: str, old: str, new: str) -> bytes:
    text = _text(name)
    assert text.count(old) >= 1, old
    return text.replace(old, new, 1).encode()


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            '<changes ver="1.31.10" date="2026-11-23">',
            '<changes ver="1.31.10">',
            "'date' is missing",
        ),
        (
            '<changes ver="1.31.10" date="2026-11-23">',
            '<changes ver="1.31.10" date="23.11.2026">',
            "is not YYYY-MM-DD",
        ),
        (
            '<changes ver="1.31.10" date="2026-11-23">',
            '<changes ver="1.31.10" date="2026-13-45">',
            "not a calendar date",
        ),
        ('<changes ver="1.31.10"', '<changes ver="1.31"', "ver is not N.N.N"),
        ('<changes ver="1.31.10"', '<changes ver="1.31.9"', "appears twice"),
        ("<change_log", "<changelog", "expected <change_log>"),
    ],
)
def test_broken_changes_field_raises(old: str, new: str, message: str) -> None:
    broken = _changes_with("changes_master.xml", old, new)
    if old == "<change_log":
        broken = broken.replace(b"</change_log>", b"</changelog>")
    with pytest.raises(ParseError, match=re.escape(message)):
        nginx.parse(_bundle(master=broken))


def test_broken_stable_changes_raises_too() -> None:
    broken = _changes_with(
        "changes_stable-1.30.xml",
        '<changes ver="1.30.8" date="2026-11-23">',
        '<changes ver="1.30.8">',
    )
    with pytest.raises(ParseError, match="'date' is missing"):
        nginx.parse(_bundle(stable=broken))


def test_missing_document_raises() -> None:
    full = _bundle()
    for name in list(full.documents):
        docs = {k: v for k, v in full.documents.items() if k != name}
        with pytest.raises(ParseError, match="was not fetched"):
            nginx.parse(RawBundle.of(Product.NGINX, NOW, docs))


def test_naming_rule_that_no_longer_holds_raises() -> None:
    # every fixed version moved to an even-minor series: there is no mainline any more
    text = re.sub(r"\b1\.31\.(\d+)\+", r"1.32.\1+", _text("security_advisories.xml"))
    with pytest.raises(ParseError, match="naming rule"):
        nginx.parse(_bundle(advisories=text.encode()))


# ---------------------------------------------------------------------------
# reading changes.xml safely
# ---------------------------------------------------------------------------


def test_dtd_entity_is_resolved_without_fetching_anything() -> None:
    body = (
        b'<?xml version="1.0" ?>\n<!DOCTYPE change_log SYSTEM "../../dtd/changes.dtd" >\n'
        b'<change_log><changes ver="1.2.3" date="2026-01-02"><change type="security">'
        b'<para lang="en">a &mdash; b &lt;c&gt; (CVE-2026-1111)</para>'
        b"</change></changes></change_log>"
    )
    (entry,) = nginx._parse_changes(body, "test")
    assert entry.changes[0].text == "a — b <c> (CVE-2026-1111)"
    assert entry.changes[0].cve_ids == ("CVE-2026-1111",)


def test_change_without_english_text_has_no_text_but_keeps_its_cve() -> None:
    body = (
        b'<change_log><changes ver="1.2.3" date="2026-01-02">'
        b'<change type="security"><para lang="ru">(CVE-2026-1111)</para></change>'
        b'<change type="bugfix"><para lang="en">   </para></change>'
        b"</changes></change_log>"
    )
    (entry,) = nginx._parse_changes(body, "test")
    assert [(c.kind, c.cve_ids, c.text) for c in entry.changes] == [
        ("security", ("CVE-2026-1111",), None),
        ("bugfix", (), None),
    ]


def test_doctype_with_an_internal_subset_is_refused() -> None:
    body = b'<!DOCTYPE change_log [<!ENTITY x "y">]><change_log/>'
    with pytest.raises(ParseError, match="DOCTYPE"):
        nginx._parse_changes(body, "test")


def test_unknown_entity_is_refused() -> None:
    body = (
        b'<change_log><changes ver="1.2.3" date="2026-01-02">&nosuchthing;</changes></change_log>'
    )
    with pytest.raises(ParseError, match="unknown entity"):
        nginx._parse_changes(body, "test")


# ---------------------------------------------------------------------------
# fetch (a client that serves the saved bytes)
# ---------------------------------------------------------------------------


class _Client:
    def __init__(self, routes: Mapping[str, bytes]) -> None:
        self.routes = dict(routes)
        self.requests: list[str] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append(url)
        if url not in self.routes:
            raise FetchError(f"{url}: HTTP 404 Not Found")
        return HttpResponse(url=url, status=200, body=self.routes[url])


def _routes() -> dict[str, bytes]:
    saved = _bytes("")
    return {
        nginx.ADVISORIES_URL: saved["advisories"],
        MASTER_URL: saved["master"],
        STABLE_URL: saved["stable"],
    }


def test_fetch_asks_for_exactly_three_documents_and_parse_agrees() -> None:
    client = _Client(_routes())
    raw = nginx.fetch(client, NOW)
    assert client.requests == [nginx.ADVISORIES_URL, MASTER_URL, STABLE_URL]
    assert raw.product is Product.NGINX and raw.fetched_at == NOW
    assert set(raw.documents) == {nginx.DOC_ADVISORIES, nginx.DOC_CHANGES_MASTER, STABLE_DOC}
    assert all(u.startswith("https://raw.githubusercontent.com/nginx/") for u in client.requests)
    assert nginx.parse(raw) == nginx.parse(_bundle())


def test_fetch_failure_of_any_document_is_a_fetch_error() -> None:
    for url in (nginx.ADVISORIES_URL, MASTER_URL, STABLE_URL):
        routes = _routes()
        del routes[url]
        with pytest.raises(FetchError, match="404"):
            nginx.fetch(_Client(routes), NOW)


def test_fetch_with_a_broken_advisories_file_raises_a_parse_error() -> None:
    routes = _routes()
    routes[nginx.ADVISORIES_URL] = b"<article"
    with pytest.raises(ParseError):
        nginx.fetch(_Client(routes), NOW)
