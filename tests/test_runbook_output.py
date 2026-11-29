"""The shape of the skill's output: required fields, types, no unknown field, strict."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError

from advisory_runbook.runbook.output import (
    VERDICT_VALUES,
    WHERE_VALUES,
    RunbookOutput,
    output_json_schema,
)
from tests.output_samples import cve_entry, document, dump


def parse(doc: dict[str, Any]) -> RunbookOutput:
    return RunbookOutput.model_validate_json(dump(doc))


def test_a_good_document_is_read() -> None:
    out = parse(document(cve_entry("CVE-2026-100001"), cve_entry("CVE-2026-100002")))
    first = out.cves[0]
    assert [c.cve_id for c in out.cves] == ["CVE-2026-100001", "CVE-2026-100002"]
    assert first.conditions[0].quote == "Something bad happens."
    assert first.needs_review is False
    assert first.review_reason is None
    assert first.check_items.codebase == ("Look for the directive.",)
    assert first.check_items.runtime == ("Look at the live value.",)
    assert first.commands[0].where == "runtime"
    assert first.criteria[0].verdict == "applicable"
    assert first.evidence_urls == ("https://example.invalid/advisory",)


def test_the_three_verdicts_and_two_places_are_all_there_is() -> None:
    assert VERDICT_VALUES == ("not_applicable", "applicable", "needs_review")
    assert WHERE_VALUES == ("codebase", "runtime")
    for verdict in VERDICT_VALUES:
        doc = document(cve_entry())
        doc["cves"][0]["criteria"] = [
            {"condition": "c", "verdict": verdict, "condition_numbers": [1]}
        ]
        parse(doc)
    for where in WHERE_VALUES:
        doc = document(cve_entry())
        doc["cves"][0]["commands"][0]["where"] = where
        parse(doc)


def test_a_document_with_no_cve_is_a_shape_the_model_accepts() -> None:
    """Whether an empty list is acceptable depends on the input: that is the validator's job."""
    assert parse({"cves": []}).cves == ()


def test_needs_review_true_with_a_reason_and_no_condition_is_a_valid_shape() -> None:
    doc = document(cve_entry())
    doc["cves"][0].update(conditions=[], needs_review=True, review_reason="The text states none.")
    out = parse(doc)
    assert out.cves[0].conditions == ()
    assert out.cves[0].review_reason == "The text states none."


def test_the_models_are_frozen() -> None:
    out = parse(document(cve_entry()))
    with pytest.raises(ValidationError):
        out.cves[0].cve_id = "CVE-2026-999999"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# a field is missing
# ---------------------------------------------------------------------------

REQUIRED_CVE_FIELDS = [
    "cve_id",
    "conditions",
    "needs_review",
    "review_reason",
    "check_items",
    "commands",
    "criteria",
    "evidence_urls",
]


@pytest.mark.parametrize("name", REQUIRED_CVE_FIELDS)
def test_a_missing_cve_field_is_refused(name: str) -> None:
    doc = document(cve_entry())
    del doc["cves"][0][name]
    with pytest.raises(ValidationError, match=name):
        parse(doc)


@pytest.mark.parametrize(
    ("path", "name"),
    [
        (("conditions", 0), "quote"),
        (("conditions", 0), "summary"),
        (("check_items",), "codebase"),
        (("check_items",), "runtime"),
        (("commands", 0), "command"),
        (("commands", 0), "purpose"),
        (("commands", 0), "where"),
        (("criteria", 0), "condition"),
        (("criteria", 0), "verdict"),
        (("criteria", 0), "condition_numbers"),
    ],
)
def test_a_missing_nested_field_is_refused(path: tuple[str | int, ...], name: str) -> None:
    doc = document(cve_entry())
    node: Any = doc["cves"][0]
    for step in path:
        node = node[step]
    del node[name]
    with pytest.raises(ValidationError, match=name):
        parse(doc)


def test_a_missing_top_level_field_is_refused() -> None:
    with pytest.raises(ValidationError, match="cves"):
        RunbookOutput.model_validate_json("{}")


# ---------------------------------------------------------------------------
# an unknown field
# ---------------------------------------------------------------------------


