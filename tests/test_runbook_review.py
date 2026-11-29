"""``needs_review`` and ``unverified_commands`` of a runbook, held against the Markdown itself.

The two values are worked out when the runbook is built, without reading the Markdown. These tests
read the Markdown (they are the only place that does) to make sure the two agree: a runbook that
prints a to-review mark has ``needs_review``; one that does not, has not.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from advisory_runbook.events import NewCve, NewRelease
from advisory_runbook.models import Product
from advisory_runbook.runbook import markdown as markdown_module
from advisory_runbook.runbook import update as update_module
from advisory_runbook.runbook.output import RunbookOutput
from advisory_runbook.runbook.pipeline import Lang
from advisory_runbook.runbook.review import review_facts, update_facts
from advisory_runbook.runbook.rules import load_rules
from tests.factories import advisory
from tests.output_samples import cve_entry, document
from tests.runbook_helpers import RULES_DIR, TEXT_A, TEXT_B, release_event, update_event

RULES = load_rules(RULES_DIR)
CVE_A = "CVE-2026-100001"
CVE_B = "CVE-2026-100002"

# the words a reader sees as a to-review mark, per language
MARKS = {"ja": ("要確認",), "en": ("needs review", "to be verified", "to verify", "to review")}


def _output(*entries: dict[str, Any]) -> RunbookOutput:
    return RunbookOutput.model_validate_json(json.dumps(document(*entries)))


def _entry(cve_id: str, **changes: Any) -> dict[str, Any]:
    entry = cve_entry(cve_id, quote=TEXT_A.splitlines()[0])
    entry.update(copy.deepcopy(changes))
    return entry


def _output_for(event: NewRelease | NewCve, **changes: Any) -> RunbookOutput:
    """An entry for each CVE the skill would be given (those with a text and a CVE id)."""
    from advisory_runbook.runbook.validate import claude_input

    return _output(*(_entry(c, **changes) for c in sorted(claude_input(event).cve_ids)))


def _markdown(event: NewRelease | NewCve, output: RunbookOutput, lang: Lang) -> str:
    return markdown_module.build_runbook(
        event,
        (),
        RULES,
        output,
        lang=lang,
        generated_at="2026-11-27T13:30:00Z",
    )


def _has_mark(text: str, lang: str) -> bool:
    low = text.lower()
    return any(m in low for m in MARKS[lang])


def _scenarios() -> dict[str, tuple[NewRelease | NewCve, dict[str, Any], bool]]:
    clean = advisory(CVE_A, text=TEXT_A)
    two = (advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_A))
    release = release_event(clean)
    out: dict[str, tuple[NewRelease | NewCve, dict[str, Any], bool]] = {
        "clean release": (release, {}, False),
        "clean release, two cves": (release_event(*two), {}, False),
        "review note of the event": (
            release.model_copy(update={"review_note": "series not in the table"}),
            {},
            True,
        ),
        "review reason of the release": (
            release_event(advisory(CVE_A, text=TEXT_A)).model_copy(
                update={
                    "release": release.release.model_copy(
                        update={"needs_review": True, "review_reasons": ("date unclear",)}
                    )
                }
            ),
            {},
            True,
        ),
        "review reason of an advisory": (
            release_event(advisory(CVE_A, text=TEXT_A, reasons=("severity unclear",))),
            {},
            True,
        ),
        "advisory without a cve id": (
            release_event(
                advisory(CVE_A, text=TEXT_A),
                advisory("GHSA-aaaa-bbbb-cccc", text=TEXT_B, reasons=("no cve id yet",)),
            ),
            {},
            True,
        ),
        "no fixed version read": (
            release_event(
                advisory(CVE_A, text=TEXT_A, fixed=(), reasons=("no fixed version read",))
            ),
            {},
            True,
        ),
        "no fix stated by the source (php)": (
            release_event(
                advisory(CVE_A, text=TEXT_A, product=Product.PHP, fixed=(), no_fix_stated=True),
                advisory(CVE_B, text=TEXT_A, product=Product.PHP),
                product=Product.PHP,
                version="8.4.2",
            ),
            {},
            False,
        ),
        "no fix stated by the source (nginx, nothing fixed at all)": (
            release_event(advisory(CVE_A, text=TEXT_A, fixed=(), no_fix_stated=True)),
            {},
            True,
        ),
        "advisory without an official text": (
            release_event(
                advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=None, reasons=("no text",))
            ),
            {},
            True,
        ),
        "nothing can be handed to the skill": (
            release_event(advisory(CVE_A, text=None, reasons=("no text",))),
            {},
            True,
        ),
        "no advisory at all": (release_event(), {}, True),
        "skill marks a cve": (
            release,
            {"needs_review": True, "review_reason": "the text is vague"},
            True,
        ),
        "no condition": (release, {"conditions": []}, True),
        "no criterion": (release, {"criteria": []}, True),
        "verdict needs_review": (
            release,
            {
                "criteria": [
                    {"condition": "unclear", "verdict": "needs_review", "condition_numbers": []}
                ]
            },
            True,
        ),
        "cve event, series known": (
            NewCve(
                product=Product.NGINX,
                advisory=clean,
                release_versions=("1.2.3",),
                series=(release.series,),
            ),
            {},
            False,
        ),
        "cve event, no fixed series": (
            NewCve(
                product=Product.NGINX,
                advisory=advisory(CVE_A, text=TEXT_A, fixed=(), reasons=("no fixed version",)),
                release_versions=("1.2.3",),
                series=(),
                review_note="no fixed version could be read",
            ),
            {},
            True,
        ),
        "cve event, no fixed series, no note": (
            NewCve(
                product=Product.APACHE,
                advisory=advisory(
                    CVE_A,
                    text=TEXT_A,
                    product=Product.APACHE,
                    fixed=(),
                    reasons=("no fixed version",),
                ),
                release_versions=("2.4.1",),
                series=(),
            ),
            {},
            True,
        ),
    }
    return out


SCENARIOS = _scenarios()


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_needs_review_agrees_with_the_marks_in_the_markdown(name: str, lang: Lang) -> None:
    event, changes, expected = SCENARIOS[name]
    output = _output_for(event, **changes)
    text = _markdown(event, output, lang)
    facts = review_facts(event, output, RULES)
    assert facts.needs_review is expected
    assert _has_mark(text, lang) is expected


def test_commands_not_in_the_rule_files_are_counted() -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A), advisory(CVE_B, text=TEXT_A))
    commands = [
        {"command": "nginx -v", "purpose": "Show the version.", "where": "runtime"},
        {"command": "nginx --made-up-flag", "purpose": "Not in the rules.", "where": "runtime"},
        {"command": "frobnicate --all", "purpose": "Not in the rules.", "where": "codebase"},
    ]
    assert RULES.is_verified(Product.NGINX, "nginx -v")
    output = _output_for(event, commands=commands)
    facts = review_facts(event, output, RULES)
    assert facts.unverified_commands == 4  # two entries not in the rules, in each of two CVEs
    text = _markdown(event, output, "en")
    assert text.count("Unverified command") == facts.unverified_commands


def test_no_unverified_command_when_every_command_is_in_the_rules() -> None:
    event = release_event(advisory(CVE_A, text=TEXT_A))
    output = _output_for(event)
    assert review_facts(event, output, RULES).unverified_commands == 0
    assert "Unverified command" not in _markdown(event, output, "en")


def test_a_runbook_without_cves_has_no_commands_to_count() -> None:
    event = release_event(advisory(CVE_A, text=None, reasons=("no text",)))
    facts = review_facts(event, _output(), RULES)
    assert facts.unverified_commands == 0
    assert facts.needs_review is True


def test_the_overview_and_the_facts_share_one_decision_for_the_review_section() -> None:
    from advisory_runbook.runbook import header

    event = release_event(advisory(CVE_A, text=TEXT_A, reasons=("x",)))
    assert header.review_lines(event)
    assert review_facts(event, _output_for(event), RULES).needs_review is True
    quiet = release_event(advisory(CVE_A, text=TEXT_A))
    assert header.review_lines(quiet) == []


def test_an_update_needs_review_for_a_note_a_missing_cve_or_changed_reasons() -> None:
    plain = update_event()
    assert update_facts(plain) == update_facts(plain)
    assert update_facts(plain).needs_review is False
    assert update_facts(plain).unverified_commands == 0

    noted = plain.model_copy(update={"review_note": "look at this"})
    assert update_facts(noted).needs_review is True

    no_cve = update_event(advisory("GHSA-aaaa-bbbb-cccc", text=TEXT_A, reasons=("no cve id yet",)))
    assert update_facts(no_cve).needs_review is True

    from advisory_runbook.events import FieldChange

    reasons = plain.model_copy(
        update={"changes": (FieldChange(field="review_reasons", old=None, new="x"),)}
    )
    assert update_facts(reasons).needs_review is True


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_update_facts_agree_with_the_marks_in_the_note(lang: Lang) -> None:
    from advisory_runbook.events import FieldChange

    plain = update_event()
    cases = [
        (plain, False),
        (plain.model_copy(update={"review_note": "look"}), True),
        (
            update_event(advisory("GHSA-aaaa-bbbb-cccc", text=TEXT_A, reasons=("no cve id yet",))),
            True,
        ),
        (
            plain.model_copy(
                update={"changes": (FieldChange(field="review_reasons", old=None, new="x"),)}
            ),
            True,
        ),
    ]
    for event, expected in cases:
        text = update_module.build_update(event, lang)
        assert update_facts(event).needs_review is expected
        assert _has_mark(text, lang) is expected
