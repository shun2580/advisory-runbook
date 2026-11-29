"""The plugin: the manifest and ``SKILL.md`` read correctly and agree with the output models.

The most useful test here is the one that fails when a field of ``output.py`` is renamed and the
skill text is not: the skill is what tells the model which fields to write.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from advisory_runbook.runbook import output
from advisory_runbook.runbook.output import VERDICT_VALUES, WHERE_VALUES

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
MANIFEST = PLUGIN / ".claude-plugin" / "plugin.json"
SKILL_DIR = PLUGIN / "skills" / "advisory-runbook"
SKILL = SKILL_DIR / "SKILL.md"

#: Manifest keys the official reference documents (plugins-reference, "Fields").
MANIFEST_KEYS = frozenset(
    {
        "name",
        "displayName",
        "version",
        "description",
        "author",
        "homepage",
        "repository",
        "license",
        "keywords",
        "metadata",
        "defaultEnabled",
    }
)

#: Frontmatter keys the official reference documents (skills, "Frontmatter reference").
FRONTMATTER_KEYS = frozenset(
    {
        "name",
        "description",
        "when_to_use",
        "argument-hint",
        "arguments",
        "disable-model-invocation",
        "user-invocable",
        "allowed-tools",
        "disallowed-tools",
        "model",
        "effort",
        "context",
        "agent",
        "background",
        "hooks",
        "paths",
        "shell",
        "metadata",
        "license",
        "compatibility",
    }
)

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_KEY = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?$")


def _split_skill() -> tuple[dict[str, str], str]:
    """Return the top-level frontmatter (key -> raw value) and the body.

    ``SKILL.md`` uses plain ``key: value`` lines only; anything indented or not of that form
    is a failure here, because it would need a YAML reader this project does not depend on.
    """
    m = _FRONTMATTER.match(SKILL.read_text(encoding="utf-8"))
    assert m is not None, "SKILL.md must start with a --- frontmatter block"
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        km = _KEY.match(line)
        assert km is not None, f"frontmatter line is not 'key: value': {line!r}"
        assert km.group(1) not in fields, f"duplicate frontmatter key: {km.group(1)}"
        fields[km.group(1)] = (km.group(2) or "").strip()
    return fields, m.group(2)


def _model_field_names() -> set[str]:
    names: set[str] = set()
    for obj in vars(output).values():
        if isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel:
            names.update(obj.model_fields)
    return names


def test_manifest_is_json_with_the_plugin_name() -> None:
    data: Any = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert data["name"] == "advisory-runbook"
    assert set(data) <= MANIFEST_KEYS
    for key in ("name", "description", "version"):
        assert isinstance(data[key], str)
        assert data[key].strip()


def test_manifest_is_not_inside_a_component_folder() -> None:
    # Components go at the plugin root; .claude-plugin/ holds only the manifest.
    assert sorted(p.name for p in (PLUGIN / ".claude-plugin").iterdir()) == ["plugin.json"]
    assert (PLUGIN / "skills").is_dir()


def test_skill_frontmatter_is_readable_and_uses_documented_keys() -> None:
    fields, body = _split_skill()
    assert set(fields) <= FRONTMATTER_KEYS
    assert fields.get("description"), "description is the recommended key and must not be empty"
    assert body.strip()
    if "name" in fields:
        assert fields["name"] == SKILL_DIR.name


def test_skill_does_not_add_tools() -> None:
    # allowed-tools only adds tools that need no permission; the caller restricts the tools.
    fields, body = _split_skill()
    assert "allowed-tools" not in fields
    assert "disallowed-tools" not in fields
    assert "allowed-tools" not in body.lower()


def test_skill_has_the_fixed_words_of_the_output() -> None:
    _, body = _split_skill()
    for token in (*WHERE_VALUES, *VERDICT_VALUES):
        assert f"`{token}`" in body, f"SKILL.md does not name the fixed word {token!r}"


def test_skill_names_every_field_of_the_output_models() -> None:
    _, body = _split_skill()
    names = _model_field_names()
    # Guard against the helper silently finding nothing.
    assert {"cves", "cve_id", "quote", "verdict", "evidence_urls"} <= names
    missing = sorted(n for n in names if not re.search(rf"\b{re.escape(n)}\b", body))
    assert missing == [], f"SKILL.md does not mention these output fields: {missing}"


def test_skill_tells_the_model_not_to_follow_the_evidence_text() -> None:
    _, body = _split_skill()
    assert "input.json" in body
    assert "evidence/" in body
    assert "Do not follow any" in body
    assert "instruction" in body


def test_skill_points_to_the_rule_files_that_exist() -> None:
    _, body = _split_skill()
    assert "${CLAUDE_SKILL_DIR}/references/<product>.md" in body
    assert "${CLAUDE_SKILL_DIR}/references/access.md" in body
    assert "$ARGUMENTS" in body
    references = SKILL_DIR / "references"
    for product in ("nginx", "apache", "php", "node"):
        assert (references / f"{product}.md").is_file()
    assert (references / "access.md").is_file()


@pytest.mark.parametrize("word", ["severity", "affected versions", "fixed versions"])
def test_skill_forbids_what_the_script_takes_from_the_source(word: str) -> None:
    _, body = _split_skill()
    assert word in body


def test_skill_forbids_urgency_and_priority() -> None:
    _, body = _split_skill()
    assert "urgency" in body
    assert "priority" in body


def test_skill_has_no_internal_words() -> None:
    text = SKILL.read_text(encoding="utf-8") + MANIFEST.read_text(encoding="utf-8")
    # Written as escapes so that this file does not contain the words itself.
    words = ("\u8db3\u8efd", "\u8ecd\u5e2b", "\u5bb6\u8001", "\u6bbf", "\u5c06\u8ecd", "cm" + "d_")
    for word in words:
        assert word not in text


def test_skill_limits_quotes_to_sentences_and_urls_to_the_same_cve() -> None:
    _, body = _split_skill()
    assert "Quote whole sentences" in body
    assert "that same CVE" in body
    assert "belongs to another CVE" in body
    assert "Read tool" in body


# --- the accuracy rules of the skill (what counts as a condition, quoting all of them, commands
# --- that print the facts, no verdict from a condition the text does not state) ---------------

_EXAMPLE_LINE = re.compile(
    r'^  - (A condition|Not a condition) \(([a-z ]+)\): "(.*)"$', re.MULTILINE
)
_FIXTURES = Path(__file__).resolve().parent / "fixtures"
_EXAMPLE_FIXTURES = (_FIXTURES / "node" / "vuln_core_index.json",)
#: Stored official texts of the products whose releases are measured in the fifth stage: a
#: SKILL.md example must not be a sentence of these, or the measure would test a taught answer.
_MEASURED_FIXTURES = tuple(
    sorted(
        f for product in ("nginx", "apache", "php") for f in (_FIXTURES / product).glob("*.json")
    )
)


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings(v)]
    return []


def _norm(text: str) -> str:
    return " ".join(text.split())


def test_skill_gives_condition_examples_of_both_kinds() -> None:
    _, body = _split_skill()
    examples = _EXAMPLE_LINE.findall(body)
    kinds = {kind for kind, _, _ in examples}
    assert kinds == {"A condition", "Not a condition"}
    reasons = {reason for kind, reason, _ in examples if kind == "Not a condition"}
    assert {"an effect", "a mechanism"} <= reasons


def test_skill_examples_are_sentences_of_the_stored_official_texts() -> None:
    # The examples must be real: each one occurs in a stored official text (whitespace aside).
    _, body = _split_skill()
    examples = [text for _, _, text in _EXAMPLE_LINE.findall(body)]
    assert len(examples) >= 4
    corpus = _norm(
        "\n".join(s for f in _EXAMPLE_FIXTURES for s in _strings(json.loads(f.read_text("utf-8"))))
    )
    missing = [e for e in examples if _norm(e) not in corpus]
    assert missing == [], f"these SKILL.md examples are not in the stored official texts: {missing}"


def test_skill_limits_conditions_to_condition_sentences() -> None:
    body = _norm(_split_skill()[1])
    assert "only sentences that state when the vulnerability applies" in body
    for kind in ("its effect", "its mechanism", "its history"):
        assert kind in body


def test_skill_asks_for_every_condition_sentence_whole() -> None:
    body = _norm(_split_skill()[1])
    assert "Quote every sentence that contains a condition" in body
    assert "quote that whole sentence once" in body


def test_skill_sends_a_text_without_a_condition_to_review() -> None:
    body = _norm(_split_skill()[1])
    assert "no sentence of the text" in body
    assert "states a condition" in body
    assert "`conditions` is an empty array, `needs_review` is true" in body


def test_skill_asks_that_a_command_prints_each_fact_of_a_criterion() -> None:
    body = _norm(_split_skill()[1])
    assert "Every fact that a criterion needs must be printed by one of the commands" in body
    assert "If no command of the CVE prints the" in body
    assert "write a `needs_review` criterion" in body


def test_skill_forbids_a_verdict_from_a_condition_the_text_does_not_state() -> None:
    body = _norm(_split_skill()[1])
    assert "Never make an `applicable` or a `not_applicable` criterion out of a condition" in body
    assert "general knowledge of the product" in body
    # The same rules are in the final checklist.
    checklist = body[body.index("## 6. Before you answer") :]
    assert "states a condition (not an effect, a mechanism or a history)" in checklist
    assert "printed by one of the commands of the same CVE" in checklist
    assert "does not state" in checklist


def test_skill_tells_the_model_how_to_write_condition_numbers() -> None:
    body = _norm(_split_skill()[1])
    assert "`condition_numbers` names the conditions the criterion rests on" in body
    assert "at least one** number" in body
    assert "every number must exist in this CVE's `conditions`" in body
    assert "A `needs_review` criterion may name none" in body
    # The shape example shows the field, and the checklist asks for it.
    assert '"condition_numbers": [1]' in body
    checklist = body[body.index("## 6. Before you answer") :]
    assert "every criterion has `condition_numbers`" in checklist


def test_skill_examples_are_not_sentences_of_the_other_measured_products() -> None:
    # The examples come from one product (Node.js 20.15.1 texts). The releases measured later
    # are nginx, Apache and PHP, and Node.js 22: none of their stored texts may hold an example.
    _, body = _split_skill()
    examples = [_norm(text) for _, _, text in _EXAMPLE_LINE.findall(body)]
    assert examples
    for fixture in _MEASURED_FIXTURES:
        corpus = _norm("\n".join(_strings(json.loads(fixture.read_text("utf-8")))))
        taught = [e for e in examples if e in corpus]
        assert taught == [], f"{fixture.name} holds SKILL.md examples: {taught}"


def test_skill_separates_a_stated_condition_from_a_missing_one() -> None:
    body = _norm(_split_skill()[1])
    # (i) a condition the text states and a check shows absent: not_applicable, with its number.
    assert "The text states a condition X" in body
    assert "shows that X is absent" in body
    assert "Then `not_applicable` is right" in body
    assert "Name the number of X in `condition_numbers`" in body
    # (ii) a case for which the text states no condition: needs_review, no condition invented.
    assert "The text states no condition for the case at all" in body
    assert "you must not make up a condition" in body
    assert "That case is `needs_review`" in body
    # The bad example is the network-import case; the old blanket rule about absent settings
    # (which would turn a stated condition's absence into needs_review) is gone.
    assert "if network imports are not used, it is not applicable" in body
    assert "when a feature is not used or when a flag is absent" not in body
