"""Apache httpd source: parsing the 22 synthetic records, and the failure cases. No network.

The records are made up (``tests/fixtures/synthetic/apache/README.md``); none holds text of an
official record. They cover both formats (CVE JSON 4.0 and 5.0 / 5.1), a state other than
``PUBLISHED``, and every case the parser has a rule for.

``RELEASES`` and ``FULL`` were written by hand from the records, not by running the parser: each
release is the ``"<N.N.N> released"`` row of a record's ``timeline``, read by eye.
The saved listing and the 22 JSON files are one consistent snapshot: every file's git blob sha
equals the ``sha`` the saved listing gives for it (checked in
``test_the_saved_listing_gives_each_files_git_blob_sha``).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.http import HttpResponse
from advisory_runbook.models import Product, ProductSuccess, Severity
from advisory_runbook.sources import RawBundle, RawDocument, apache

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic" / "apache"
JSON_DIR = FIXTURES / "cve_json"
NOW = datetime(2026, 11, 27, 10, 9, tzinfo=UTC)

# release -> (earliest date any record gives, number of records whose timeline names it)
RELEASES: tuple[tuple[str, str, int], ...] = (
    ("2.4.10", "2014-01-10", 2),
    ("2.4.25", "2015-02-20", 3),
    ("2.4.28", "2016-06-15", 1),
    ("2.4.48", "2017-03-01", 2),
    ("2.4.49", "2017-09-12", 1),
    ("2.4.54", "2018-05-08", 1),
    ("2.4.56", "2019-03-06", 1),
    ("2.4.66", "2023-12-04", 1),
    ("2.4.67", "2024-05-04", 1),
    ("2.4.69", "2025-10-01", 2),
    ("2.4.71", "2026-11-11", 3),
)

FULL: dict[str, tuple[str, ...]] = {
    "2.4.28": ("CVE-0000-0006",),
    "2.4.66": ("CVE-0000-0014",),
    "2.4.71": ("CVE-0000-0018", "CVE-0000-0019", "CVE-0000-0020"),
    "2.4.48": ("CVE-0000-0007", "CVE-0000-0008"),
    "2.4.25": ("CVE-0000-0003", "CVE-0000-0004", "CVE-0000-0005"),
    "2.4.69": ("CVE-0000-0016", "CVE-0000-0017"),
}

# the five records that need a human, and why (the first words of the reason)
REVIEW = {
    "CVE-0000-0004": "深刻度が読めない",
    "CVE-0000-0005": "2.4.25 の公開日",
    "CVE-0000-0010": "timeline に「2.4.x released」の行が読めず",
    "CVE-0000-0012": "timeline に「2.4.x released」の行が読めず",
    "CVE-0000-0013": "defaultStatus が 'unknown'",
}


@cache
def _files() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(JSON_DIR.glob("*.json"))}


def _listing() -> bytes:
    return (FIXTURES / "git_tree_json_dir.json").read_bytes()


def _bundle(
    *,
    replace: Mapping[str, bytes] | None = None,
    drop: str | None = None,
    listing: bytes | None = None,
) -> RawBundle:
    docs = {apache.DOC_LISTING: RawDocument(apache.LISTING_URL, listing or _listing())}
    files = dict(_files())
    files.update(replace or {})
    for name, body in files.items():
        if name == drop:
            continue
        docs[apache.DOC_JSON.format(name=name)] = RawDocument(
            apache.RAW_URL.format(name=name), body
        )
    return RawBundle.of(Product.APACHE, NOW, docs)


def _edited(name: str, change: Any) -> bytes:
    data = json.loads(_files()[name])
    change(data)
    return json.dumps(data, indent=2).encode()


@pytest.fixture(scope="module")
def result() -> ProductSuccess:
    return apache.parse(_bundle())


def _advisory(result: ProductSuccess, advisory_id: str):  # type: ignore[no-untyped-def]
    return next(a for a in result.advisories if a.advisory_id == advisory_id)


# ---------------------------------------------------------------------------
# the synthetic records
# ---------------------------------------------------------------------------


def test_the_saved_snapshot_is_whole() -> None:
    listing = json.loads(_listing())
    assert listing["truncated"] is False
    assert sorted(t["path"] for t in listing["tree"]) == sorted(_files())
    assert len(_files()) == 22


def test_the_saved_listing_gives_each_files_git_blob_sha() -> None:
    for entry in json.loads(_listing())["tree"]:
        body = _files()[entry["path"]]
        assert entry["size"] == len(body)
        assert entry["sha"] == hashlib.sha1(b"blob %d\0" % len(body) + body).hexdigest()


def test_counts_and_series(result: ProductSuccess) -> None:
    assert result.product is Product.APACHE and result.fetched_at == NOW
    assert len(result.advisories) == 20  # 18 with a readable 2.4 release row + 2 unreadable
    assert len(result.releases) == 11
    assert [(s.series, s.starts_on, s.ends_on) for s in result.series] == [("2.4", None, None)]


def test_every_release_matches_the_independent_table(result: ProductSuccess) -> None:
    got = {r.version: r for r in result.releases}
    assert list(got) == [v for v, _d, _n in RELEASES]  # ascending order
    for version, day, count in RELEASES:
        rel = got[version]
        assert rel.released_on == date.fromisoformat(day), version
        assert len(rel.cve_ids) == len(rel.advisory_ids) == count, version
        assert rel.has_security_fix is True and rel.series == "2.4"
        assert rel.cve_ids == tuple(sorted(rel.cve_ids))
    assert sum(len(r.cve_ids) for r in result.releases) == 18


@pytest.mark.parametrize("version", sorted(FULL))
def test_release_cve_lists_match_the_independent_derivation(
    result: ProductSuccess, version: str
) -> None:
    rel = next(r for r in result.releases if r.version == version)
    assert rel.cve_ids == FULL[version]
    assert rel.advisory_ids == FULL[version]


def test_the_five_records_that_need_review_are_exactly_these(result: ProductSuccess) -> None:
    marked = {a.advisory_id: a for a in result.advisories if a.needs_review}
    assert set(marked) == set(REVIEW)
    for cve, start in REVIEW.items():
        assert any(r.startswith(start) for r in marked[cve].review_reasons), cve
        assert marked[cve].evidence_text  # text is kept even when something else is unclear


def test_unreadable_release_rows_leave_no_fixed_version_and_quote_the_timeline(
    result: ProductSuccess,
) -> None:
    for cve, quoted in (
        ("CVE-0000-0010", "2.4.49 release"),
        ("CVE-0000-0012", "released in 2.4.54"),
    ):
        adv = _advisory(result, cve)
        assert adv.fixed_versions == ()
        assert quoted in adv.review_reasons[0]
    assert "CVE-0000-0010" not in next(r for r in result.releases if r.version == "2.4.49").cve_ids
    assert "CVE-0000-0012" not in next(r for r in result.releases if r.version == "2.4.54").cve_ids


def test_an_unreadable_fix_is_never_a_stated_no_fix(result: ProductSuccess) -> None:
    """Apache never says "no fix": an empty ``fixed_versions`` means it could not be read."""
    empty = [a for a in result.advisories if not a.fixed_versions]
    assert {a.advisory_id for a in empty} == {"CVE-0000-0010", "CVE-0000-0012"}
    for adv in empty:
        assert adv.no_fix_stated is False
        assert adv.needs_review and adv.review_reasons
    assert not any(a.no_fix_stated for a in result.advisories)


def test_conflicting_release_date_is_marked_on_release_and_on_the_odd_record(
    result: ProductSuccess,
) -> None:
    rel = next(r for r in result.releases if r.version == "2.4.25")
    assert rel.released_on == date(2015, 2, 20)
    assert rel.needs_review and "2015-02-20, 2019-08-07" in rel.review_reasons[0]
    odd = _advisory(result, "CVE-0000-0005")
    assert "2019-08-07" in odd.review_reasons[0] and "2015-02-20" in odd.review_reasons[0]
    assert odd.fixed_versions == ("2.4.25",)
    assert not _advisory(result, "CVE-0000-0003").needs_review
    assert [r.version for r in result.releases if r.needs_review] == ["2.4.25"]


def test_cve_json_4_0_record(result: ProductSuccess) -> None:
    adv = _advisory(result, "CVE-0000-0007")
    assert adv.cve_ids == ("CVE-0000-0007",)
    assert adv.severity is Severity.IMPORTANT
    assert adv.affected_versions == ("= 2.4.47",)
    assert adv.fixed_versions == ("2.4.48",)
    assert adv.evidence_text is not None
    assert adv.evidence_text.startswith("Synthetic record seven: the example protocol handler")
    assert adv.evidence_urls == (apache.RAW_URL.format(name="CVE-0000-0007.json"), apache.PAGE_URL)
    assert not adv.needs_review


def test_cve_json_5_0_record_has_the_fixed_release_from_the_timeline_only(
    result: ProductSuccess,
) -> None:
    adv = _advisory(result, "CVE-0000-0016")
    assert adv.severity is Severity.MODERATE
    assert adv.affected_versions == (">= 0, <= 2.4.68",)
    assert adv.fixed_versions == ("2.4.69",)
    assert adv.evidence_text is not None and adv.evidence_text.startswith(
        "Integer overflow in mod_sample in Apache HTTP Server through 2.4.68"
    )
    assert not adv.needs_review


def test_title_comes_from_both_formats_and_is_never_empty(result: ProductSuccess) -> None:
    assert _advisory(result, "CVE-0000-0016").title == "mod_sample namespace overflow"  # 5.0
    assert _advisory(result, "CVE-0000-0014").title == (
        "Apache HTTP Server: mod_sample, unintended retry intervals"
    )  # 5.1
    assert _advisory(result, "CVE-0000-0007").title == "Synthetic title seven"  # 4.0
    assert all(a.title for a in result.advisories)


def test_workaround_exists_only_for_the_two_4_0_records_that_have_one(
    result: ProductSuccess,
) -> None:
    with_workaround = {a.advisory_id: a.workaround for a in result.advisories if a.workaround}
    assert with_workaround == {
        "CVE-0000-0007": (
            "On unpatched servers, remove the example protocol from the `ExampleProtocols` setting."
        ),
        "CVE-0000-0008": "Disable the example protocol.",
    }


def test_5_x_workarounds_are_carried_when_a_record_has_them_and_a_missing_title_is_none() -> None:
    def add(data: dict[str, Any]) -> None:
        cna = data["containers"]["cna"]
        cna["workarounds"] = [
            {"lang": "en", "value": "Disable mod_dav_fs."},
            {"lang": "de", "value": "Deaktivieren."},
            {"lang": "en", "value": "Restrict PROPPATCH."},
        ]
        del cna["title"]

    result = apache.parse(_bundle(replace={V5: _edited(V5, add)}))
    adv = _advisory(result, "CVE-0000-0016")
    assert adv.workaround == "Disable mod_dav_fs.\n\nRestrict PROPPATCH."
    assert adv.title is None
    assert not adv.needs_review  # a missing title is not a reason to doubt the record


def test_cve_json_5_1_range_and_single_version_forms(result: ProductSuccess) -> None:
    assert _advisory(result, "CVE-0000-0014").affected_versions == (">= 2.4.30, < 2.4.66",)
    assert _advisory(result, "CVE-0000-0017").affected_versions == ("= 2.4.68",)
    assert _advisory(result, "CVE-0000-0015").fixed_versions == ("2.4.67",)  # state "RESERVED"


def test_record_that_is_not_about_2_4_is_left_out(result: ProductSuccess) -> None:
    ids = {a.advisory_id for a in result.advisories}
    assert "CVE-0000-0021" not in ids  # fixed in 2.2.25 and 2.0.65 only
    assert "CVE-0000-0022" not in ids  # 2.2 / 2.0 / 1.3
    assert all(v.startswith("2.4.") for a in result.advisories for v in a.fixed_versions)


def test_record_that_also_concerns_older_series_keeps_only_2_4_fixes(
    result: ProductSuccess,
) -> None:
    adv = _advisory(result, "CVE-0000-0006")
    assert adv.fixed_versions == ("2.4.28",)
    assert "= 2.2.34" in adv.affected_versions  # what the source says is kept as published


def test_severity_words_are_the_sources_own(result: ProductSuccess) -> None:
    words = {a.severity for a in result.advisories}
    assert words == {
        Severity.LOW,
        Severity.MODERATE,
        Severity.IMPORTANT,
        Severity.CRITICAL,
        None,
    }
    assert _advisory(result, "CVE-0000-0004").severity is None


def test_parsing_twice_gives_the_same_hashes(result: ProductSuccess) -> None:
    again = apache.parse(_bundle())
    assert again == result
    assert [a.content_hash() for a in again.advisories] == [
        a.content_hash() for a in result.advisories
    ]


def test_a_changed_severity_changes_only_that_advisorys_hash(result: ProductSuccess) -> None:
    def bump(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["metrics"][0]["other"]["content"]["text"] = "important"

    changed = apache.parse(
        _bundle(replace={"CVE-0000-0016.json": _edited("CVE-0000-0016.json", bump)})
    )
    before = {a.advisory_id: a.content_hash() for a in result.advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == ["CVE-0000-0016"]
    assert _advisory(changed, "CVE-0000-0016").severity is Severity.IMPORTANT


# ---------------------------------------------------------------------------
# a broken required field fails the product
# ---------------------------------------------------------------------------


def _expect_error(name: str, change: Any, message: str) -> None:
    with pytest.raises(ParseError, match=re.escape(message)):
        apache.parse(_bundle(replace={name: _edited(name, change)}))


def _del(path: tuple[str, ...]) -> Any:
    def change(data: dict[str, Any]) -> None:
        cur: Any = data
        for key in path[:-1]:
            cur = cur[key]
        del cur[path[-1]]

    return change


V5 = "CVE-0000-0016.json"
V4 = "CVE-0000-0007.json"


@pytest.mark.parametrize(
    ("name", "path", "message"),
    [
        (V5, ("cveMetadata", "cveId"), "cveMetadata.cveId is missing"),
        (V5, ("containers", "cna"), "containers.cna is missing"),
        (V5, ("containers", "cna", "descriptions"), "descriptions is missing"),
        (V5, ("containers", "cna", "affected"), "affected is missing"),
        (V4, ("CVE_data_meta", "ID"), "CVE_data_meta.ID is missing"),
        (V4, ("description", "description_data"), "description.description_data is missing"),
        (V4, ("affects", "vendor", "vendor_data"), "affects.vendor.vendor_data is missing"),
    ],
)
def test_missing_required_field_raises(name: str, path: tuple[str, ...], message: str) -> None:
    _expect_error(name, _del(path), message)


def test_unknown_format_or_version_raises() -> None:
    def other_version(data: dict[str, Any]) -> None:
        data["dataVersion"] = "6.0"

    _expect_error(V5, other_version, "unknown record format")

    def other_type(data: dict[str, Any]) -> None:
        data["data_version"] = "3.0"

    _expect_error(V4, other_type, "unknown record format")


def test_id_that_does_not_match_the_file_name_raises() -> None:
    def other_id(data: dict[str, Any]) -> None:
        data["cveMetadata"]["cveId"] = "CVE-0000-9999"

    _expect_error(V5, other_id, "does not match the file name")


def test_no_english_description_raises() -> None:
    def german(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["descriptions"][0]["lang"] = "de"

    _expect_error(V5, german, "no English description")


def test_no_affected_version_raises() -> None:
    def none(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["affected"][0]["versions"] = []

    _expect_error(V5, none, "no affected version")

    def none4(data: dict[str, Any]) -> None:
        data["affects"]["vendor"]["vendor_data"][0]["product"]["product_data"][0]["version"][
            "version_data"
        ] = []

    _expect_error(V4, none4, "no affected version")


def test_another_product_raises() -> None:
    def other(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["affected"][0]["product"] = "Apache Tomcat"

    _expect_error(V5, other, "unexpected product")


def test_both_less_than_forms_raises() -> None:
    def both(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["affected"][0]["versions"][0]["lessThan"] = "2.4.69"

    _expect_error(V5, both, "both lessThan and lessThanOrEqual")


def test_timeline_row_without_text_raises() -> None:
    def hollow(data: dict[str, Any]) -> None:
        data["containers"]["cna"]["timeline"][0] = {"time": "2026-07-28T12:00:00.000Z"}

    _expect_error(V5, hollow, "no text value")


def test_json_that_is_not_json_raises() -> None:
    with pytest.raises(ParseError, match="not JSON"):
        apache.parse(_bundle(replace={V5: b"<html>rate limited</html>"}))
    with pytest.raises(ParseError, match="top level is not an object"):
        apache.parse(_bundle(replace={V5: b"[]"}))


def test_file_in_the_listing_but_not_fetched_raises() -> None:
    with pytest.raises(ParseError, match=r"CVE-0000-0016.json is in the listing"):
        apache.parse(_bundle(drop=V5))


def test_missing_listing_raises() -> None:
    full = _bundle()
    docs = {k: v for k, v in full.documents.items() if k != apache.DOC_LISTING}
    with pytest.raises(ParseError, match="'listing' was not fetched"):
        apache.parse(RawBundle.of(Product.APACHE, NOW, docs))


# ---------------------------------------------------------------------------
# legitimate odd data: kept and marked
# ---------------------------------------------------------------------------


def test_a_release_row_with_an_unreadable_time_is_marked_not_guessed() -> None:
    def bad_time(data: dict[str, Any]) -> None:
        for row in data["containers"]["cna"]["timeline"]:
            if row["value"].endswith("released"):
                row["time"] = "--"

    result = apache.parse(_bundle(replace={V5: _edited(V5, bad_time)}))
    adv = _advisory(result, "CVE-0000-0016")
    assert adv.fixed_versions == () and adv.needs_review
    assert "time が日付として読めない" in adv.review_reasons[0]


def test_uncertain_affected_marker_is_marked() -> None:
    def maybe(data: dict[str, Any]) -> None:
        version = data["affects"]["vendor"]["vendor_data"][0]["product"]["product_data"][0][
            "version"
        ]["version_data"][0]
        version["version_affected"] = "?="

    result = apache.parse(_bundle(replace={V4: _edited(V4, maybe)}))
    adv = _advisory(result, "CVE-0000-0007")
    assert adv.affected_versions == ("?= 2.4.47",)
    assert any("?=" in r for r in adv.review_reasons)


# ---------------------------------------------------------------------------
# listing and fetch
# ---------------------------------------------------------------------------


def test_truncated_listing_is_a_fetch_error() -> None:
    data = json.loads(_listing())
    data["truncated"] = True
    with pytest.raises(FetchError, match="truncated"):
        apache.parse(_bundle(listing=json.dumps(data).encode()))
    del data["truncated"]
    with pytest.raises(FetchError, match="truncated"):
        apache.parse(_bundle(listing=json.dumps(data).encode()))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d["tree"].append({"path": "README.md", "type": "blob"}), "unexpected entry"),
        (lambda d: d["tree"].append({"path": "sub", "type": "tree"}), "unexpected entry"),
        (lambda d: d["tree"].append(dict(d["tree"][0])), "duplicate file name"),
        (lambda d: d.update(tree=[]), "listing is empty"),
        (lambda d: d.pop("tree"), "no 'tree' array"),
    ],
)
def test_unexpected_listing_shape_raises(change: Any, message: str) -> None:
    data = json.loads(_listing())
    change(data)
    with pytest.raises(ParseError, match=message):
        apache.parse(_bundle(listing=json.dumps(data).encode()))


def test_listing_that_is_not_json_raises() -> None:
    with pytest.raises(ParseError, match="listing is not JSON"):
        apache.parse(_bundle(listing=b"Not Found"))


class _Client:
    def __init__(self, routes: Mapping[str, bytes]) -> None:
        self.routes = dict(routes)
        self.requests: list[tuple[str, dict[str, str]]] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.requests.append((url, dict(headers or {})))
        if url not in self.routes:
            raise FetchError(f"{url}: HTTP 404 Not Found")
        return HttpResponse(url=url, status=200, body=self.routes[url])


def _routes(listing: bytes | None = None) -> dict[str, bytes]:
    routes = {apache.LISTING_URL: listing or _listing()}
    routes.update({apache.RAW_URL.format(name=n): b for n, b in _files().items()})
    return routes


def test_fetch_makes_one_api_call_then_one_raw_call_per_listed_file() -> None:
    client = _Client(_routes())
    raw = apache.fetch(client, NOW)
    assert client.requests[0] == (
        apache.LISTING_URL,
        {"Accept": "application/vnd.github+json"},
    )
    assert len(client.requests) == 1 + 22
    assert [u for u, _h in client.requests[1:]] == [
        apache.RAW_URL.format(name=t["path"]) for t in json.loads(_listing())["tree"]
    ]
    assert all(u.startswith("https://raw.githubusercontent.com/") for u, _h in client.requests[1:])
    assert raw.product is Product.APACHE and raw.fetched_at == NOW
    assert len(raw.documents) == 23
    assert apache.parse(raw) == apache.parse(_bundle())


def test_fetch_refuses_a_truncated_listing_before_fetching_any_file() -> None:
    data = json.loads(_listing())
    data["truncated"] = True
    client = _Client(_routes(json.dumps(data).encode()))
    with pytest.raises(FetchError, match="truncated"):
        apache.fetch(client, NOW)
    assert len(client.requests) == 1


def test_fetch_failure_of_one_file_is_a_fetch_error() -> None:
    routes = _routes()
    del routes[apache.RAW_URL.format(name=V5)]
    with pytest.raises(FetchError, match="404"):
        apache.fetch(_Client(routes), NOW)


def test_fetch_failure_of_the_listing_is_a_fetch_error() -> None:
    with pytest.raises(FetchError, match="404"):
        apache.fetch(_Client({}), NOW)