def _with(path: tuple[str | int, ...], key: str, value: object) -> dict[str, Any]:
    doc = document(cve_entry())
    node: Any = doc["cves"][0]
    for step in path:
        node = node[step]
    node[key] = value
    return doc


@pytest.mark.parametrize(
    "path",
    [(), ("conditions", 0), ("check_items",), ("commands", 0), ("criteria", 0)],
)
@pytest.mark.parametrize("key", ["severity", "affected_versions", "fixed_versions", "note"])
def test_an_unknown_field_anywhere_is_refused(path: tuple[str | int, ...], key: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        parse(_with(path, key, "x"))


def test_an_unknown_top_level_field_is_refused() -> None:
    doc = document(cve_entry())
    doc["summary"] = "x"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        parse(doc)


def test_the_model_has_no_field_for_severity_or_versions() -> None:
    from advisory_runbook.runbook.output import CveRunbook

    names = set(CveRunbook.model_fields)
    assert names.isdisjoint({"severity", "affected_versions", "fixed_versions"})


# ---------------------------------------------------------------------------
# wrong values and types (strict: nothing is coerced)
# ---------------------------------------------------------------------------


def mutate(fn: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    doc = document(cve_entry())
    fn(doc["cves"][0])
    return doc


BAD_VALUES: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("verdict outside the three", lambda e: e["criteria"][0].update(verdict="urgent")),
    ("verdict in Japanese", lambda e: e["criteria"][0].update(verdict="該当")),
    ("verdict in capitals", lambda e: e["criteria"][0].update(verdict="Applicable")),
    ("where outside the two", lambda e: e["commands"][0].update(where="both")),
    ("needs_review as a string", lambda e: e.update(needs_review="false")),
    ("needs_review as a number", lambda e: e.update(needs_review=0)),
    ("review_reason as a number", lambda e: e.update(review_reason=3)),
    ("cve_id not a CVE", lambda e: e.update(cve_id="2026-100001")),
    ("cve_id in lower case", lambda e: e.update(cve_id="cve-2026-100001")),
    ("cve_id with spaces around", lambda e: e.update(cve_id=" CVE-2026-100001")),
    ("cve_id null", lambda e: e.update(cve_id=None)),
    ("conditions is not a list", lambda e: e.update(conditions={"quote": "q", "summary": "s"})),
    ("quote empty", lambda e: e["conditions"][0].update(quote="")),
    ("quote blank", lambda e: e["conditions"][0].update(quote="  \n ")),
    ("summary blank", lambda e: e["conditions"][0].update(summary=" ")),
    ("review_reason blank", lambda e: e.update(needs_review=True, review_reason="  ")),
    ("command blank", lambda e: e["commands"][0].update(command=" ")),
    ("command with a newline", lambda e: e["commands"][0].update(command="nginx -v\nid")),
    ("command with a carriage return", lambda e: e["commands"][0].update(command="a\rb")),
    ("purpose blank", lambda e: e["commands"][0].update(purpose="")),
    ("criterion condition blank", lambda e: e["criteria"][0].update(condition="")),
    ("condition number zero", lambda e: e["criteria"][0].update(condition_numbers=[0])),
    ("condition number negative", lambda e: e["criteria"][0].update(condition_numbers=[-1])),
    ("condition number as a string", lambda e: e["criteria"][0].update(condition_numbers=["1"])),
    ("condition number as a float", lambda e: e["criteria"][0].update(condition_numbers=[1.5])),
    ("condition number as a bool", lambda e: e["criteria"][0].update(condition_numbers=[True])),
    ("condition numbers not a list", lambda e: e["criteria"][0].update(condition_numbers=1)),
    ("condition numbers null", lambda e: e["criteria"][0].update(condition_numbers=None)),
    ("check item blank", lambda e: e["check_items"].update(codebase=[""])),
    ("check item not a string", lambda e: e["check_items"].update(runtime=[1])),
    ("evidence_urls empty", lambda e: e.update(evidence_urls=[])),
    ("evidence_urls is a string", lambda e: e.update(evidence_urls=URL_STR)),
    ("evidence url blank", lambda e: e.update(evidence_urls=[" "])),
]
URL_STR = "https://example.invalid/advisory"


@pytest.mark.parametrize(("label", "fn"), BAD_VALUES, ids=[label for label, _ in BAD_VALUES])
def test_a_wrong_value_is_refused(label: str, fn: Callable[[dict[str, Any]], None]) -> None:
    with pytest.raises(ValidationError):
        parse(mutate(fn))


def test_the_good_sample_is_not_changed_by_the_helpers() -> None:
    before = copy.deepcopy(cve_entry())
    document(cve_entry())
    assert cve_entry() == before


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", "null", '{"cves": null}', '{"cves": {}}', '{"cves": [1]}'],
)
def test_text_that_is_not_the_document_is_refused(text: str) -> None:
    with pytest.raises(ValidationError):
        RunbookOutput.model_validate_json(text)


