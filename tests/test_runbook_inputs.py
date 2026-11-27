"""The folder the skill is handed: ``input.json`` and ``evidence/``, nothing else."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.models import Product, Severity
from advisory_runbook.runbook.inputs import (
    PROMPT,
    TEXT_SEPARATOR,
    UNKNOWN_VERSION,
    InputError,
    prepare_input,
)
from advisory_runbook.runbook.validate import Invalid, Valid, validate_for_input
from tests.factories import advisory
from tests.output_samples import cve_entry, document, dump
from tests.runbook_helpers import TEXT_A, TEXT_B, cve_event, listing, release_event

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"


def _read(folder: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((folder / "input.json").read_text(encoding="utf-8"))
    return data


def test_the_folder_holds_input_json_and_evidence_and_nothing_else(tmp_path: Path) -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B))
    prepare_input(event, tmp_path, "ja")
    assert listing(tmp_path) == [
        "evidence",
        f"evidence/{CVE_A}.txt",
        f"evidence/{CVE_B}.txt",
        "input.json",
    ]


def test_input_json_has_the_agreed_shape(tmp_path: Path) -> None:
    event = release_event(
        advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B), version="1.2.4"
    )
    prepare_input(event, tmp_path, "en")
    data = _read(tmp_path)
    assert list(data) == ["product", "version", "language", "cves"]
    assert data["product"] == "nginx"
    assert data["version"] == "1.2.4"
    assert data["language"] == "en"
    assert data["cves"] == [
        {
            "cve_id": CVE_A,
            "evidence_file": f"evidence/{CVE_A}.txt",
            "urls": ["https://example.invalid/advisory"],
        },
        {
            "cve_id": CVE_B,
            "evidence_file": f"evidence/{CVE_B}.txt",
            "urls": ["https://example.invalid/advisory"],
        },
    ]
    assert PROMPT == "/advisory-runbook:advisory-runbook input.json"


def test_severity_and_versions_are_not_handed_over(tmp_path: Path) -> None:
    adv = advisory(
        CVE_A,
        text=TEXT_A,
        severity=Severity.CRITICAL,
        affected=("5.5.5-5.5.6",),
        fixed=("1.2.4", "9.8.7"),
        title="A distinctive title",
        workaround="A distinctive workaround",
    )
    prepare_input(release_event(adv, version="1.2.4"), tmp_path, "ja")
    text = (tmp_path / "input.json").read_text(encoding="utf-8")
    data = _read(tmp_path)
    forbidden_keys = {"severity", "affected_versions", "fixed_versions", "title", "workaround"}
    assert forbidden_keys.isdisjoint(data)
    assert all(forbidden_keys.isdisjoint(entry) for entry in data["cves"])
    for value in ("critical", "5.5.5", "9.8.7", "distinctive"):
        assert value not in text
    # the rule files are not copied either
    assert not any("references" in p for p in listing(tmp_path))


@pytest.mark.parametrize(
    "text",
    [
        TEXT_A,
        "Line one\r\nLine two\r\n",  # CRLF is not translated
        "  leading and trailing spaces  ",
        "tab\tseparated\t\tand\n\n\nblank lines",
        "entities stay as they are: &lt;b&gt; &amp; — “quotes” 日本語",
        "no final newline",
    ],
)
def test_the_evidence_is_the_collected_text_character_for_character(
    tmp_path: Path, text: str
) -> None:
    prepare_input(release_event(advisory(CVE_A, text=text)), tmp_path, "ja")
    written = (tmp_path / f"evidence/{CVE_A}.txt").read_bytes()
    assert written == text.encode("utf-8")
    assert written.decode("utf-8") == text


def test_cves_are_listed_in_id_order_whatever_the_event_order(tmp_path: Path) -> None:
    event = release_event(advisory(CVE_B, text=TEXT_B), advisory(CVE_A, text=TEXT_A))
    prepare_input(event, tmp_path, "ja")
    assert [c["cve_id"] for c in _read(tmp_path)["cves"]] == [CVE_A, CVE_B]


def test_an_advisory_without_text_or_cve_id_is_not_handed_over_and_is_listed(
    tmp_path: Path,
) -> None:
    event = release_event(
        advisory(CVE_A, text=TEXT_A),
        advisory(CVE_B, text=None, reasons=("no text",)),
        advisory("GHSA-aaaa-bbbb-cccc", product=Product.NGINX, text=TEXT_B, reasons=("no CVE",)),
        advisory("node-vuln-1", text=None, reasons=("no text", "no CVE")),
    )
    prepared = prepare_input(event, tmp_path, "ja")
    assert [c["cve_id"] for c in _read(tmp_path)["cves"]] == [CVE_A]
    assert {s.advisory_id: s.reasons for s in prepared.skipped} == {
        CVE_B: ("no_text",),
        "GHSA-aaaa-bbbb-cccc": ("no_cve_id",),
        "node-vuln-1": ("no_text", "no_cve_id"),
    }
    assert prepared.has_cves
    assert listing(tmp_path) == ["evidence", f"evidence/{CVE_A}.txt", "input.json"]


def test_when_nothing_can_be_handed_over_the_folder_has_an_empty_cve_list(
    tmp_path: Path,
) -> None:
    event = release_event(advisory(CVE_A, text=None, reasons=("no text",)))
    prepared = prepare_input(event, tmp_path, "ja")
    assert not prepared.has_cves
    assert prepared.claude_in.urls == {}
    assert _read(tmp_path)["cves"] == []
    assert [s.advisory_id for s in prepared.skipped] == [CVE_A]


def test_the_urls_are_those_of_the_advisories_that_carry_the_cve(tmp_path: Path) -> None:
    first = advisory(CVE_A, text=TEXT_A)
    # another advisory of the same CVE with another URL
    second = first.model_copy(
        update={
            "advisory_id": "GHSA-aaaa-bbbb-cccc",
            "evidence_urls": ("https://example.invalid/second", "https://example.invalid/advisory"),
        }
    )
    other = advisory(CVE_B, text=TEXT_B).model_copy(
        update={"evidence_urls": ("https://example.invalid/other",)}
    )
    prepared = prepare_input(release_event(first, second, other), tmp_path, "ja")
    by_cve = {c["cve_id"]: c["urls"] for c in _read(tmp_path)["cves"]}
    assert by_cve[CVE_A] == ["https://example.invalid/advisory", "https://example.invalid/second"]
    assert by_cve[CVE_B] == ["https://example.invalid/other"]
    assert prepared.claude_in.urls == {
        CVE_A: ("https://example.invalid/advisory", "https://example.invalid/second"),
        CVE_B: ("https://example.invalid/other",),
    }
    assert not hasattr(prepared, "urls")  # no flat set of every URL is kept


def test_two_texts_of_one_cve_are_written_unchanged_one_after_the_other(tmp_path: Path) -> None:
    first = advisory(CVE_A, text=TEXT_A)
    second = first.model_copy(
        update={"advisory_id": "GHSA-aaaa-bbbb-cccc", "evidence_text": TEXT_B}
    )
    prepared = prepare_input(release_event(first, second), tmp_path, "ja")
    written = (tmp_path / f"evidence/{CVE_A}.txt").read_text(encoding="utf-8")
    assert written == TEXT_A + TEXT_SEPARATOR + TEXT_B

    def check(quote: str) -> object:
        doc = document(cve_entry(CVE_A, quote=quote))
        doc["cves"][0]["evidence_urls"] = [prepared.claude_in.urls[CVE_A][0]]
        return validate_for_input(prepared.claude_in, dump(doc))

    assert isinstance(check("The module crashes when the directive is on."), Valid)
    assert isinstance(check(TEXT_B), Valid)
    # a quote that runs across the separator is in no single text: refused
    crossing = check("Only the cache is affected. ---- A request with a long header")
    assert isinstance(crossing, Invalid)
    assert crossing.check == 3


def test_a_new_cve_has_the_releases_it_was_attached_to_as_its_version(tmp_path: Path) -> None:
    adv = advisory(CVE_A, text=TEXT_A)
    prepare_input(cve_event(adv, versions=("1.2.3", "1.2.4")), tmp_path, "ja")
    assert _read(tmp_path)["version"] == "1.2.3, 1.2.4"


def test_a_new_cve_without_a_known_release_says_unknown(tmp_path: Path) -> None:
    prepare_input(cve_event(advisory(CVE_A, text=TEXT_A), versions=()), tmp_path, "ja")
    assert _read(tmp_path)["version"] == UNKNOWN_VERSION


def test_a_folder_that_is_not_empty_is_refused_and_left_alone(tmp_path: Path) -> None:
    (tmp_path / "stray.txt").write_text("x", encoding="utf-8")
    event = release_event(advisory(CVE_A, text=TEXT_A))
    with pytest.raises(InputError, match="not empty"):
        prepare_input(event, tmp_path, "ja")
    assert listing(tmp_path) == ["stray.txt"]


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A))
    with pytest.raises(InputError, match="does not exist"):
        prepare_input(event, tmp_path / "nope", "ja")


def test_an_unknown_language_is_refused_not_replaced(tmp_path: Path) -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A))
    with pytest.raises(InputError, match="language"):
        prepare_input(event, tmp_path, "fr")
    assert listing(tmp_path) == []


def test_the_same_event_gives_the_same_folder(tmp_path: Path) -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_B))
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    prepare_input(event, one, "ja")
    prepare_input(event, two, "ja")
    assert listing(one) == listing(two)
    for name in listing(one):
        if (one / name).is_file():
            assert (one / name).read_bytes() == (two / name).read_bytes()
