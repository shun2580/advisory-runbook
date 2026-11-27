"""Builders and a fake skill for the tests of the runbook wiring (no ``claude`` is started).

``FakeClaude`` stands where ``claude.run_claude`` stands. At the moment it is called it looks at
the folder it is given (what is in it, the text of ``input.json``), keeps what it was handed, and
answers from a function, by default with a valid output for every CVE that was handed in.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from advisory_runbook.events import (
    AdvisoryUpdate,
    EndingSeries,
    FieldChange,
    NewCve,
    NewRelease,
    Report,
    SeriesStatus,
)
from advisory_runbook.models import Advisory, Product
from advisory_runbook.runbook import markdown as markdown_module
from advisory_runbook.runbook import update as update_module
from advisory_runbook.runbook.claude import ClaudeConfig, ClaudeError, ClaudeResult, RunRecord
from advisory_runbook.runbook.pipeline import Components
from tests.factories import advisory, release
from tests.output_samples import cve_entry, document

NOW = datetime(2026, 11, 27, 13, 30, tzinfo=UTC)
PLUGIN_DIR = Path(__file__).resolve().parents[1] / "plugin"
RULES_DIR = PLUGIN_DIR / "skills" / "advisory-runbook" / "references"

SERIES = SeriesStatus(
    series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
)

TEXT_A = "The module crashes when the directive is on.\nOnly the cache is affected."
TEXT_B = "A request with a long header can read memory."


def release_event(
    *advisories: Advisory, product: Product = Product.NGINX, version: str = "1.2.4"
) -> NewRelease:
    return NewRelease(
        product=product,
        release=release(version, product=product, advisories=advisories),
        advisories=advisories,
        series=SERIES,
    )


def cve_event(adv: Advisory, *, versions: tuple[str, ...] = ("1.2.3",)) -> NewCve:
    return NewCve(product=adv.product, advisory=adv, release_versions=versions, series=(SERIES,))


def update_event(adv: Advisory | None = None) -> AdvisoryUpdate:
    adv = adv or advisory("CVE-2026-100001", text=TEXT_A)
    return AdvisoryUpdate(
        product=adv.product,
        advisory=adv,
        changes=(FieldChange(field="severity", old="high", new="critical"),),
        release_versions=("1.2.4",),
        series=(SERIES,),
    )


def report_of(
    *events: NewRelease | NewCve | AdvisoryUpdate, ending: Sequence[EndingSeries] = ()
) -> Report:
    return Report(
        mode="check",
        generated_at=NOW,
        today=date(2026, 11, 27),
        exit_code=0,
        state_written=False,
        products={},
        events=tuple(events),
        ending_series=tuple(ending),
    )


def fake_record() -> RunRecord:
    return RunRecord(
        started_at="2026-11-27T13:30:00Z",
        claude_version="fake",
        cwd="",
        args=(),
        env_names=(),
        exit_code=0,
        timed_out=False,
        duration_seconds=0.0,
        stdout="",
        stderr="",
    )


def listing(folder: Path) -> list[str]:
    """Every path under ``folder``, relative, sorted (folders included)."""
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


Answer = Callable[[dict[str, Any], Path], Mapping[str, Any] | ClaudeError | Exception]


def good_answer(handed: dict[str, Any], workdir: Path) -> Mapping[str, Any]:
    """A valid output for every CVE of ``input.json``: the first line of its evidence as quote."""
    entries = []
    for cve in handed["cves"]:
        text = (workdir / cve["evidence_file"]).read_text(encoding="utf-8")
        first_line = next(line for line in text.splitlines() if line.strip())
        entry = cve_entry(cve["cve_id"], quote=first_line)
        entry["evidence_urls"] = cve["urls"][:1]
        entries.append(entry)
    return document(*entries)


def fails(error: Exception) -> Answer:
    """An answer that is a failure: ``FakeClaude`` raises ``error`` when asked."""
    return lambda handed, workdir: error


class FakeClaude:
    """A stand-in for ``run_claude``. ``answers`` is one function, or one per call (in order)."""

    def __init__(self, answers: Answer | Sequence[Answer] = good_answer) -> None:
        self._answers = answers
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        workdir: Path,
        prompt: str,
        plugin_dir: Path,
        *,
        config: ClaudeConfig,
        json_schema: Mapping[str, Any],
        record_dir: Path | None,
        record_name: str,
    ) -> ClaudeResult:
        handed: dict[str, Any] = json.loads((workdir / "input.json").read_text(encoding="utf-8"))
        self.calls.append(
            {
                "workdir": workdir,
                "listing": listing(workdir),
                "input": handed,
                "prompt": prompt,
                "plugin_dir": plugin_dir,
                "config": config,
                "json_schema": json_schema,
                "record_dir": record_dir,
                "record_name": record_name,
            }
        )
        pick = self._answers
        answer_fn = pick if callable(pick) else pick[len(self.calls) - 1]
        answer = answer_fn(handed, workdir)
        if isinstance(answer, Exception):
            raise answer
        return ClaudeResult(structured_output=dict(answer), record=fake_record())


def components(claude: FakeClaude | None = None) -> Components:
    """The fake skill with the real Markdown builders."""
    return Components(
        run_claude=claude or FakeClaude(),
        render=markdown_module.build_runbook,
        render_update=update_module.build_update,
    )
