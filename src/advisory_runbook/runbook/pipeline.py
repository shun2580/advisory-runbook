"""Build the runbooks of one run report, event by event.

For each event of the report (see ``docs/runbook-wiring.md`` for where this is called from):

* ``new_release`` / ``new_cve``: prepare the input folder (``inputs``) -> run the skill
  (``claude.run_claude``) -> validate its output (``validate``) -> build the Markdown
  (``markdown.build_runbook``) -> write ``<out_dir>/<product>-<version>.md``.
* ``advisory_update``: a short Markdown of what changed, from the report alone (the skill is
  not used) -> ``<out_dir>/<product>-<advisory id>-update.md``.

One event failing never stops the others: the failure is recorded (the stage and a one-line
reason) and the next event is processed. Nothing is retried. The result lists every event, in
the order of the report; ``RunbookResult.exit_code`` is non-zero when any event failed.

Nothing is read from the state file and nothing is written to it: marking an advisory as
processed is not done here.

The components that do the work (the skill, the Markdown builders) are passed in
(``Components``) so that a test can put a fake in their place; ``default_components`` is the
real set.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel, ConfigDict, model_validator

from advisory_runbook.events import (
    AdvisoryUpdate,
    EndingSeries,
    NewCve,
    NewRelease,
    Report,
)
from advisory_runbook.models import Product
from advisory_runbook.runbook import claude as claude_module
from advisory_runbook.runbook import markdown as markdown_module
from advisory_runbook.runbook.claude import ClaudeConfig, ClaudeError, ClaudeResult
from advisory_runbook.runbook.inputs import PROMPT, InputError, event_version, prepare_input
from advisory_runbook.runbook.output import RunbookOutput, output_json_schema
from advisory_runbook.runbook.review import review_facts, update_facts
from advisory_runbook.runbook.rules import RuleSet
from advisory_runbook.runbook.validate import Invalid, Valid, validate_for_input

Lang = Literal["ja", "en"]
Stage = Literal["input", "claude", "validate", "render", "output"]

RESULT_SCHEMA_VERSION: Final = 1

# Exit codes of ``python -m advisory_runbook runbook`` (also in docs/runbook-wiring.md). They do
# not overlap with the ones of ``check`` / ``release`` (0, 2, 3, 64).
EXIT_OK = 0  # every event of the report has its Markdown
EXIT_EVENT_FAILED = 4  # at least one event failed; the Markdown of the others was written
EXIT_BAD_INPUT = 5  # the report (or the plugin / rule files) could not be read; nothing was built

#: Default wall-clock limit for one call of the skill, in seconds (the skill component's own).
DEFAULT_TIMEOUT_S: Final[float] = claude_module.DEFAULT_TIMEOUT_SECONDS

_NAME_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------------------
# the components, so that a test can replace them
# ---------------------------------------------------------------------------


class RunClaude(Protocol):
    """``claude.run_claude``: run the skill once in ``workdir``; raise ``ClaudeError``."""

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
    ) -> ClaudeResult: ...


class Render(Protocol):
    """``markdown.build_runbook``: the runbook of one validated event."""

    def __call__(
        self,
        event: NewRelease | NewCve,
        ending_series: Sequence[EndingSeries],
        rules: RuleSet,
        output: RunbookOutput,
        *,
        lang: Lang,
        generated_at: str,
    ) -> str: ...


RenderUpdate = Callable[[AdvisoryUpdate, Lang], str]


@dataclass(frozen=True)
class Components:
    run_claude: RunClaude
    render: Render
    render_update: RenderUpdate


def default_components() -> Components:
    """The real skill call and the real Markdown builders."""
    from advisory_runbook.runbook import update as update_module

    return Components(
        run_claude=claude_module.run_claude,
        render=markdown_module.build_runbook,
        render_update=update_module.build_update,
    )


# ---------------------------------------------------------------------------
# result
# ---------------------------------------------------------------------------


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class SkippedItem(_Out):
    """An advisory that was not handed to the skill (it has no text or no CVE id)."""

    advisory_id: str
    reasons: tuple[str, ...]


class EventResult(_Out):
    """How one event went. ``success``: ``markdown_path`` is set. ``failed``: ``stage`` and a
    one-line ``reason`` are set and there is no Markdown for this event in this run."""

    index: int
    kind: Literal["new_release", "new_cve", "advisory_update"]
    product: Product
    #: Who the event is, stable across runs: ``<product>:release:<version>``,
    #: ``<product>:cve:<advisory id>`` or ``<product>:update:<advisory id>``. It is the key
    #: that ties a result to its event (and, later, to what is recorded as processed).
    event_key: str
    #: The release version(s) for a release / new CVE, the advisory id for an update.
    subject: str
    status: Literal["success", "failed"]
    markdown_path: str | None = None
    stage: Stage | None = None
    reason: str | None = None
    #: ``False`` when the skill was not run: an update, or nothing could be handed to it.
    claude_called: bool = False
    skipped: tuple[SkippedItem, ...] = ()
    #: Whether the Markdown holds anything to review (see ``review.review_facts``), known when
    #: the runbook is built. Always ``False`` for a failed event (there is no Markdown). Both
    #: facts are required: a result without them is refused, not read as "nothing to review".
    needs_review: bool
    #: How many commands in the Markdown are not in the rule files (marked as unverified there).
    unverified_commands: int

    @model_validator(mode="after")
    def _consistent(self) -> EventResult:
        if self.status == "success":
            if self.markdown_path is None or self.stage is not None or self.reason is not None:
                raise ValueError("a success has a markdown_path and no stage or reason")
        elif self.markdown_path is not None or self.stage is None or not self.reason:
            raise ValueError("a failure has a stage and a reason and no markdown_path")
        elif self.needs_review or self.unverified_commands:
            raise ValueError("a failure has no Markdown to review")
        elif "\n" in self.reason:
            raise ValueError("the reason is one line")
        return self


class RunbookResult(_Out):
    """The whole result: one entry per event of the report, in the report's order."""

    schema_version: Literal[1] = RESULT_SCHEMA_VERSION
    lang: Lang
    exit_code: int
    results: tuple[EventResult, ...]

    @property
    def failed(self) -> tuple[EventResult, ...]:
        return tuple(r for r in self.results if r.status == "failed")


