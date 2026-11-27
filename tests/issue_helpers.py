"""Build a report and the result of the runbook for it, for the tests of the issue step."""

from __future__ import annotations

from pathlib import Path

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease, Report
from advisory_runbook.runbook.pipeline import Lang, RunbookResult, run_runbook
from advisory_runbook.runbook.rules import load_rules
from tests.runbook_helpers import (
    NOW,
    PLUGIN_DIR,
    RULES_DIR,
    Answer,
    FakeClaude,
    components,
    report_of,
)

RULES = load_rules(RULES_DIR)


def build(
    tmp_path: Path,
    *events: NewRelease | NewCve | AdvisoryUpdate,
    answer: Answer | None = None,
    lang: Lang = "ja",
) -> tuple[Report, RunbookResult, FakeClaude]:
    """Run the runbook step with a fake skill and return the report, its result and the fake."""
    claude = FakeClaude(answer) if answer is not None else FakeClaude()
    report = report_of(*events)
    result = run_runbook(
        report,
        out_dir=tmp_path / "out",
        lang=lang,
        plugin_dir=PLUGIN_DIR,
        rules=RULES,
        components=components(claude),
        now=NOW,
    )
    return report, result, claude
