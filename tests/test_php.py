"""PHP source: saved real documents -> parsed result checked against a hand-made answer table.

The answer table below was made from the raw JSON by hand-written counting (see the
report), not by running ``parse``. Nothing here touches the network.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.errors import FetchError, ParseError
from advisory_runbook.models import Product, ProductSuccess, Release, Severity
from advisory_runbook.sources import RawBundle, RawDocument
from advisory_runbook.sources import php as php_source
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures" / "php"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _bundle(
    branches: Any = None,
    releases: Any = None,
    ghsa_pages: list[Any] | None = None,
) -> RawBundle:
    docs = {
        "branches": branches if branches is not None else _load("php_branches.json"),
        "releases_8": releases if releases is not None else _load("php_releases_v8_all.json"),
    }
    pages = ghsa_pages if ghsa_pages is not None else [_load("ghsa_php_src_p1.json")]
    out = {
        name: RawDocument(url=f"https://example.invalid/{name}", body=json.dumps(v).encode())
        for name, v in docs.items()
    }
    for i, page in enumerate(pages, start=1):
        out[f"ghsa_p{i}"] = RawDocument(
            url=f"https://example.invalid/ghsa/{i}", body=json.dumps(page).encode()
        )
    return RawBundle.of(Product.PHP, NOW, out)


@pytest.fixture(scope="module")
def result() -> ProductSuccess:
    return php_source.parse(_bundle())


def _release(result: ProductSuccess, version: str) -> Release:
    return next(r for r in result.releases if r.version == version)


# ---------------------------------------------------------------------------
# the answer table
# ---------------------------------------------------------------------------


def test_totals(result: ProductSuccess) -> None:
    assert result.product is Product.PHP
    assert result.fetched_at == NOW
    assert len(result.releases) == 179
    assert len(result.advisories) == 83
    assert len(result.series) == 25
    # 76 releases tagged "security" + 2 that only a GHSA names (8.4.25, 8.5.10)
    assert sum(r.has_security_fix for r in result.releases) == 78


@pytest.mark.parametrize(
    ("version", "date_", "n_advisories"),
    [
        ("8.5.13", date(2026, 11, 19), 17),
        ("8.4.28", date(2026, 11, 19), 14),
        ("8.3.37", date(2026, 11, 19), 13),
        ("8.2.36", date(2026, 11, 19), 12),
    ],
)
def test_security_releases_of_2026_11_19(
    result: ProductSuccess, version: str, date_: date, n_advisories: int
) -> None:
    r = _release(result, version)
    assert r.has_security_fix is True
    assert r.released_on == date_
    assert len(r.advisory_ids) == n_advisories
    assert r.advisory_ids == tuple(sorted(r.advisory_ids))
    assert r.needs_review is False
    assert r.series == version.rsplit(".", 1)[0]
    assert all(c.startswith("CVE-") for c in r.cve_ids)


@pytest.mark.parametrize(
    ("version", "date_"),
    [
        ("8.6.0", date(2026, 11, 19)),  # first release of a new series: tags []
        ("8.5.7", date(2026, 6, 4)),  # tags []
        ("8.4.22", date(2026, 6, 4)),
        ("8.4.11", date(2025, 7, 3)),  # tags [""]: a bug-fix release, no GHSA names it
    ],
)
def test_releases_without_security_fix_carry_nothing(
    result: ProductSuccess, version: str, date_: date
) -> None:
    r = _release(result, version)
    assert r.has_security_fix is False
    assert r.advisory_ids == ()
    assert r.cve_ids == ()
    assert r.needs_review is False


def test_ghsa_names_a_release_that_php_net_does_not_tag(result: ProductSuccess) -> None:
    for version in ("8.4.25", "8.5.10"):
        r = _release(result, version)
        assert r.has_security_fix is True
        assert r.advisory_ids == ("GHSA-ch8v-r6jh-4vvr",)
        assert r.cve_ids == ()
        assert r.needs_review is True
        assert "does not tag it security" in r.review_reasons[0]
        assert r.released_on == date(2026, 8, 27)


@pytest.mark.parametrize("version", ["8.4.1", "8.1.22", "8.2.9", "8.0.10"])
def test_tagged_security_but_no_ghsa_is_kept_and_flagged(
    result: ProductSuccess, version: str
) -> None:
    r = _release(result, version)
    assert r.has_security_fix is True
    assert r.advisory_ids == ()
    assert r.needs_review is True
    assert "no php-src GHSA names it" in r.review_reasons[0]


def test_one_advisory_in_full(result: ProductSuccess) -> None:
    a = next(x for x in result.advisories if x.advisory_id == "GHSA-qc49-hpvq-g2w6")
    assert a.cve_ids == ("CVE-2026-129289",)
    assert a.severity is Severity.CRITICAL
    assert set(a.fixed_versions) == {"8.2.36", "8.3.37", "8.4.28", "8.5.13"}
    assert set(a.affected_versions) == {
        "< 8.2.36",
        ">= 8.3.0, < 8.3.37",
        ">= 8.4.0, < 8.4.28",
        ">= 8.5.0, < 8.5.13",
    }
    assert a.evidence_urls == (
        "https://github.com/php/php-src/security/advisories/GHSA-qc49-hpvq-g2w6",
    )
    assert a.needs_review is False
    assert a.evidence_text is not None
    assert "\r" not in a.evidence_text
    assert "Summary" in a.evidence_text


def test_the_title_is_the_ghsa_summary(result: ProductSuccess) -> None:
    by_id = {a.advisory_id: a for a in result.advisories}
    assert by_id["GHSA-qc49-hpvq-g2w6"].title == (
        "(see GHSA-qc49-hpvq-g2w6 at https://github.com/php/php-src/security/advisories/GHSA-qc49-hpvq-g2w6)"
    )
    assert by_id["GHSA-w8hw-w9fx-j79w"].title == "RCE via OOM corruption"
    # the source's summary has a trailing space; only that is stripped
    assert by_id["GHSA-h35g-vwh6-m678"].title == (
        "[(see GHSA-h35g-vwh6-m678 at https://github.com/php/php-src/security/advisories/GHSA-h35g-vwh6-m678)"
    )
    assert by_id["GHSA-865w-9rf3-2wh5"].title == "[(see GHSA-865w-9rf3-2wh5 at https://github.com/php/php-src/security/advisories/GHSA-865w-9rf3-2wh5)"
    assert all(a.title for a in result.advisories)  # all 83 have a summary


def test_there_is_no_workaround_field_so_none_and_the_text_is_kept(
    result: ProductSuccess,
) -> None:
    assert all(a.workaround is None for a in result.advisories)
    a = next(x for x in result.advisories if x.advisory_id == "GHSA-5j3f-64r7-f564")
    assert a.evidence_text is not None
    assert "cgi.fix_pathinfo=0" in a.evidence_text  # the maintainers' own workaround words


def test_a_missing_summary_leaves_no_title_and_is_flagged() -> None:
    page = _load("ghsa_php_src_p1.json")
    page[0]["summary"] = None
    got = next(
        x
        for x in php_source.parse(_bundle(ghsa_pages=[page])).advisories
        if x.advisory_id == page[0]["ghsa_id"]
    )
    assert got.title is None
    assert got.needs_review is True
    assert "the GHSA has no summary (title)" in got.review_reasons


def test_a_changed_title_changes_the_hash_of_that_advisory_only(result: ProductSuccess) -> None:
    page = _load("ghsa_php_src_p1.json")
    page[0]["summary"] = page[0]["summary"] + " (retitled)"
    changed = php_source.parse(_bundle(ghsa_pages=[page]))
    before = {a.advisory_id: a.content_hash() for a in result.advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == [page[0]["ghsa_id"]]


def test_every_advisory_text_has_no_carriage_return(result: ProductSuccess) -> None:
    assert all("\r" not in (a.evidence_text or "") for a in result.advisories)
    assert all(a.evidence_text for a in result.advisories)  # all 83 have a description


@pytest.mark.parametrize(
    ("ghsa", "fixed"),
    [
        ("GHSA-9fcc-425m-g385", ("8.1.29", "8.2.20", "8.3.8")),  # comma separated
        ("GHSA-w8qr-v226-r27w", ("8.1.29", "8.2.20", "8.3.8")),  # trailing dot "8.3.8."
        ("GHSA-h746-cjrr-wfmr", ("8.1.28", "8.2.18", "8.3.6")),  # " 8.1.28": leading space
        ("GHSA-ch8v-r6jh-4vvr", ("8.2.34", "8.3.35", "8.4.25", "8.5.10")),
    ],
)
def test_patched_versions_are_cleaned(
    result: ProductSuccess, ghsa: str, fixed: tuple[str, ...]
) -> None:
    a = next(x for x in result.advisories if x.advisory_id == ghsa)
    assert tuple(sorted(a.fixed_versions)) == fixed


def test_the_word_none_in_patched_versions_is_no_fix_not_a_version(
    result: ProductSuccess,
) -> None:
    a = next(x for x in result.advisories if x.advisory_id == "GHSA-mmf9-xm3v-hg2x")
    assert tuple(sorted(a.fixed_versions)) == ("8.2.36", "8.3.37", "8.4.28", "8.5.13")
    assert a.needs_review is False  # the 8.1 row has no fix; the others do
    assert ">= 8.1.32, <= 8.1.34" in a.affected_versions


def test_advisories_that_need_review_and_why(result: ProductSuccess) -> None:
    flagged = {a.advisory_id: a.review_reasons for a in result.advisories if a.needs_review}
    no_cve = {
        "GHSA-ch8v-r6jh-4vvr",
        "GHSA-www2-q4fc-65wf",
        "GHSA-wg4p-4hqh-c3g9",
        "GHSA-4w77-75f9-2c8w",
    }
    assert set(flagged) == no_cve | {"GHSA-hh26-4ppw-5864"}
    for ghsa in no_cve:
        assert flagged[ghsa] == ("the GHSA has no CVE id yet (it may be assigned later)",)
    hh26 = next(x for x in result.advisories if x.advisory_id == "GHSA-hh26-4ppw-5864")
    assert hh26.no_fix_stated is False  # empty string: unreadable, not "None"
    assert len(flagged["GHSA-hh26-4ppw-5864"]) == 2
    assert "the fix is not stated" in flagged["GHSA-hh26-4ppw-5864"][0]
    assert "no patched version could be read" in flagged["GHSA-hh26-4ppw-5864"][1]


def test_series_support(result: ProductSuccess) -> None:
    by = {s.series: s for s in result.series}
    assert by["8.2"].starts_on == date(2022, 12, 8)
    assert by["8.2"].ends_on == date(2026, 12, 31)
    assert by["8.2"].days_until_end(date(2026, 11, 27)) == 34
    assert by["8.1"].ends_on == date(2025, 12, 31)
    assert by["8.1"].is_supported(date(2026, 11, 27)) is False
    assert by["8.6"].ends_on == date(2030, 12, 31)
    assert by["3.0"].starts_on is None  # php.net gives no initial release for 3.0
    assert by["3.0"].ends_on == date(2000, 10, 20)
    supported = sorted(s.series for s in result.series if s.is_supported(date(2026, 11, 27)))
    assert supported == ["8.2", "8.3", "8.4", "8.5", "8.6"]


def test_release_order_is_newest_version_first(result: ProductSuccess) -> None:
    assert result.releases[0].version == "8.6.0"
    keys = [tuple(int(p) for p in r.version.split(".")) for r in result.releases]
    assert keys == sorted(keys, reverse=True)


def test_parse_is_deterministic_and_hash_is_stable(result: ProductSuccess) -> None:
    again = php_source.parse(_bundle())
    assert again == result
    assert [a.content_hash() for a in again.advisories] == [
        a.content_hash() for a in result.advisories
    ]


# ---------------------------------------------------------------------------
# a change in the source shows up in the content hash (the update signal)
# ---------------------------------------------------------------------------


def test_a_changed_severity_changes_the_hash_of_that_advisory_only(
    result: ProductSuccess,
) -> None:
    pages = [_load("ghsa_php_src_p1.json")]
    target = next(g for g in pages[0] if g["ghsa_id"] == "GHSA-qc49-hpvq-g2w6")
    target["severity"] = "high"
    changed = php_source.parse(_bundle(ghsa_pages=pages))
    before = {a.advisory_id: a.content_hash() for a in result.advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == ["GHSA-qc49-hpvq-g2w6"]


def test_a_cve_added_later_changes_the_hash(result: ProductSuccess) -> None:
    pages = [_load("ghsa_php_src_p1.json")]
    target = next(g for g in pages[0] if g["ghsa_id"] == "GHSA-www2-q4fc-65wf")
    assert target["cve_id"] is None
    target["cve_id"] = "CVE-2026-999999"
    changed = php_source.parse(_bundle(ghsa_pages=pages))
    old = next(a for a in result.advisories if a.advisory_id == "GHSA-www2-q4fc-65wf")
    new = next(a for a in changed.advisories if a.advisory_id == "GHSA-www2-q4fc-65wf")
    assert new.cve_ids == ("CVE-2026-999999",)
    assert new.needs_review is False
    assert new.content_hash() != old.content_hash()


# ---------------------------------------------------------------------------
# broken input: the product fails (ParseError), nothing is filled in
# ---------------------------------------------------------------------------


def _broken_releases(mutate: Callable[[dict[str, Any]], None]) -> RawBundle:
    data = copy.deepcopy(_load("php_releases_v8_all.json"))
    mutate(data)
    return _bundle(releases=data)


def _broken_ghsa(mutate: Callable[[dict[str, Any]], None]) -> RawBundle:
    page = copy.deepcopy(_load("ghsa_php_src_p1.json"))
    mutate(next(g for g in page if g["ghsa_id"] == "GHSA-qc49-hpvq-g2w6"))
    return _bundle(ghsa_pages=[page])


def _broken_branches(mutate: Callable[[dict[str, Any]], None]) -> RawBundle:
    data = copy.deepcopy(_load("php_branches.json"))
    mutate(next(b for b in data if b["branch"] == "8.4"))
    return _bundle(branches=data)


def _drop_ranges(g: dict[str, Any]) -> None:
    for v in g["vulnerabilities"]:
        v["vulnerable_version_range"] = None


BROKEN: dict[str, Callable[[], RawBundle]] = {
    "release without tags": lambda: _broken_releases(lambda d: d["8.4.28"].pop("tags")),
    "release with tags not a list": lambda: _broken_releases(
        lambda d: d["8.4.28"].update(tags="security")
    ),
    "release without date": lambda: _broken_releases(lambda d: d["8.4.28"].pop("date")),
    "release with a bad date": lambda: _broken_releases(
        lambda d: d["8.4.28"].update(date="2026-11-19")
    ),
    "release key that is not N.N.N": lambda: _broken_releases(
        lambda d: d.update({"8.5.0RC1": d["8.5.0"]})
    ),
    "php.net error object": lambda: _bundle(releases={"error": "Unknown version"}),
    "GHSA without severity": lambda: _broken_ghsa(lambda g: g.pop("severity")),
    "GHSA with an unknown severity": lambda: _broken_ghsa(lambda g: g.update(severity="severe")),
    "GHSA without html_url": lambda: _broken_ghsa(lambda g: g.pop("html_url")),
    "GHSA without vulnerabilities": lambda: _broken_ghsa(lambda g: g.pop("vulnerabilities")),
    "GHSA with no version range": lambda: _broken_ghsa(_drop_ranges),
    "GHSA without ghsa_id": lambda: _broken_ghsa(lambda g: g.pop("ghsa_id")),
    "GHSA page that is not a list": lambda: _bundle(ghsa_pages=[{"message": "Bad credentials"}]),
    "GHSA listed twice (two pages overlap)": lambda: _bundle(
        ghsa_pages=[_load("ghsa_php_src_p1.json"), _load("ghsa_php_src_p1.json")[:1]]
    ),
    "branch without security_support_end": lambda: _broken_branches(
        lambda b: b.pop("security_support_end")
    ),
    "branch with a bad end date": lambda: _broken_branches(
        lambda b: b.update(security_support_end="soon")
    ),
    "branches that is not a list": lambda: _bundle(branches={"branch": "8.4"}),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_broken_input_fails_the_product(name: str) -> None:
    with pytest.raises(ParseError):
        php_source.parse(BROKEN[name]())


def test_invalid_json_fails_the_product() -> None:
    good = _bundle()
    docs = dict(good.documents)
    docs["ghsa_p1"] = RawDocument(url="https://example.invalid/ghsa/1", body=b"<html>oops")
    with pytest.raises(ParseError, match="not valid JSON"):
        php_source.parse(RawBundle.of(Product.PHP, NOW, docs))


@pytest.mark.parametrize("missing", ["branches", "releases_8", "ghsa_p1"])
def test_a_missing_document_fails_the_product(missing: str) -> None:
    docs = dict(_bundle().documents)
    del docs[missing]
    with pytest.raises(ParseError, match="missing"):
        php_source.parse(RawBundle.of(Product.PHP, NOW, docs))


def test_a_bundle_of_another_product_is_refused() -> None:
    with pytest.raises(ParseError):
        php_source.parse(RawBundle.of(Product.NODE, NOW, {}))


def test_a_patched_entry_that_is_not_a_version_is_kept_and_flagged() -> None:
    bundle = _broken_ghsa(
        lambda g: g["vulnerabilities"][0].update(patched_versions="8.2.36, upcoming")
    )
    a = next(
        x for x in php_source.parse(bundle).advisories if x.advisory_id == "GHSA-qc49-hpvq-g2w6"
    )
    assert a.needs_review is True
    assert any("could not be read as a version: 'upcoming'" in r for r in a.review_reasons)


def test_a_source_that_states_there_is_no_fix_is_not_a_reading_failure() -> None:
    def all_none(g: dict[str, Any]) -> None:
        for v in g["vulnerabilities"]:
            v["patched_versions"] = "None"

    a = next(
        x
        for x in php_source.parse(_broken_ghsa(all_none)).advisories
        if x.advisory_id == "GHSA-qc49-hpvq-g2w6"
    )
    assert a.fixed_versions == ()
    assert a.no_fix_stated is True
    assert a.needs_review is False  # the source says "None": a stated fact, kept as-is
    assert len(a.affected_versions) == 4


def test_a_fix_that_is_not_stated_is_told_apart_from_none_and_flagged() -> None:
    for blank in ("", "  ", None):

        def one_blank(g: dict[str, Any], blank: str | None = blank) -> None:
            g["vulnerabilities"][0]["patched_versions"] = blank

        a = next(
            x
            for x in php_source.parse(_broken_ghsa(one_blank)).advisories
            if x.advisory_id == "GHSA-qc49-hpvq-g2w6"
        )
        assert a.needs_review is True
        assert any("the fix is not stated" in r and "'< 8.2.36'" in r for r in a.review_reasons)
        assert a.fixed_versions == ("8.3.37", "8.4.28", "8.5.13")
        assert a.no_fix_stated is False


def test_a_patched_version_missing_from_the_release_list_is_flagged() -> None:
    bundle = _broken_ghsa(lambda g: g["vulnerabilities"][0].update(patched_versions="8.2.99"))
    a = next(
        x for x in php_source.parse(bundle).advisories if x.advisory_id == "GHSA-qc49-hpvq-g2w6"
    )
    assert a.needs_review is True
    assert any("8.2.99 is not in the php.net release list" in r for r in a.review_reasons)


# ---------------------------------------------------------------------------
# fetch (a client that replays the saved documents)
# ---------------------------------------------------------------------------


def _is(url: str) -> Callable[[str], bool]:
    return lambda u: u == url


def _client(*, ghsa_pages: int = 1) -> ReplayClient:
    c = ReplayClient()
    c.serve(lambda u: "branches.php" in u, (FIXTURES / "php_branches.json").read_bytes())
    c.serve(
        lambda u: "releases/index.php" in u, (FIXTURES / "php_releases_v8_all.json").read_bytes()
    )
    body = (FIXTURES / "ghsa_php_src_p1.json").read_bytes()
    base = "https://api.github.com/repositories/1/security-advisories"
    for n in range(1, ghsa_pages + 1):
        link = f'<{base}?page={n + 1}>; rel="next", <{base}?page=9>; rel="last"'
        headers = {"link": link} if n < ghsa_pages else {}
        url = php_source.GHSA_URL if n == 1 else f"{base}?page={n}"
        c.serve(_is(url), body if n == 1 else b"[]", headers)
    return c


def test_fetch_collects_every_document_and_parse_accepts_it() -> None:
    client = _client()
    bundle = php_source.fetch(client, NOW)
    assert set(bundle.documents) == {"branches", "releases_8", "ghsa_p1"}
    assert bundle.product is Product.PHP
    assert bundle.fetched_at == NOW
    assert len(php_source.parse(bundle).releases) == 179


def test_fetch_adds_a_cache_buster_to_php_net_but_not_to_github() -> None:
    client = _client()
    php_source.fetch(client, NOW)
    epoch = int(NOW.timestamp())
    urls = [u for u, _ in client.requests]
    assert f"https://www.php.net/releases/branches.php?_={epoch}" in urls
    assert f"https://www.php.net/releases/index.php?json&version=8&max=-1&_={epoch}" in urls
    assert php_source.GHSA_URL in urls


def test_fetch_follows_the_link_header_for_more_ghsa_pages() -> None:
    client = _client(ghsa_pages=3)
    bundle = php_source.fetch(client, NOW)
    assert {"ghsa_p1", "ghsa_p2", "ghsa_p3"} <= set(bundle.documents)
    github = [u for u, _ in client.requests if u.startswith("https://api.github.com/")]
    assert len(github) == 3


def test_fetch_sends_github_headers_and_a_token_only_when_given() -> None:
    plain = _client()
    php_source.fetch(plain, NOW)
    github = [h for u, h in plain.requests if u.startswith("https://api.github.com/")]
    assert github[0]["Accept"] == "application/vnd.github+json"
    assert "Authorization" not in github[0]
    assert all("Authorization" not in h for u, h in plain.requests if "php.net" in u)

    with_token = _client()
    php_source.fetch(with_token, NOW, github_token="TEST-TOKEN-VALUE")
    sent = {u: h for u, h in with_token.requests}
    assert sent[php_source.GHSA_URL]["Authorization"] == "Bearer TEST-TOKEN-VALUE"
    assert all("Authorization" not in h for u, h in with_token.requests if "php.net" in u)


def test_fetch_refuses_a_next_page_on_another_host() -> None:
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, (FIXTURES / "php_branches.json").read_bytes())
    client.serve(
        lambda u: "releases/index.php" in u, (FIXTURES / "php_releases_v8_all.json").read_bytes()
    )
    client.serve(
        lambda u: u.startswith("https://api.github.com/"),
        b"[]",
        {"link": '<https://evil.example/next>; rel="next"'},
    )
    with pytest.raises(FetchError, match=r"not on api\.github\.com"):
        php_source.fetch(client, NOW)


def test_fetch_stops_after_too_many_ghsa_pages() -> None:
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, (FIXTURES / "php_branches.json").read_bytes())
    client.serve(
        lambda u: "releases/index.php" in u, (FIXTURES / "php_releases_v8_all.json").read_bytes()
    )
    client.serve(
        lambda u: u.startswith("https://api.github.com/"),
        b"[]",
        {"link": '<https://api.github.com/next>; rel="next"'},
    )
    with pytest.raises(FetchError, match="more than"):
        php_source.fetch(client, NOW)


def test_fetch_failure_of_one_document_is_a_fetch_error() -> None:
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, (FIXTURES / "php_branches.json").read_bytes())
    with pytest.raises(FetchError):
        php_source.fetch(client, NOW)  # releases and GHSA are not served: 404


def test_fetch_asks_only_for_majors_that_are_still_supported() -> None:
    branches = _load("php_branches.json")
    for b in branches:
        if b["branch"].startswith("8."):
            b["security_support_end"] = "2026-01-01T00:00:00+00:00"
    branches.append(
        {
            "branch": "9.0",
            "latest": "9.0.1",
            "state": "stable",
            "initial_release": "2026-11-01T00:00:00+00:00",
            "active_support_end": "2028-12-31T00:00:00+00:00",
            "security_support_end": "2030-12-31T00:00:00+00:00",
        }
    )
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, json.dumps(branches).encode())
    client.serve(lambda u: "releases/index.php" in u, b"{}")
    client.serve(lambda u: u.startswith("https://api.github.com/"), b"[]")
    bundle = php_source.fetch(client, NOW)
    assert "releases_9" in bundle.documents
    assert "releases_8" not in bundle.documents


def test_fetch_fails_when_no_branch_is_supported() -> None:
    branches = _load("php_branches.json")
    for b in branches:
        b["security_support_end"] = "2020-01-01T00:00:00+00:00"
    client = ReplayClient()
    client.serve(lambda u: "branches.php" in u, json.dumps(branches).encode())
    with pytest.raises(ParseError, match="no branch"):
        php_source.fetch(client, NOW)