# ---------------------------------------------------------------------------
# one event
# ---------------------------------------------------------------------------


class _Failure(Exception):
    """A stage failed; ``reason`` is one line."""

    def __init__(self, stage: Stage, reason: str) -> None:
        reason = " ".join(reason.split()) or "failed"
        super().__init__(reason)
        self.stage: Stage = stage
        self.reason = reason


def _one_line(exc: BaseException) -> str:
    text = " ".join(str(exc).split())
    name = type(exc).__name__
    return f"{name}: {text}" if text else name


def _stem(event: NewRelease | NewCve | AdvisoryUpdate) -> str:
    """The file name without ``.md``: ``<product>-<version>``; for a CVE or an update, the
    advisory id stands for the version (they have no single release)."""

    def safe(text: str) -> str:
        return _NAME_UNSAFE_RE.sub("_", text).strip("._") or "unnamed"

    product = event.product.value
    if isinstance(event, NewRelease):
        return f"{product}-{safe(event.release.version)}"
    if isinstance(event, NewCve):
        return f"{product}-{safe(event.advisory.advisory_id)}"
    return f"{product}-{safe(event.advisory.advisory_id)}-update"


def event_key(event: NewRelease | NewCve | AdvisoryUpdate) -> str:
    """Who the event is, stable across runs (see ``EventResult.event_key``)."""
    product = event.product.value
    if isinstance(event, NewRelease):
        return f"{product}:release:{event.release.version}"
    if isinstance(event, NewCve):
        return f"{product}:cve:{event.advisory.advisory_id}"
    return f"{product}:update:{event.advisory.advisory_id}"


def _subject(event: NewRelease | NewCve | AdvisoryUpdate) -> str:
    if isinstance(event, AdvisoryUpdate):
        return event.advisory.advisory_id
    return event_version(event)


