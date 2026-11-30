"""Node.js source: saved documents -> parsed result checked against a hand-made answer table.

``vuln_core_index.json`` is a saved copy of the MIT-licensed security database (see
``THIRD_PARTY_NOTICES.md``). The release schedule is a made-up document
(``tests/fixtures/synthetic/node/README.md``). The answer table was made by hand from the JSON,
not by running ``parse``. Nothing here touches the network.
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
from advisory_runbook.sources import node as node_source
from tests.replay_client import ReplayClient

FIXTURES = Path(__file__).parent / "fixtures" / "node"
SCHEDULE_DIR = Path(__file__).parent / "fixtures" / "synthetic" / "node"
NOW = datetime(2026, 11, 27, 1, 30, tzinfo=UTC)
BLOG = "https://nodejs.org/en/blog/vulnerability/october-2026-security-releases"


def _load(name: str) -> Any:
    folder = SCHEDULE_DIR if name == "schedule.json" else FIXTURES
    return json.loads((folder / name).read_text(encoding="utf-8"))


def _bundle(vuln: Any = None, schedule: Any = None) -> RawBundle:
    v = vuln if vuln is not None else _load("vuln_core_index.json")
    s = schedule if schedule is not None else _load("schedule.json")
    return RawBundle.of(
        Product.NODE,
        NOW,
        {
            "vuln_core": RawDocument(node_source.VULN_URL, json.dumps(v).encode()),
            "schedule": RawDocument(node_source.SCHEDULE_URL, json.dumps(s).encode()),
        },
    )


@pytest.fixture(scope="module")
def result() -> ProductSuccess:
    return node_source.parse(_bundle())


def _release(result: ProductSuccess, version: str) -> Release:
    return next(r for r in result.releases if r.version == version)


def _advisory(result: ProductSuccess, key: int) -> Any:
    return next(a for a in result.advisories if a.advisory_id == f"node-vuln-{key}")


# ---------------------------------------------------------------------------
# the answer table
# ---------------------------------------------------------------------------


def test_totals(result: ProductSuccess) -> None:
    assert result.product is Product.NODE
    assert result.fetched_at == NOW
    assert len(result.advisories) == 204  # keys "1".."204"
    assert len(result.series) == 7  # v0.8, v4, v22, v24, v25, v26, v27
    assert all(r.has_security_fix for r in result.releases)  # the DB lists only fixes
    assert all(r.released_on is None for r in result.releases)  # the DB gives no date


def test_october_2026_security_release(result: ProductSuccess) -> None:
    # entries 195-204 are the "october-2026-security-releases" block of the DB
    for version, n in (("22.23.4", 7), ("24.22.1", 8), ("26.12.1", 10)):
        r = _release(result, version)
        assert len(r.advisory_ids) == n
        assert r.evidence_urls == (BLOG,)
        assert r.series == version.split(".")[0]
        assert r.needs_review is False
    assert _release(result, "26.12.1").advisory_ids == tuple(
        sorted(f"node-vuln-{k}" for k in range(195, 205))
    )
    assert "node-vuln-199" not in _release(result, "24.22.1").advisory_ids  # 26.x only


def test_one_advisory_in_full(result: ProductSuccess) -> None:
    a = _advisory(result, 204)
    assert a.cve_ids == ("CVE-2026-111497",)
    assert a.severity is Severity.HIGH
    assert a.affected_versions == ("22.x", "24.x", "26.x")
    assert a.fixed_versions == ("22.23.4", "24.22.1", "26.12.1")
    assert a.evidence_urls == (BLOG,)
    assert a.needs_review is False
    assert a.evidence_text is not None
    assert a.evidence_text.startswith("Node.js Brotli decoder out-of-bounds write")
    assert "eight-byte internal buffer" in a.evidence_text  # from 'overview'
    assert "Affected environments" not in a.evidence_text  # ["all"]


def test_a_one_series_advisory(result: ProductSuccess) -> None:
    a = _advisory(result, 199)
    assert a.cve_ids == ("CVE-2026-106070",)
    assert a.severity is Severity.LOW
    assert a.affected_versions == ("26.x",)
    assert a.fixed_versions == ("26.12.1",)


def test_the_title_is_the_description_and_half_the_entries_have_none(
    result: ProductSuccess,
) -> None:
    assert _advisory(result, 204).title == (
        "Node.js Brotli decoder out-of-bounds write permits remote code execution"
    )
    assert _advisory(result, 1).title == "memory overread when parsing invalid NAPTR responses"
    assert _advisory(result, 13).title == "openssl 1.0.2h vulnerabilities"
    assert _advisory(result, 57).title is None  # no 'description' in the source
    assert sum(1 for a in result.advisories if a.title is not None) == 97
    assert sum(1 for a in result.advisories if a.title is None) == 107


def test_there_is_no_workaround_field_so_none_and_the_overview_is_kept(
    result: ProductSuccess,
) -> None:
    assert all(a.workaround is None for a in result.advisories)
    assert "eight-byte internal buffer" in (_advisory(result, 204).evidence_text or "")


def test_a_changed_title_changes_only_that_hash(result: ProductSuccess) -> None:
    def retitle(e: dict[str, Any]) -> None:
        e["description"] = e["description"] + " (retitled)"

    changed = node_source.parse(_broken_vuln(retitle))
    before = {a.advisory_id: a.content_hash() for a in result.advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == ["node-vuln-204"]


def test_old_forms_of_patched_and_vulnerable_are_cleaned(result: ProductSuccess) -> None:
    assert _advisory(result, 53).fixed_versions == ("10.9.0",)  # ">= 10.9.0"
    assert _advisory(result, 69).fixed_versions == (
        "12.19.1",
        "14.15.1",
        "15.2.1",
    )  # " ^12... 15.2.1"
    assert _advisory(result, 69).affected_versions == ("12.x", "14.x", "15.x")  # leading space


def test_an_entry_with_several_cves_and_a_cve_in_two_entries(result: ProductSuccess) -> None:
    assert _advisory(result, 7).cve_ids == (
        "CVE-2016-9840",
        "CVE-2016-9841",
        "CVE-2016-9842",
        "CVE-2016-9843",
    )
    # CVE-2024-27980 is in entries 141 and 150: two advisories, no clash
    assert _advisory(result, 141).cve_ids == ("CVE-2024-27980",)
    assert _advisory(result, 150).cve_ids == ("CVE-2024-27980",)


def test_entries_without_a_cve_are_kept_and_flagged(result: ProductSuccess) -> None:
    flagged = sorted(
        int(a.advisory_id.removeprefix("node-vuln-")) for a in result.advisories if a.needs_review
    )
    assert flagged == [2, 9, 11, 17, 20, 21, 25, 26, 29, 30, 33, 38, 39, 41]  # the 14 with cve []
    a = _advisory(result, 2)
    assert a.cve_ids == ()
    assert a.severity is Severity.UNKNOWN
    assert a.review_reasons == ("the entry has no CVE id (it may be assigned later)",)


def test_an_entry_without_ref_points_at_the_db(result: ProductSuccess) -> None:
    assert _advisory(result, 2).evidence_urls == (node_source.VULN_URL,)


def test_environments_other_than_all_are_written_into_the_text(result: ProductSuccess) -> None:
    assert _advisory(result, 80).evidence_text.endswith("Affected environments: win32")
    assert _advisory(result, 99).evidence_text.endswith("Affected environments: linux")
    assert _advisory(result, 181).evidence_text.endswith(
        "Affected environments: aix, darwin, freebsd, linux, openbsd, sunos, android"
    )


def test_series_support(result: ProductSuccess) -> None:
    by = {s.series: s for s in result.series}
    assert by["22"].starts_on == date(2024, 4, 24)
    assert by["22"].ends_on == date(2027, 4, 30)
    assert by["22"].days_until_end(date(2026, 11, 27)) == 154
    assert by["25"].ends_on == date(2026, 6, 1)
    assert by["25"].is_supported(date(2026, 11, 27)) is False
    assert by["27"].starts_on == date(2027, 4, 22)  # not released yet
    assert by["27"].is_supported(date(2026, 11, 27)) is False
    assert by["0.8"].ends_on == date(2014, 7, 31)
    supported = sorted(
        (s.series for s in result.series if s.is_supported(date(2026, 11, 27))), key=float
    )
    assert supported == ["22", "24", "26"]


def test_release_order_is_newest_version_first(result: ProductSuccess) -> None:
    keys = [tuple(int(p) for p in r.version.split(".")) for r in result.releases]
    assert keys == sorted(keys, reverse=True)
    assert result.releases[0].version == "26.12.1"


def test_parse_is_deterministic(result: ProductSuccess) -> None:
    again = node_source.parse(_bundle())
    assert again == result


def test_a_changed_severity_changes_only_that_hash(result: ProductSuccess) -> None:
    vuln = _load("vuln_core_index.json")
    vuln["204"]["severity"] = "critical"
    changed = node_source.parse(_bundle(vuln=vuln))
    before = {a.advisory_id: a.content_hash() for a in result.advisories}
    after = {a.advisory_id: a.content_hash() for a in changed.advisories}
    assert [k for k in before if before[k] != after[k]] == ["node-vuln-204"]


def test_a_cve_added_later_is_an_update_of_the_same_advisory(result: ProductSuccess) -> None:
    vuln = _load("vuln_core_index.json")
    vuln["2"]["cve"] = ["CVE-2017-1000381"]
    changed = node_source.parse(_bundle(vuln=vuln))
    new = _advisory(changed, 2)
    assert new.advisory_id == "node-vuln-2"  # same key as before
    assert new.needs_review is False
    assert new.content_hash() != _advisory(result, 2).content_hash()


# ---------------------------------------------------------------------------
# broken input: the product fails (ParseError), nothing is filled in
# ---------------------------------------------------------------------------


def _broken_vuln(mutate: Callable[[dict[str, Any]], None]) -> RawBundle:
    data = copy.deepcopy(_load("vuln_core_index.json"))
    mutate(data["204"])
    return _bundle(vuln=data)


def _broken_schedule(mutate: Callable[[dict[str, Any]], None]) -> RawBundle:
    data = copy.deepcopy(_load("schedule.json"))
    mutate(data)
    return _bundle(schedule=data)


BROKEN: dict[str, Callable[[], RawBundle]] = {
    "entry without cve": lambda: _broken_vuln(lambda e: e.pop("cve")),
    "entry with cve not a list": lambda: _broken_vuln(lambda e: e.update(cve="CVE-2026-111497")),
    "entry with a bad CVE id": lambda: _broken_vuln(lambda e: e.update(cve=["CVE-26-1"])),
    "entry without severity": lambda: _broken_vuln(lambda e: e.pop("severity")),
    "entry with an unknown severity": lambda: _broken_vuln(lambda e: e.update(severity="severe")),
    "entry without vulnerable": lambda: _broken_vuln(lambda e: e.pop("vulnerable")),
    "entry with empty vulnerable": lambda: _broken_vuln(lambda e: e.update(vulnerable=" || ")),
    "entry without patched": lambda: _broken_vuln(lambda e: e.pop("patched")),
    "entry without affectedEnvironments": lambda: _broken_vuln(
        lambda e: e.pop("affectedEnvironments")
    ),
    "entry that is not an object": lambda: _bundle(
        vuln={**_load("vuln_core_index.json"), "205": "oops"}
    ),
    "key that is not a number": lambda: _bundle(
        vuln={**_load("vuln_core_index.json"), "abc": _load("vuln_core_index.json")["204"]}
    ),
    "index that is a list": lambda: _bundle(vuln=[]),
    "index that is empty": lambda: _bundle(vuln={}),
    "series without end": lambda: _broken_schedule(lambda d: d["v22"].pop("end")),
    "series without start": lambda: _broken_schedule(lambda d: d["v22"].pop("start")),
    "series with a bad date": lambda: _broken_schedule(lambda d: d["v22"].update(end="2027/04/30")),
    "series key that is not vN": lambda: _broken_schedule(lambda d: d.update({"lts": d["v22"]})),
    "schedule that is empty": lambda: _bundle(schedule={}),
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_broken_input_fails_the_product(name: str) -> None:
    with pytest.raises(ParseError):
        node_source.parse(BROKEN[name]())


def test_invalid_json_fails_the_product() -> None:
    docs = dict(_bundle().documents)
    docs["vuln_core"] = RawDocument(node_source.VULN_URL, b"<html>rate limited</html>")
    with pytest.raises(ParseError, match="not valid JSON"):
        node_source.parse(RawBundle.of(Product.NODE, NOW, docs))


@pytest.mark.parametrize("missing", ["vuln_core", "schedule"])
def test_a_missing_document_fails_the_product(missing: str) -> None:
    docs = dict(_bundle().documents)
    del docs[missing]
    with pytest.raises(ParseError, match="missing"):
        node_source.parse(RawBundle.of(Product.NODE, NOW, docs))


def test_a_bundle_of_another_product_is_refused() -> None:
    with pytest.raises(ParseError):
        node_source.parse(RawBundle.of(Product.PHP, NOW, {}))


def test_a_patched_without_any_version_is_kept_and_flagged() -> None:
    bundle = _broken_vuln(lambda e: e.update(patched="not yet"))
    a = _advisory(node_source.parse(bundle), 204)
    assert a.fixed_versions == ()
    assert a.no_fix_stated is False  # Node's DB never says "no fix" outright
    assert a.needs_review is True
    assert "the fix is not stated" in a.review_reasons[0]


def test_an_entry_with_neither_description_nor_overview_is_kept_and_flagged() -> None:
    def strip_text(e: dict[str, Any]) -> None:
        e.pop("description", None)
        e.pop("overview", None)

    a = _advisory(node_source.parse(_broken_vuln(strip_text)), 204)
    assert a.evidence_text is None
    assert a.needs_review is True


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


def test_fetch_collects_both_documents_and_parse_accepts_them() -> None:
    client = ReplayClient()
    client.serve(
        lambda u: u == node_source.VULN_URL, (FIXTURES / "vuln_core_index.json").read_bytes()
    )
    client.serve(
        lambda u: u == node_source.SCHEDULE_URL, (SCHEDULE_DIR / "schedule.json").read_bytes()
    )
    bundle = node_source.fetch(client, NOW)
    assert set(bundle.documents) == {"vuln_core", "schedule"}
    assert bundle.fetched_at == NOW
    assert [u for u, _ in client.requests] == [node_source.VULN_URL, node_source.SCHEDULE_URL]
    assert all(h == {} for _, h in client.requests)  # no credentials, no special headers
    assert len(node_source.parse(bundle).advisories) == 204


def test_fetch_failure_is_a_fetch_error() -> None:
    client = ReplayClient()
    client.serve(
        lambda u: u == node_source.VULN_URL, (FIXTURES / "vuln_core_index.json").read_bytes()
    )
    with pytest.raises(FetchError):
        node_source.fetch(client, NOW)  # schedule.json is not served: 404
