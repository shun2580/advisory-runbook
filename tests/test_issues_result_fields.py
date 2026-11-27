"""The two facts the runbook result carries for the issue: ``needs_review`` and
``unverified_commands`` (worked out when the runbook is built, not read back from the Markdown)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.runbook.pipeline import EventResult, RunbookResult
from tests.factories import advisory
from tests.issue_helpers import build
from tests.output_samples import cve_entry, document
from tests.runbook_helpers import TEXT_A, fails, release_event, update_event


def test_a_clean_runbook_has_nothing_to_review_and_no_unverified_command(tmp_path: Path) -> None:
    _, result, _ = build(tmp_path, release_event(advisory("CVE-2026-100001", text=TEXT_A)))
    r = result.results[0]
    assert (r.status, r.needs_review, r.unverified_commands) == ("success", False, 0)


def test_a_review_reason_of_the_collection_step_sets_needs_review(tmp_path: Path) -> None:
    event = release_event(advisory("CVE-2026-100001", text=TEXT_A, reasons=("unclear",)))
    _, result, _ = build(tmp_path, event)
    assert result.results[0].needs_review is True


def test_commands_outside_the_rules_are_counted(tmp_path: Path) -> None:
    def answer(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
        entry = cve_entry(handed["cves"][0]["cve_id"], quote=TEXT_A.splitlines()[0])
        entry["evidence_urls"] = handed["cves"][0]["urls"][:1]
        entry["commands"] = [
            {"command": "nginx -v", "purpose": "Show the version.", "where": "runtime"},
            {"command": "frobnicate", "purpose": "Not in the rules.", "where": "runtime"},
            {"command": "frobnicate -x", "purpose": "Not in the rules.", "where": "codebase"},
        ]
        return document(entry)

    _, result, _ = build(
        tmp_path, release_event(advisory("CVE-2026-100001", text=TEXT_A)), answer=answer
    )
    assert result.results[0].unverified_commands == 2


def test_a_failed_event_has_neither_fact(tmp_path: Path) -> None:
    event = release_event(advisory("CVE-2026-100001", text=TEXT_A, reasons=("unclear",)))
    _, result, _ = build(tmp_path, event, answer=fails(RuntimeError("boom")))
    r = result.results[0]
    assert (r.status, r.needs_review, r.unverified_commands) == ("failed", False, 0)


def test_an_update_note_has_the_facts_too(tmp_path: Path) -> None:
    _, result, _ = build(tmp_path, update_event())
    assert (result.results[0].needs_review, result.results[0].unverified_commands) == (False, 0)
    noted = update_event().model_copy(update={"review_note": "look at this"})
    _, result2, _ = build(tmp_path / "b", noted)
    assert result2.results[0].needs_review is True


def test_the_facts_are_in_the_json_and_read_back(tmp_path: Path) -> None:
    event = release_event(advisory("CVE-2026-100001", text=TEXT_A, reasons=("unclear",)))
    _, result, _ = build(tmp_path, event)
    data = json.loads(result.model_dump_json())
    assert data["results"][0]["needs_review"] is True
    assert data["results"][0]["unverified_commands"] == 0
    assert RunbookResult.model_validate_json(result.model_dump_json()) == result


def test_a_result_written_without_the_facts_is_refused(tmp_path: Path) -> None:
    """The facts have no default: a result that lacks them is not read as "nothing to review"."""
    _, result, _ = build(tmp_path, release_event(advisory("CVE-2026-100001", text=TEXT_A)))
    for name in ("needs_review", "unverified_commands"):
        data = json.loads(result.model_dump_json())
        del data["results"][0][name]
        with pytest.raises(ValueError, match=name):
            RunbookResult.model_validate_json(json.dumps(data))


def test_a_failure_cannot_carry_review_facts() -> None:
    base: dict[str, Any] = {
        "index": 0,
        "kind": "new_release",
        "product": "nginx",
        "event_key": "nginx:release:1.2.4",
        "subject": "1.2.4",
        "status": "failed",
        "stage": "claude",
        "reason": "boom",
        "needs_review": False,
        "unverified_commands": 0,
    }
    EventResult.model_validate_json(json.dumps(base))
    with pytest.raises(ValueError):
        EventResult.model_validate_json(json.dumps({**base, "needs_review": True}))
    with pytest.raises(ValueError):
        EventResult.model_validate_json(json.dumps({**base, "unverified_commands": 1}))