def _generated_at(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise _Failure("output", f"could not write {path}: {_one_line(exc)}") from exc


@dataclass
class _Trace:
    """What is known about an event when a stage fails (the result keeps it)."""

    claude_called: bool = False
    skipped: tuple[SkippedItem, ...] = ()
    needs_review: bool = False
    unverified_commands: int = 0


@dataclass(frozen=True)
class _Settings:
    lang: Lang
    timeout_s: float
    plugin_dir: Path
    record_dir: Path | None
    rules: RuleSet
    ending_series: tuple[EndingSeries, ...]
    generated_at: str
    components: Components


def _skill_output(
    event: NewRelease | NewCve, stem: str, cfg: _Settings, trace: _Trace
) -> RunbookOutput:
    """Prepare the input, run the skill, validate; return the validated output."""
    with tempfile.TemporaryDirectory(prefix="advisory-runbook-") as tmp:
        workdir = Path(tmp)
        try:
            prepared = prepare_input(event, workdir, cfg.lang)
        except (InputError, OSError, ValueError) as exc:
            raise _Failure("input", _one_line(exc)) from exc
        trace.skipped = tuple(
            SkippedItem(advisory_id=s.advisory_id, reasons=s.reasons) for s in prepared.skipped
        )
        if not prepared.has_cves:
            # Nothing can be handed to the skill (no advisory has both a text and a CVE id).
            # The runbook is still built; it lists these advisories as needing review.
            return RunbookOutput(cves=())
        record_dir = cfg.record_dir
        trace.claude_called = True
        try:
            if record_dir is not None:
                record_dir.mkdir(parents=True, exist_ok=True)
            result = cfg.components.run_claude(
                workdir,
                PROMPT,
                cfg.plugin_dir,
                config=ClaudeConfig(timeout_seconds=cfg.timeout_s),
                json_schema=json.loads(output_json_schema()),
                record_dir=record_dir,
                record_name=stem,
            )
        except ClaudeError as exc:
            raise _Failure("claude", exc.reason) from exc
        except Exception as exc:  # a broken component must not stop the other events
            raise _Failure("claude", _one_line(exc)) from exc
        raw = json.dumps(result.structured_output, ensure_ascii=False)
    verdict = validate_for_input(prepared.claude_in, raw)
    if isinstance(verdict, Invalid):
        raise _Failure("validate", str(verdict))
    assert isinstance(verdict, Valid)
    return verdict.output


def _runbook_markdown(event: NewRelease | NewCve, stem: str, cfg: _Settings, trace: _Trace) -> str:
    output = _skill_output(event, stem, cfg, trace)
    try:
        text = cfg.components.render(
            event,
            cfg.ending_series,
            cfg.rules,
            output,
            lang=cfg.lang,
            generated_at=cfg.generated_at,
        )
    except Exception as exc:
        raise _Failure("render", _one_line(exc)) from exc
    try:
        facts = review_facts(event, output, cfg.rules)
    except Exception as exc:
        raise _Failure("render", _one_line(exc)) from exc
    trace.needs_review = facts.needs_review
    trace.unverified_commands = facts.unverified_commands
    return text


def _update_markdown(event: AdvisoryUpdate, cfg: _Settings, trace: _Trace) -> str:
    try:
        text = cfg.components.render_update(event, cfg.lang)
        trace.needs_review = update_facts(event).needs_review
    except Exception as exc:
        raise _Failure("render", _one_line(exc)) from exc
    return text


def _process(
    index: int,
    event: NewRelease | NewCve | AdvisoryUpdate,
    path: Path,
    stem: str,
    cfg: _Settings,
) -> EventResult:
    base: dict[str, Any] = {
        "index": index,
        "kind": event.kind,
        "product": event.product,
        "event_key": event_key(event),
        "subject": _subject(event),
    }
    trace = _Trace()
    try:
        if isinstance(event, AdvisoryUpdate):
            text = _update_markdown(event, cfg, trace)
        else:
            text = _runbook_markdown(event, stem, cfg, trace)
        _write(path, text)
    except _Failure as failure:
        return EventResult(
            **base,
            status="failed",
            stage=failure.stage,
            reason=failure.reason,
            claude_called=trace.claude_called,
            skipped=trace.skipped,
            needs_review=False,
            unverified_commands=0,
        )
    return EventResult(
        **base,
        status="success",
        markdown_path=str(path),
        claude_called=trace.claude_called,
        skipped=trace.skipped,
        needs_review=trace.needs_review,
        unverified_commands=trace.unverified_commands,
    )


# ---------------------------------------------------------------------------
# the whole report
# ---------------------------------------------------------------------------


def run_runbook(
    report: Report,
    *,
    out_dir: Path,
    lang: Lang,
    plugin_dir: Path,
    rules: RuleSet,
    components: Components,
    now: datetime,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    record_dir: Path | None = None,
) -> RunbookResult:
    """Build the runbook of every event of ``report`` into ``out_dir``.

    ``now`` is the one value that differs between runs (written once, as the last line of a
    runbook); the same report and the same skill output give the same Markdown for a given
    ``now``. Raises nothing for a failing event: it is in the result.
    """
    cfg = _Settings(
        lang=lang,
        timeout_s=timeout_s,
        plugin_dir=plugin_dir.resolve(),
        record_dir=record_dir,
        rules=rules,
        ending_series=report.ending_series,
        generated_at=_generated_at(now),
        components=components,
    )
    used: set[str] = set()
    results: list[EventResult] = []
    for index, event in enumerate(report.events):
        stem = _unique(_stem(event), used)
        path = out_dir / f"{stem}.md"
        try:
            results.append(_process(index, event, path, stem, cfg))
        except Exception as exc:  # last resort: still one failed event, not a dead run
            results.append(
                EventResult(
                    index=index,
                    kind=event.kind,
                    product=event.product,
                    event_key=event_key(event),
                    subject=_subject(event),
                    status="failed",
                    stage="render",
                    reason=_one_line(exc),
                    needs_review=False,
                    unverified_commands=0,
                )
            )
    exit_code = EXIT_EVENT_FAILED if any(r.status == "failed" for r in results) else EXIT_OK
    return RunbookResult(lang=lang, exit_code=exit_code, results=tuple(results))


def _unique(stem: str, used: set[str]) -> str:
    """A name not used yet in this run (a second event with the same name gets ``-2``...)."""
    name, n = stem, 1
    while name in used:
        n += 1
        name = f"{stem}-{n}"
    used.add(name)
    return name