# ---------------------------------------------------------------------------
# the JSON Schema handed to ``--json-schema``
# ---------------------------------------------------------------------------


def _schema() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(output_json_schema())
    return loaded


def _objects(node: Any) -> list[dict[str, Any]]:
    """Every schema node that describes an object, however deep."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(_objects(value))
    elif isinstance(node, list):
        for value in node:
            found.extend(_objects(value))
    return found


def test_the_schema_is_one_self_contained_json_object() -> None:
    text = output_json_schema()
    assert json.loads(text)["type"] == "object"
    assert "$ref" not in text
    assert "$defs" not in text
    assert "\n" not in text
    assert output_json_schema() == text  # the same models give the same string


def test_every_object_in_the_schema_refuses_unknown_fields() -> None:
    objects = _objects(_schema())
    assert len(objects) == 6  # document, cve, check_items, condition, command, criterion
    assert all(o["additionalProperties"] is False for o in objects)


def test_the_schema_names_exactly_the_fields_of_the_models() -> None:
    schema = _schema()
    assert set(schema["properties"]) == {"cves"}
    assert schema["required"] == ["cves"]
    cve = schema["properties"]["cves"]["items"]
    assert set(cve["properties"]) == set(cve["required"])
    assert set(cve["properties"]) == {
        "cve_id",
        "conditions",
        "needs_review",
        "review_reason",
        "check_items",
        "commands",
        "criteria",
        "evidence_urls",
    }
    assert set(cve["properties"]["check_items"]["properties"]) == {"codebase", "runtime"}
    assert set(cve["properties"]["conditions"]["items"]["properties"]) == {"quote", "summary"}
    command = cve["properties"]["commands"]["items"]
    assert set(command["properties"]) == {"command", "purpose", "where"}
    assert set(cve["properties"]["criteria"]["items"]["properties"]) == {
        "condition",
        "verdict",
        "condition_numbers",
    }


def test_the_schema_has_no_field_for_severity_or_versions() -> None:
    text = output_json_schema()
    for word in ("severity", "affected", "fixed", "version", "urgency", "priority"):
        assert word not in text


def test_the_schema_carries_the_fixed_words_and_the_limits_of_the_models() -> None:
    cve = _schema()["properties"]["cves"]["items"]
    command = cve["properties"]["commands"]["items"]["properties"]
    criterion = cve["properties"]["criteria"]["items"]["properties"]
    assert tuple(command["where"]["enum"]) == WHERE_VALUES
    assert tuple(criterion["verdict"]["enum"]) == VERDICT_VALUES
    numbers = criterion["condition_numbers"]
    assert numbers["type"] == "array"
    assert numbers["items"]["type"] == "integer"
    assert numbers["items"]["minimum"] == 1
    assert cve["properties"]["needs_review"]["type"] == "boolean"
    assert cve["properties"]["evidence_urls"]["minItems"] == 1
    assert cve["properties"]["conditions"]["items"]["properties"]["quote"]["minLength"] == 1
    reason = cve["properties"]["review_reason"]["anyOf"]
    assert {"type": "null"} in reason


def test_a_good_document_has_only_the_fields_the_schema_lists() -> None:
    schema = _schema()
    cve_schema = schema["properties"]["cves"]["items"]
    entry = cve_entry()
    assert set(entry) == set(cve_schema["properties"])
    assert set(entry["check_items"]) == set(cve_schema["properties"]["check_items"]["properties"])
    for field in ("conditions", "commands", "criteria"):
        item_schema = cve_schema["properties"][field]["items"]
        assert set(entry[field][0]) == set(item_schema["properties"])
