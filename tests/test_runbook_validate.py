"""The checks on the skill's output (1-6), with the input a real run would hand over."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease, SeriesStatus
from advisory_runbook.models import Product, Severity
from advisory_runbook.runbook.rules import load_rules
from advisory_runbook.runbook.validate import (
    ClaudeInput,
    Invalid,
    SkippedAdvisory,
    Valid,
    ValidationResult,
    claude_input,
    normalize_text,
    validate_for_input,
    validate_output,
)
from tests.factories import advisory, release
from tests.output_samples import URL, cve_entry, document, dump

CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"
TEXT_A = "The module crashes when the directive is on.\nOnly the cache is affected."
TEXT_B = "A request with a long header can read memory."
SERIES = SeriesStatus(
    series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
)


def release_event(*advisories: Any) -> NewRelease:
    return NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=advisories),
        advisories=advisories,
        series=SERIES,
    )


def two_cve_event() -> NewRelease:
    return release_event(
        advisory(CVE_A, text=TEXT_A),
        advisory(CVE_B, text=TEXT_B),
    )


def entry(cve_id: str, quote: str) -> dict[str, Any]:
    return cve_entry(cve_id, quote=quote)


def good_document() -> dict[str, Any]:
    return document(
        entry(CVE_A, "The module crashes when the directive is on."), entry(CVE_B, TEXT_B)
    )


def run(doc: dict[str, Any] | str, event: NewRelease | NewCve | None = None) -> ValidationResult:
    raw = doc if isinstance(doc, str) else dump(doc)
    return validate_output(event or two_cve_event(), raw)


def failed(result: ValidationResult) -> Invalid:
    assert isinstance(result, Invalid), result
    return result


def checks(result: ValidationResult) -> list[int]:
    return [f.check for f in failed(result).failures]


# ---------------------------------------------------------------------------
# what passes
# ---------------------------------------------------------------------------


def test_a_good_output_passes() -> None:
    result = run(good_document())
    assert isinstance(result, Valid)
    assert [c.cve_id for c in result.output.cves] == [CVE_A, CVE_B]


def test_the_order_of_the_cves_does_not_matter() -> None:
    doc = good_document()
    doc["cves"].reverse()
    assert isinstance(run(doc), Valid)


def test_a_quote_that_differs_only_in_whitespace_passes() -> None:
    # the official text has a newline between the two sentences
    quote = "when   the directive\tis on.   Only\n\nthe cache"
    doc = document(entry(CVE_A, quote), entry(CVE_B, TEXT_B))
    assert isinstance(run(doc), Valid)


def test_a_quote_may_span_the_line_break_of_the_official_text() -> None:
    doc = document(
        entry(CVE_A, "directive is on. Only the cache is affected."), entry(CVE_B, TEXT_B)
    )
    assert isinstance(run(doc), Valid)


def test_a_subset_of_a_cves_own_urls_passes() -> None:
    doc = good_document()
    for e in doc["cves"]:
        e["evidence_urls"] = [URL]
    assert isinstance(validate_output(two_cve_event(), dump(doc)), Valid)


def test_needs_review_true_with_a_reason_passes_without_conditions() -> None:
    doc = good_document()
    doc["cves"][1].update(
        conditions=[],
        needs_review=True,
        review_reason="No condition stated.",
        criteria=[
            {"condition": "Cannot tell.", "verdict": "needs_review", "condition_numbers": []}
        ],
    )
    assert isinstance(run(doc), Valid)


def test_a_needs_review_criterion_may_name_no_condition_or_an_existing_one() -> None:
    doc = good_document()
    doc["cves"][0]["criteria"] = [
        {"condition": "Unclear.", "verdict": "needs_review", "condition_numbers": []},
        {"condition": "Unclear too.", "verdict": "needs_review", "condition_numbers": [1]},
    ]
    assert isinstance(run(doc), Valid)


def test_a_criterion_may_name_several_conditions() -> None:
    doc = good_document()
    second = {"quote": "crashes when the directive", "summary": "Another part."}
    doc["cves"][0]["conditions"].append(second)
    doc["cves"][0]["criteria"] = [
        {"condition": "Both hold.", "verdict": "applicable", "condition_numbers": [1, 2]},
        {
            "condition": "The second does not.",
            "verdict": "not_applicable",
            "condition_numbers": [2],
        },
    ]
    assert isinstance(run(doc), Valid)


def test_a_command_the_rule_files_do_not_list_does_not_fail_but_is_marked(tmp_path: Path) -> None:
    rules = load_rules(Path(__file__).parent / "fixtures" / "rules_ok")
    doc = good_document()
    doc["cves"][0]["commands"] = [
        {"command": "nginx -v", "purpose": "listed", "where": "runtime"},
        {"command": "nginx -T | grep fastcgi", "purpose": "not listed", "where": "runtime"},
        {"command": "nginx -v; id", "purpose": "starts like a listed one", "where": "runtime"},
    ]
    result = run(doc)
    assert isinstance(result, Valid)
    given = [c.command for c in result.output.cves[0].commands]
    assert rules.unverified(Product.NGINX, given) == ("nginx -T | grep fastcgi", "nginx -v; id")


# ---------------------------------------------------------------------------
# check 1: the shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[]",
        '{"cves": []',  # cut off
        "```json\n" + json.dumps({"cves": []}) + "\n```",  # wrapped in a fence
        'Here you go: {"cves": []}',
        '{"cves": [{}]}',
    ],
)
def test_text_that_is_not_the_document_fails_check_1(raw: str) -> None:
    result = run(raw)
    assert checks(result) == [1]
    assert "\n" not in failed(result).reason


def test_a_missing_field_fails_check_1_and_names_it() -> None:
    doc = good_document()
    del doc["cves"][0]["evidence_urls"]
    result = failed(run(doc))
    assert result.check == 1
    assert "cves.0.evidence_urls" in result.reason


def test_an_unknown_field_fails_check_1() -> None:
    doc = good_document()
    doc["cves"][0]["priority"] = "high"
    result = failed(run(doc))
    assert checks(result) == [1]
    assert "cves.0.priority" in result.reason


def test_a_wrong_verdict_fails_check_1() -> None:
    doc = good_document()
    doc["cves"][0]["criteria"][0]["verdict"] = "urgent"
    assert checks(run(doc)) == [1]


def test_nothing_else_is_checked_when_the_shape_fails() -> None:
    doc = document(entry(CVE_A, "made up"))  # also a missing CVE, a bad quote
    del doc["cves"][0]["commands"]
    assert checks(run(doc)) == [1]


# ---------------------------------------------------------------------------
# check 2: the CVEs
# ---------------------------------------------------------------------------


def test_a_missing_cve_fails_check_2() -> None:
    doc = document(entry(CVE_A, "The module crashes"))
    result = failed(run(doc))
    assert checks(result) == [2]
    assert CVE_B in result.reason
    assert "missing" in result.reason


def test_a_cve_not_in_the_input_fails_check_2() -> None:
    doc = good_document()
    doc["cves"].append(entry("CVE-2026-999999", "The module crashes"))
    result = failed(run(doc))
    assert checks(result) == [2]
    assert "CVE-2026-999999" in result.reason
    assert "not in the input" in result.reason


def test_a_cve_given_twice_fails_check_2() -> None:
    doc = good_document()
    doc["cves"].append(entry(CVE_A, "The module crashes"))
    result = failed(run(doc))
    assert checks(result) == [2]
    assert "more than once" in result.reason


def test_an_empty_document_fails_check_2_when_a_cve_was_handed_in() -> None:
    assert checks(run({"cves": []})) == [2]


def test_an_empty_document_is_right_when_nothing_was_handed_in() -> None:
    event = release_event(advisory(CVE_A, text=None, reasons=("no text",)))
    assert isinstance(run({"cves": []}, event), Valid)
    assert checks(run(document(entry(CVE_A, "x")), event)) == [2]


# ---------------------------------------------------------------------------
# check 3: the quote is in the official text of that CVE
# ---------------------------------------------------------------------------


def one_cve_quote(quote: str) -> ValidationResult:
    doc = document(entry(CVE_A, quote), entry(CVE_B, TEXT_B))
    return run(doc)


def test_a_quote_one_character_off_fails_check_3() -> None:
    result = failed(one_cve_quote("The module crashes when the directive is of."))
    assert checks(result) == [3]
    assert CVE_A in result.reason
    assert "condition 1" in result.reason


def test_case_is_not_folded() -> None:
    assert checks(one_cve_quote("the module crashes when the directive is on.")) == [3]


def test_a_shorter_quote_from_inside_the_text_is_a_quote() -> None:
    assert isinstance(one_cve_quote("The module crashes when the directive is on"), Valid)


def test_a_quote_is_not_trimmed() -> None:
    # In the official text a newline follows "on.", which is one space after collapsing: found.
    assert isinstance(one_cve_quote("The module crashes when the directive is on. "), Valid)
    # The text of the other CVE ends with "memory." and nothing after: the space is not found.
    doc = document(entry(CVE_A, "The module crashes"), entry(CVE_B, TEXT_B + " "))
    assert checks(run(doc)) == [3]


def test_quotation_marks_and_dashes_are_not_replaced() -> None:
    event = release_event(
        advisory(CVE_A, text='It says "stop" - then it\'s over.'),
        advisory(CVE_B, text=TEXT_B),
    )
    smart = document(
        entry(CVE_A, "It says \u201cstop\u201d \u2013 then it\u2019s over."), entry(CVE_B, TEXT_B)
    )
    assert checks(run(smart, event)) == [3]
    plain = document(entry(CVE_A, 'It says "stop" - then it\'s over.'), entry(CVE_B, TEXT_B))
    assert isinstance(run(plain, event), Valid)


def test_a_quote_keeping_an_entity_reference_fails_because_the_text_is_decoded() -> None:
    event = release_event(
        advisory(CVE_A, text="a < b and c > d; it costs 5 — 6"),
        advisory(CVE_B, text=TEXT_B),
    )
    raw_form = document(entry(CVE_A, "a &lt; b and c &gt; d"), entry(CVE_B, TEXT_B))
    assert checks(run(raw_form, event)) == [3]
    decoded = document(entry(CVE_A, "a < b and c > d; it costs 5 — 6"), entry(CVE_B, TEXT_B))
    assert isinstance(run(decoded, event), Valid)


def test_a_quote_from_the_text_of_another_cve_fails() -> None:
    doc = document(entry(CVE_A, TEXT_B), entry(CVE_B, TEXT_B))
    result = failed(run(doc))
    assert checks(result) == [3]
    assert CVE_A in result.reason
    assert CVE_B not in result.reason


def test_a_quote_may_come_from_any_advisory_that_carries_the_cve() -> None:
    event = release_event(
        advisory("node-vuln-1", cve_ids=(CVE_A,), text="First entry text."),
        advisory("node-vuln-2", cve_ids=(CVE_A,), text="Second entry text."),
    )
    for quote in ("First entry text.", "Second entry text."):
        assert isinstance(run(document(entry(CVE_A, quote)), event), Valid)
    assert checks(run(document(entry(CVE_A, "Third entry text.")), event)) == [3]


def test_one_advisory_with_several_cves_gives_its_text_to_each() -> None:
    event = release_event(advisory("node-vuln-9", cve_ids=(CVE_A, CVE_B), text="Shared text."))
    doc = document(entry(CVE_A, "Shared text."), entry(CVE_B, "Shared text."))
    assert isinstance(run(doc, event), Valid)


def test_every_failing_quote_is_counted_and_the_reason_stays_one_line() -> None:
    doc = good_document()
    for e in doc["cves"]:
        e["conditions"] = [
            {"quote": f"made up {i}\nwith a newline", "summary": "s"} for i in range(5)
        ]
    result = failed(run(doc))
    assert checks(result) == [3]
    assert "\n" not in result.reason
    assert "more)" in result.reason


def test_normalize_text_only_collapses_whitespace() -> None:
    assert normalize_text("a \n\t b\u00a0\u00a0c") == "a b c"
    assert normalize_text("A  B") == "A B"
    assert normalize_text(" a ") == " a "


# ---------------------------------------------------------------------------
# check 4: needs_review and conditions
# ---------------------------------------------------------------------------


def test_needs_review_false_without_conditions_fails_check_4() -> None:
    doc = good_document()
    doc["cves"][0]["conditions"] = []
    result = failed(run(doc))
    assert checks(result) == [4]
    assert CVE_A in result.reason


def test_needs_review_true_without_a_reason_fails_check_4() -> None:
    doc = good_document()
    doc["cves"][0].update(needs_review=True, review_reason=None)
    assert checks(run(doc)) == [4]


def test_a_reason_with_needs_review_false_fails_check_4() -> None:
    doc = good_document()
    doc["cves"][0]["review_reason"] = "Not sure."
    assert checks(run(doc)) == [4]


@pytest.mark.parametrize("verdict", ["applicable", "not_applicable"])
def test_a_criterion_that_names_no_condition_fails_check_4(verdict: str) -> None:
    doc = good_document()
    doc["cves"][0]["criteria"] = [{"condition": "x", "verdict": verdict, "condition_numbers": []}]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert f"{CVE_A} criterion 1 is {verdict} but names no condition" in result.reason


@pytest.mark.parametrize("verdict", ["applicable", "not_applicable", "needs_review"])
def test_a_criterion_that_names_a_missing_condition_fails_check_4(verdict: str) -> None:
    doc = good_document()
    doc["cves"][0]["criteria"] = [{"condition": "x", "verdict": verdict, "condition_numbers": [2]}]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert f"{CVE_A} criterion 1 names condition 2 but the CVE has 1 condition" in result.reason


def test_one_good_number_does_not_hide_a_missing_one() -> None:
    doc = good_document()
    doc["cves"][0]["criteria"][0]["condition_numbers"] = [1, 3, 4]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert "names condition 3, 4 but the CVE has 1 condition" in result.reason


def test_the_numbers_start_at_one() -> None:
    """Zero is refused by the shape (check 1), so a 0-based answer cannot pass by luck."""
    doc = good_document()
    doc["cves"][0]["criteria"][0]["condition_numbers"] = [0]
    assert checks(run(doc)) == [1]


@pytest.mark.parametrize("verdict", ["applicable", "not_applicable"])
def test_no_condition_and_a_verdict_other_than_needs_review_fails_check_4(verdict: str) -> None:
    doc = good_document()
    doc["cves"][1].update(conditions=[], needs_review=True, review_reason="No condition stated.")
    doc["cves"][1]["criteria"] = [
        {"condition": "x", "verdict": verdict, "condition_numbers": [1]},
        {"condition": "y", "verdict": "needs_review", "condition_numbers": []},
    ]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert f"{CVE_B} criterion 1 is {verdict} but the CVE has no condition" in result.reason
    assert "criterion 2" not in result.reason


def test_no_condition_with_needs_review_false_still_fails_check_4() -> None:
    doc = good_document()
    doc["cves"][0]["conditions"] = []
    doc["cves"][0]["criteria"] = [
        {"condition": "x", "verdict": "needs_review", "condition_numbers": []}
    ]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert "needs_review is false but conditions is empty" in result.reason


def test_criteria_of_another_cve_are_not_judged_by_this_cves_conditions() -> None:
    """CVE_B has two conditions, CVE_A one: number 2 is good for B and missing for A."""
    doc = good_document()
    doc["cves"][1]["conditions"].append({"quote": "can read memory.", "summary": "s"})
    doc["cves"][1]["criteria"][0]["condition_numbers"] = [2]
    doc["cves"][0]["criteria"][0]["condition_numbers"] = [2]
    result = failed(run(doc))
    assert checks(result) == [4]
    assert CVE_A in result.reason
    assert CVE_B not in result.reason


# ---------------------------------------------------------------------------
# check 5: the URLs
# ---------------------------------------------------------------------------


def test_a_url_that_was_not_handed_in_fails_check_5() -> None:
    doc = good_document()
    doc["cves"][1]["evidence_urls"] = [URL, "https://example.invalid/made-up"]
    result = failed(run(doc))
    assert checks(result) == [5]
    assert CVE_B in result.reason
    assert "made-up" in result.reason


def test_a_url_must_match_exactly() -> None:
    for near in (URL + "/", URL.upper(), URL + "#x", "http://example.invalid/advisory"):
        doc = good_document()
        doc["cves"][0]["evidence_urls"] = [near]
        assert checks(run(doc)) == [5], near


URL_A = "https://example.invalid/for-a"
URL_B = "https://example.invalid/for-b"


def own_urls_event() -> NewRelease:
    """Two CVEs, each with a page of its own."""
    a = advisory(CVE_A, text=TEXT_A).model_copy(update={"evidence_urls": (URL_A,)})
    b = advisory(CVE_B, text=TEXT_B).model_copy(update={"evidence_urls": (URL_B,)})
    return release_event(a, b)


def own_urls_document(url_of_a: str, url_of_b: str) -> dict[str, Any]:
    doc = good_document()
    doc["cves"][0]["evidence_urls"] = [url_of_a]
    doc["cves"][1]["evidence_urls"] = [url_of_b]
    return doc


def test_each_cve_may_cite_its_own_urls() -> None:
    event = own_urls_event()
    doc = own_urls_document(URL_A, URL_B)
    assert isinstance(validate_output(event, dump(doc)), Valid)


def test_a_cve_may_not_cite_the_url_handed_in_for_another_cve() -> None:
    event = own_urls_event()
    doc = own_urls_document(URL_A, URL_A)  # B cites A's page
    result = failed(validate_output(event, dump(doc)))
    assert checks(result) == [5]
    assert CVE_B in result.reason
    assert "for-a" in result.reason
    assert "another CVE" in result.reason
    assert CVE_A not in result.reason


def test_a_cve_citing_both_its_own_and_anothers_url_fails() -> None:
    event = own_urls_event()
    doc = own_urls_document(URL_A, URL_B)
    doc["cves"][0]["evidence_urls"] = [URL_A, URL_B]
    assert checks(validate_output(event, dump(doc))) == [5]


def test_a_url_nobody_was_given_and_another_cves_url_are_both_named() -> None:
    event = own_urls_event()
    doc = own_urls_document(URL_B, "https://example.invalid/made-up")
    result = failed(validate_output(event, dump(doc)))
    assert checks(result) == [5]
    assert "not among those handed in" in result.reason
    assert "another CVE" in result.reason


def test_cves_of_one_advisory_share_its_urls() -> None:
    both = advisory(CVE_A, cve_ids=(CVE_A, CVE_B), text=TEXT_A).model_copy(
        update={"evidence_urls": (URL_A,)}
    )
    event = release_event(both)
    doc = document(
        entry(CVE_A, "Only the cache is affected."), entry(CVE_B, "Only the cache is affected.")
    )
    for cve in doc["cves"]:
        cve["evidence_urls"] = [URL_A]
    assert isinstance(validate_output(event, dump(doc)), Valid)


def test_a_cve_carried_by_two_advisories_may_cite_the_urls_of_both() -> None:
    first = advisory(CVE_A, text=TEXT_A).model_copy(update={"evidence_urls": (URL_A,)})
    second = first.model_copy(
        update={"advisory_id": "GHSA-aaaa-bbbb-cccc", "evidence_urls": (URL_B,)}
    )
    event = release_event(first, second)
    assert claude_input(event).urls == {CVE_A: (URL_A, URL_B)}
    doc = document(entry(CVE_A, "Only the cache is affected."))
    doc["cves"][0]["evidence_urls"] = [URL_A, URL_B]
    assert isinstance(validate_output(event, dump(doc)), Valid)


def test_claude_input_keeps_the_urls_of_the_advisories_handed_over_only() -> None:
    handed = advisory(CVE_A, text=TEXT_A).model_copy(update={"evidence_urls": (URL_A,)})
    skipped = advisory(CVE_B, text=None, reasons=("no text",)).model_copy(
        update={"evidence_urls": (URL_B,)}
    )
    assert claude_input(release_event(handed, skipped)).urls == {CVE_A: (URL_A,)}


def test_there_is_no_set_of_all_urls_to_validate_against() -> None:
    import inspect

    assert list(inspect.signature(validate_output).parameters) == ["event", "raw"]
    assert list(inspect.signature(validate_for_input).parameters) == ["claude_in", "raw"]
    with pytest.raises(TypeError):
        ClaudeInput(texts={CVE_A: (TEXT_A,)}, skipped=())  # type: ignore[call-arg]


def test_a_cve_with_no_url_handed_in_can_cite_none() -> None:
    nothing_handed = ClaudeInput(texts={CVE_A: (TEXT_A,), CVE_B: (TEXT_B,)}, skipped=(), urls={})
    result = validate_for_input(nothing_handed, dump(good_document()))
    assert checks(result) == [5]


# ---------------------------------------------------------------------------
# check 6: severity and versions are not the skill's to write
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["severity", "affected_versions", "fixed_versions"])
def test_severity_or_versions_in_a_cve_fail_check_6(key: str) -> None:
    doc = good_document()
    doc["cves"][0][key] = "high" if key == "severity" else ["1.2.3"]
    result = failed(run(doc))
    assert checks(result) == [6]
    assert f"cves.0.{key}" in result.reason


def test_severity_at_the_top_level_fails_check_6() -> None:
    doc = good_document()
    doc["severity"] = "high"
    assert checks(run(doc)) == [6]


def test_severity_inside_a_nested_object_fails_check_6() -> None:
    doc = good_document()
    doc["cves"][0]["conditions"][0]["severity"] = "high"
    assert checks(run(doc)) == [6]


def test_check_6_and_another_shape_error_are_both_reported() -> None:
    doc = good_document()
    doc["cves"][0]["severity"] = "high"
    doc["cves"][1]["criteria"][0]["verdict"] = "urgent"
    assert checks(run(doc)) == [1, 6]


# ---------------------------------------------------------------------------
# several checks at once
# ---------------------------------------------------------------------------


def test_every_failing_check_is_reported_once_in_order() -> None:
    doc = document(
        entry(CVE_A, "made up quote"),  # check 3
    )
    doc["cves"][0]["evidence_urls"] = ["https://example.invalid/made-up"]  # check 5
    doc["cves"][0]["needs_review"] = True  # check 4: no reason
    result = failed(run(doc))  # CVE_B missing: check 2
    assert checks(result) == [2, 3, 4, 5]
    assert result.check == 2
    assert str(result).startswith("check 2: ")


# ---------------------------------------------------------------------------
# what is handed to the skill
# ---------------------------------------------------------------------------


def test_claude_input_of_a_release_gives_the_texts_by_cve() -> None:
    got = claude_input(two_cve_event())
    assert dict(got.texts) == {CVE_A: (TEXT_A,), CVE_B: (TEXT_B,)}
    assert got.cve_ids == {CVE_A, CVE_B}
    assert got.skipped == ()


def test_claude_input_of_a_new_cve_is_its_one_advisory() -> None:
    adv = advisory(CVE_A, text=TEXT_A)
    event = NewCve(
        product=Product.NGINX, advisory=adv, release_versions=("1.2.4",), series=(SERIES,)
    )
    assert dict(claude_input(event).texts) == {CVE_A: (TEXT_A,)}


def test_an_advisory_without_text_or_without_a_cve_is_listed_not_dropped() -> None:
    event = release_event(
        advisory(CVE_A, text=TEXT_A),
        advisory(CVE_B, text=None, reasons=("the changes file has no entry",)),
        advisory("node-vuln-3", cve_ids=(), text="Some text.", reasons=("no CVE yet",)),
        advisory("node-vuln-4", cve_ids=(), text=None, reasons=("nothing",)),
    )
    got = claude_input(event)
    assert got.cve_ids == {CVE_A}
    assert got.skipped == (
        SkippedAdvisory(CVE_B, ("no_text",)),
        SkippedAdvisory("node-vuln-3", ("no_cve_id",)),
        SkippedAdvisory("node-vuln-4", ("no_text", "no_cve_id")),
    )


def test_the_same_text_from_two_advisories_is_kept_once() -> None:
    event = release_event(
        advisory("node-vuln-1", cve_ids=(CVE_A,), text="Same."),
        advisory("node-vuln-2", cve_ids=(CVE_A,), text="Same."),
    )
    assert dict(claude_input(event).texts) == {CVE_A: ("Same.",)}


def test_an_advisory_update_has_no_runbook_text() -> None:
    adv = advisory(CVE_A, text=TEXT_A, severity=Severity.HIGH)
    update = AdvisoryUpdate(
        product=Product.NGINX, advisory=adv, changes=(), release_versions=(), series=()
    )
    with pytest.raises(TypeError, match="AdvisoryUpdate"):
        claude_input(update)  # type: ignore[arg-type]


def test_validate_for_input_takes_the_prepared_input() -> None:
    prepared = ClaudeInput(texts={CVE_A: (TEXT_A,)}, skipped=(), urls={CVE_A: (URL,)})
    doc = document(entry(CVE_A, "Only the cache is affected."))
    assert isinstance(validate_for_input(prepared, dump(doc)), Valid)


def test_the_same_input_gives_the_same_result() -> None:
    assert run(good_document()) == run(good_document())
