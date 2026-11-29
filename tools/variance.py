"""Count how much the runbook skill's answers differ between repeated runs of one input.

The input is a folder written by ``tools/variance_run.py`` (one folder per run, see
``docs/variance.md``): for each run, the result of ``python -m advisory_runbook runbook``, the
record of the ``claude -p`` call and the Markdown. For every product release and every CVE in it
the tool counts, run by run:

* whether the run passed the validation and, if not, which checks failed and why;
* the number of ``conditions`` and the set of their ``quote`` texts;
* ``needs_review``;
* the number of ``check_items`` for the repository (``codebase``) and the running environment
  (``runtime``);
* the set of ``commands`` and how many of them are marked as unverified (not in the rule files);
* how the ``criteria`` verdicts divide (not applicable / applicable / needs review);
* how long the call took.

It then says where the runs differ. Everything is counted by this program, never by eye.

Nothing is guessed. A figure that cannot be read (the file is missing, the field has another
type, the run failed before the skill answered) is shown as "無し" (``null`` in the JSON) and the
reason is listed under ``problems``. A run that failed is still a row of the table, with the
reason it failed.

``python -m tools.variance --root <folder> [--md-out FILE] [--json-out FILE]`` writes the two
forms of the same tables; without an output option the Markdown goes to the standard output.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from advisory_runbook.models import Product
from advisory_runbook.runbook.rules import RuleSet, load_rules, normalize_command
from advisory_runbook.runbook.validate import normalize_text

SCHEMA_VERSION: Final = 1
DEFAULT_EXPECTED_RUNS: Final = 3
ABSENT: Final = "無し"

#: ``<product>-<version>-r<run number>``: the name of the folder of one run.
RUN_DIR_RE: Final = re.compile(r"^(?P<product>[a-z]+)-(?P<version>.+)-r(?P<run>[0-9]+)$")
#: The older folder name (``run1``): the product and version are then read from the result.
OLD_RUN_DIR_RE: Final = re.compile(r"^run(?P<run>[0-9]+)$")
#: ``check 3: ...`` as ``validate.Invalid`` writes each failed check (joined by ``; ``).
_CHECK_RE: Final = re.compile(r"(?:^|; )check (?P<n>[1-6]): ")

#: The result of the runbook command, then the older name of the same file.
RESULT_FILES: Final = ("result.json", "cli_stdout.txt")
TIME_FILES: Final = ("time.json", "cli_time.txt")
OUTPUT_FILES: Final = ("output.json", "output.structured_output.json")
RECORD_DIR: Final = "record"

VERDICTS: Final = ("not_applicable", "applicable", "needs_review")
VERDICT_LABELS: Final = {
    "not_applicable": "対象外",
    "applicable": "該当",
    "needs_review": "要確認",
    "other": "その他",
}
#: Stages after which no answer of the skill was accepted, so none is counted.
NO_ANSWER_STAGES: Final = ("input", "claude")

#: The measures that are compared between runs, in the order of the tables.
MEASURES: Final = (
    ("conditions", "conditions の数"),
    ("quotes", "quote の集合"),
    ("needs_review", "needs_review"),
    ("codebase_items", "check_items の codebase の数"),
    ("runtime_items", "check_items の runtime の数"),
    ("commands", "commands の集合"),
    ("unverified_commands", "未検証のコマンドの数"),
    ("verdicts", "criteria の verdict の内訳"),
)
_SET_MEASURES: Final = ("quotes", "commands")


# ---------------------------------------------------------------------------
# what is counted
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CveCount:
    """What one run said about one CVE. ``None`` is a figure that could not be read."""

    cve_id: str
    conditions: int | None
    quotes: tuple[str, ...] | None
    needs_review: bool | None
    codebase_items: int | None
    runtime_items: int | None
    commands: tuple[str, ...] | None
    unverified_commands: int | None
    verdicts: dict[str, int] | None


@dataclass(frozen=True)
class RunCount:
    """One run (one folder): how it ended and what each CVE of its answer holds."""

    group: str
    product: str
    version: str
    run: int
    folder: str
    #: ``success``: the runbook was built. ``failed``: an event failed (see ``stage``).
    #: ``no_result``: the result file is missing or unreadable, so nothing is known of the end.
    status: str
    stage: str | None
    reason: str | None
    failed_checks: tuple[int, ...]
    exit_code: int | None
    timed_out: bool | None
    claude_failure: str | None
    duration_seconds: float | None
    wall_seconds: float | None
    output_source: str | None
    result_unverified_commands: int | None
    unverified_commands: int | None
    cves: tuple[CveCount, ...]
    problems: tuple[str, ...]


# ---------------------------------------------------------------------------
# reading one run folder
# ---------------------------------------------------------------------------


def _read_json(path: Path) -> tuple[Any, str | None]:
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except OSError as exc:
        return None, f"{path.name}: cannot be read ({type(exc).__name__})"
    except ValueError:
        return None, f"{path.name}: is not JSON"


def _first_existing(folder: Path, names: tuple[str, ...]) -> Path | None:
    for name in names:
        path = folder / name
        if path.is_file():
            return path
    return None


def _as_list(value: Any) -> list[Any] | None:
    return value if isinstance(value, list) else None


def _as_dict(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _as_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _as_seconds(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _failed_checks(reason: str | None) -> tuple[int, ...]:
    if reason is None:
        return ()
    return tuple(sorted({int(m.group("n")) for m in _CHECK_RE.finditer(reason)}))


def _wall_seconds(folder: Path, problems: list[str]) -> float | None:
    path = _first_existing(folder, TIME_FILES)
    if path is None:
        return None
    if path.suffix == ".json":
        data, problem = _read_json(path)
        if problem:
            problems.append(problem)
            return None
        document = _as_dict(data)
        seconds = _as_seconds(document.get("wall_seconds")) if document else None
        if seconds is None:
            problems.append(f"{path.name}: has no wall_seconds")
        return seconds
    # the older text form: "start 2026-11-27 14:21:25" ... "end 2026-11-27 14:22:00"
    stamps: dict[str, datetime] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        label, _, rest = line.partition(" ")
        if label in ("start", "end"):
            try:
                stamps[label] = datetime.strptime(rest.strip(), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
    if "start" in stamps and "end" in stamps:
        return (stamps["end"] - stamps["start"]).total_seconds()
    problems.append(f"{path.name}: has no readable start and end")
    return None


def _record_facts(
    folder: Path, problems: list[str]
) -> tuple[float | None, bool | None, str | None, Path | None]:
    """The duration, the time-out flag and the failure of the ``claude`` call, and its stream."""
    record_dir = folder / RECORD_DIR
    if not record_dir.is_dir():
        return None, None, None, None
    metas = sorted(p for p in record_dir.glob("*.json") if p.is_file())
    streams = sorted(record_dir.glob("*.stream.jsonl"))
    stream = streams[0] if len(streams) == 1 else None
    if len(streams) > 1:
        problems.append(f"{RECORD_DIR}: {len(streams)} stream files (one expected)")
    if len(metas) != 1:
        if metas:
            problems.append(f"{RECORD_DIR}: {len(metas)} record files (one expected)")
        return None, None, None, stream
    data, problem = _read_json(metas[0])
    facts = _as_dict(data)
    if problem or facts is None:
        problems.append(problem or f"{metas[0].name}: is not an object")
        return None, None, None, stream
    timed_out = facts.get("timed_out")
    failure = facts.get("failure")
    return (
        _as_seconds(facts.get("duration_seconds")),
        timed_out if isinstance(timed_out, bool) else None,
        failure if isinstance(failure, str) else None,
        stream,
    )


def _answer_from_stream(stream: Path, problems: list[str]) -> dict[str, Any] | None:
    """The ``structured_output`` of the last ``result`` message: what the check was given."""
    found: dict[str, Any] | None = None
    seen_result = False
    for line in stream.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and message.get("type") == "result":
            seen_result = True
            found = _as_dict(message.get("structured_output"))
    if found is None:
        problems.append(
            f"{stream.name}: "
            + ("the result has no structured_output" if seen_result else "has no result message")
        )
    return found


def _read_answer(
    folder: Path, stream: Path | None, problems: list[str]
) -> tuple[dict[str, Any] | None, str | None]:
    """The skill's answer as a dict and where it came from (``file`` or ``stream``)."""
    path = _first_existing(folder, OUTPUT_FILES)
    if path is not None:
        data, problem = _read_json(path)
        answer = _as_dict(data)
        if problem or answer is None:
            problems.append(problem or f"{path.name}: is not an object")
            return None, None
        return answer, "file"
    if stream is None:
        problems.append("no answer: there is no output file and no stream in the record")
        return None, None
    answer = _answer_from_stream(stream, problems)
    return answer, ("stream" if answer is not None else None)


def count_cve(entry: dict[str, Any], product: str, rules: RuleSet | None) -> CveCount:
    """Count one CVE entry of the skill's answer. A field that cannot be read stays ``None``."""
    cve_id = str(entry["cve_id"])
    conditions = _as_list(entry.get("conditions"))
    quotes: tuple[str, ...] | None = None
    if conditions is not None:
        texts = [
            normalize_text(c["quote"])
            for c in conditions
            if isinstance(c, dict) and isinstance(c.get("quote"), str)
        ]
        quotes = tuple(sorted(set(texts)))
    review = entry.get("needs_review")
    items = _as_dict(entry.get("check_items")) or {}
    codebase = _as_list(items.get("codebase"))
    runtime = _as_list(items.get("runtime"))
    commands = _as_list(entry.get("commands"))
    command_set: tuple[str, ...] | None = None
    unverified: int | None = None
    if commands is not None:
        raw = [
            c["command"]
            for c in commands
            if isinstance(c, dict) and isinstance(c.get("command"), str)
        ]
        command_set = tuple(sorted({normalize_command(c) for c in raw}))
        if rules is not None and product in {p.value for p in Product}:
            unverified = len(rules.unverified(Product(product), raw))
    criteria = _as_list(entry.get("criteria"))
    verdicts: dict[str, int] | None = None
    if criteria is not None:
        tally = Counter(
            c["verdict"] if isinstance(c, dict) and c.get("verdict") in VERDICTS else "other"
            for c in criteria
        )
        verdicts = {name: tally.get(name, 0) for name in (*VERDICTS, "other")}
    return CveCount(
        cve_id=cve_id,
        conditions=None if conditions is None else len(conditions),
        quotes=quotes,
        needs_review=review if isinstance(review, bool) else None,
        codebase_items=None if codebase is None else len(codebase),
        runtime_items=None if runtime is None else len(runtime),
        commands=command_set,
        unverified_commands=unverified,
        verdicts=verdicts,
    )


def _count_answer(
    answer: dict[str, Any], product: str, rules: RuleSet | None, problems: list[str]
) -> tuple[CveCount, ...]:
    cves = _as_list(answer.get("cves"))
    if cves is None:
        problems.append("the answer has no cves list")
        return ()
    counted: dict[str, CveCount] = {}
    for position, entry in enumerate(cves, start=1):
        if not isinstance(entry, dict) or not isinstance(entry.get("cve_id"), str):
            problems.append(f"cves[{position}]: has no cve_id, not counted")
            continue
        if entry["cve_id"] in counted:
            problems.append(f"{entry['cve_id']}: given more than once, the first is counted")
            continue
        counted[entry["cve_id"]] = count_cve(entry, product, rules)
    return tuple(counted[k] for k in sorted(counted))


def _identify(folder: Path) -> tuple[str, str, int] | None:
    """The product, the version and the run number of a run folder, from its name (or, for the
    older ``run<N>`` name, from the product and subject of the result). ``None``: not a run."""
    named = RUN_DIR_RE.match(folder.name)
    if named is not None:
        return named.group("product"), named.group("version"), int(named.group("run"))
    old = OLD_RUN_DIR_RE.match(folder.name)
    path = _first_existing(folder, RESULT_FILES)
    if old is None or path is None:
        return None
    data, _ = _read_json(path)
    document = _as_dict(data)
    results = _as_list(document.get("results")) if document else None
    first = _as_dict(results[0]) if results else None
    if first is None:
        return None
    product, subject = first.get("product"), first.get("subject")
    if isinstance(product, str) and isinstance(subject, str):
        return product, subject, int(old.group("run"))
    return None


def read_run(folder: Path, rules: RuleSet | None = None) -> RunCount:
    """Count one run folder (see ``docs/variance.md`` for what it holds)."""
    problems: list[str] = []
    identity = _identify(folder)
    if identity is None:
        raise ValueError(f"not a run folder (<product>-<version>-r<N>): {folder.name}")
    product, version, run = identity

    result_path = _first_existing(folder, RESULT_FILES)
    event: dict[str, Any] | None = None
    exit_code: int | None = None
    if result_path is None:
        problems.append("the result file is missing")
    else:
        data, problem = _read_json(result_path)
        document = _as_dict(data)
        results = _as_list(document.get("results")) if document else None
        if problem or document is None or results is None:
            problems.append(problem or f"{result_path.name}: has no results list")
        elif len(results) != 1 or _as_dict(results[0]) is None:
            problems.append(f"{result_path.name}: {len(results)} results (one expected)")
        else:
            event = _as_dict(results[0])
            exit_code = _as_int(document.get("exit_code"))
            if event is not None and (event.get("product"), event.get("subject")) != (
                product,
                version,
            ):
                problems.append(
                    f"{result_path.name}: is for {event.get('product')} {event.get('subject')}, "
                    f"the folder name says {product} {version}"
                )

    duration, timed_out, claude_failure, stream = _record_facts(folder, problems)
    wall = _wall_seconds(folder, problems)

    status = "no_result"
    stage: str | None = None
    reason: str | None = None
    result_unverified: int | None = None
    if event is not None:
        raw_status = event.get("status")
        stage = event.get("stage") if isinstance(event.get("stage"), str) else None
        reason = event.get("reason") if isinstance(event.get("reason"), str) else None
        if raw_status == "success":
            status = "success"
            result_unverified = _as_int(event.get("unverified_commands"))
        elif raw_status == "failed":
            status = "failed"
        else:
            problems.append(f"the result's status is {raw_status!r}")

    cves: tuple[CveCount, ...] = ()
    output_source: str | None = None
    if status == "success" or (status == "failed" and stage not in NO_ANSWER_STAGES):
        answer, output_source = _read_answer(folder, stream, problems)
        if answer is not None:
            cves = _count_answer(answer, product, rules, problems)
    elif status == "failed":
        problems.append(f"the skill's answer is not counted: the run failed at stage {stage}")
    else:
        # no result: the end of the run is unknown, but an answer that was recorded is counted
        answer, output_source = _read_answer(folder, stream, problems)
        if answer is not None:
            cves = _count_answer(answer, product, rules, problems)

    unverified_total: int | None = None
    if cves and all(c.unverified_commands is not None for c in cves):
        unverified_total = sum(c.unverified_commands or 0 for c in cves)
        if result_unverified is not None and result_unverified != unverified_total:
            problems.append(
                f"unverified commands: {unverified_total} counted here, "
                f"{result_unverified} in the result"
            )

    return RunCount(
        group=f"{product}-{version}",
        product=product,
        version=version,
        run=run,
        folder=folder.name,
        status=status,
        stage=stage,
        reason=reason,
        failed_checks=_failed_checks(reason) if stage == "validate" else (),
        exit_code=exit_code,
        timed_out=timed_out,
        claude_failure=claude_failure,
        duration_seconds=duration,
        wall_seconds=wall,
        output_source=output_source,
        result_unverified_commands=result_unverified,
        unverified_commands=unverified_total,
        cves=cves,
        problems=tuple(problems),
    )


def read_runs(root: Path, rules: RuleSet | None = None) -> list[RunCount]:
    """Every run folder under ``root``, ordered by product, version and run number."""
    runs = [
        read_run(p, rules)
        for p in sorted(root.iterdir())
        if p.is_dir() and _identify(p) is not None
    ]
    return sorted(runs, key=lambda r: (r.group, r.run))


# ---------------------------------------------------------------------------
# comparing the runs of one input
# ---------------------------------------------------------------------------


def _measure(count: CveCount, name: str) -> Any:
    value = getattr(count, name)
    return list(value) if isinstance(value, tuple) else value


def compare_measure(per_run: dict[int, CveCount | None], name: str) -> dict[str, Any]:
    """Compare one measure over the runs that have a figure for it.

    ``same`` is true when every run with a figure has the same one, false when two differ, and
    ``null`` when fewer than two runs have a figure (nothing to compare). Runs without a figure
    are listed in ``missing_runs``; they are never counted as equal to anything. For a set
    measure ``only_in`` lists each element that is not in every compared run, with the runs that
    have it (an element one run produced and another did not).
    """
    values: dict[int, Any] = {}
    for run, count in per_run.items():
        if count is None:
            continue
        value = _measure(count, name)
        if value is not None:
            values[run] = value
    missing = sorted(set(per_run) - set(values))
    distinct = {json.dumps(v, sort_keys=True, ensure_ascii=False) for v in values.values()}
    same: bool | None = None if len(values) < 2 else len(distinct) == 1
    out: dict[str, Any] = {
        "same": same,
        "values": {str(r): values[r] for r in sorted(values)},
        "missing_runs": missing,
    }
    if name in _SET_MEASURES:
        everything = sorted({item for v in values.values() for item in v})
        out["only_in"] = [
            {"item": item, "runs": sorted(r for r, v in values.items() if item in v)}
            for item in everything
            if any(item not in v for v in values.values())
        ]
    return out


def compare_validation(runs: list[RunCount]) -> dict[str, Any]:
    """Compare how the runs ended: the status and the numbers of the failed checks."""
    ends = {r.run: (r.status, r.stage, list(r.failed_checks)) for r in runs}
    distinct = {json.dumps(v) for v in ends.values()}
    return {
        "same": None if len(ends) < 2 else len(distinct) == 1,
        "values": {
            str(r): {"status": s, "stage": st, "failed_checks": fc}
            for r, (s, st, fc) in sorted(ends.items())
        },
    }


def build_groups(runs: list[RunCount], expected_runs: int) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for name in sorted({r.group for r in runs}):
        members = sorted((r for r in runs if r.group == name), key=lambda r: r.run)
        numbers = [r.run for r in members]
        cve_ids = sorted({c.cve_id for r in members for c in r.cves})
        cves: list[dict[str, Any]] = []
        for cve_id in cve_ids:
            per_run: dict[int, CveCount | None] = {
                r.run: next((c for c in r.cves if c.cve_id == cve_id), None) for r in members
            }
            cves.append(
                {
                    "cve_id": cve_id,
                    "per_run": {
                        str(k): None if v is None else asdict(v) for k, v in per_run.items()
                    },
                    "differences": {key: compare_measure(per_run, key) for key, _ in MEASURES},
                }
            )
        durations = [r.duration_seconds for r in members if r.duration_seconds is not None]
        groups.append(
            {
                "group": name,
                "product": members[0].product,
                "version": members[0].version,
                "runs_found": numbers,
                "runs_missing": [n for n in range(1, expected_runs + 1) if n not in numbers],
                "runs_beyond": [n for n in numbers if n > expected_runs or n < 1],
                "validation": compare_validation(members),
                "duration_seconds": (
                    {"min": min(durations), "max": max(durations)} if durations else None
                ),
                "cves": cves,
            }
        )
    return groups


def summarize(runs: list[RunCount]) -> dict[str, Any]:
    checks: Counter[int] = Counter()
    stages: Counter[str] = Counter()
    for r in runs:
        checks.update(r.failed_checks)
        if r.status == "failed" and r.stage:
            stages[r.stage] += 1
    return {
        "runs": len(runs),
        "success": sum(r.status == "success" for r in runs),
        "failed": sum(r.status == "failed" for r in runs),
        "no_result": sum(r.status == "no_result" for r in runs),
        "failed_by_stage": dict(sorted(stages.items())),
        "failed_checks": {str(k): v for k, v in sorted(checks.items())},
    }


def build_report(
    runs: list[RunCount], *, root: str, expected_runs: int = DEFAULT_EXPECTED_RUNS
) -> dict[str, Any]:
    """The whole counted result: what ``--json-out`` writes and the Markdown is made from."""
    return {
        "schema_version": SCHEMA_VERSION,
        "root": root,
        "expected_runs_per_input": expected_runs,
        "summary": summarize(runs),
        "runs": [asdict(r) for r in runs],
        "groups": build_groups(runs, expected_runs),
    }


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------

_MAX_REASON = 200


def _cell(value: Any) -> str:
    """One table cell: ``無し`` for a figure that is not there; ``|`` and newlines escaped."""
    if value is None:
        return ABSENT
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.1f}"
    return " ".join(str(value).split()).replace("|", "\\|")


def _plain(value: str) -> str:
    """Text for a list item (not a table cell): only the whitespace is made one line."""
    return " ".join(value.split())


def _short(text: str | None) -> str:
    if text is None:
        return ABSENT
    one = " ".join(text.split())
    return one if len(one) <= _MAX_REASON else one[: _MAX_REASON - 1] + "…"


def _verdict_cell(verdicts: dict[str, int] | None) -> str:
    if verdicts is None:
        return ABSENT
    text = " / ".join(f"{VERDICT_LABELS[k]} {verdicts[k]}" for k in VERDICTS)
    return text + (f" / その他 {verdicts['other']}" if verdicts["other"] else "")


def _value_cell(name: str, value: Any) -> str:
    if name == "verdicts":
        return _verdict_cell(value)
    if name in _SET_MEASURES:
        return ABSENT if value is None else f"{len(value)} 件"
    return _cell(value)


def _verdict_text(same: bool | None) -> str:
    return "比べられぬ" if same is None else ("同じ" if same else "違う")


def render_markdown(report: dict[str, Any]) -> str:
    """The tables as Markdown (the same figures as the JSON)."""
    lines: list[str] = []
    summary = report["summary"]
    lines += [
        f"# ぶれの数え(`{report['root']}`)",
        "",
        "この表は `tools/variance.py` が記録から機械的に数えたもの。`無し` は読めなかった・"
        "数えられなかった欄で、推測では埋めていない。",
        "",
        "## 概要",
        "",
        "| 回の数 | 手順書ができた | 失敗 | 結果が無い |",
        "| ---: | ---: | ---: | ---: |",
        f"| {summary['runs']} | {summary['success']} | {summary['failed']} "
        f"| {summary['no_result']} |",
        "",
    ]
    if summary["failed_by_stage"]:
        stage_text = "、".join(f"{k} {v}" for k, v in summary["failed_by_stage"].items())
        lines += [f"- 落ちた段: {stage_text}"]
    if summary["failed_checks"]:
        check_text = "、".join(f"検証 {k}: {v} 回" for k, v in summary["failed_checks"].items())
        lines += [f"- 落ちた検証: {check_text}"]
    if summary["failed_by_stage"] or summary["failed_checks"]:
        lines += [""]

    lines += [
        "## 回ごと(合否・落ちた理由・所要時間)",
        "",
        "所要時間(呼び出し)は `claude -p` の呼び出しだけ(記録の `duration_seconds`)、"
        "所要時間(全体)は `runbook` の口の開始から終了まで。",
        "",
        "| 入力 | 回 | 合否 | 落ちた段 | 落ちた検証 | 落ちた理由 | 時間切れ "
        "| 所要時間(呼び出し)秒 | 所要時間(全体)秒 |",
        "| --- | ---: | --- | --- | --- | --- | --- | ---: | ---: |",
    ]
    for r in report["runs"]:
        checks = "、".join(str(n) for n in r["failed_checks"]) if r["failed_checks"] else ABSENT
        lines.append(
            f"| {_cell(r['group'])} | {r['run']} | {_cell(r['status'])} | {_cell(r['stage'])} | "
            f"{checks} | {_cell(_short(r['reason']))} | {_cell(r['timed_out'])} | "
            f"{_cell(r['duration_seconds'])} | {_cell(r['wall_seconds'])} |"
        )
    lines.append("")

    for group in report["groups"]:
        lines += _render_group(group, report)

    problems = [(r["folder"], p) for r in report["runs"] for p in r["problems"]]
    lines += ["## 読めなかった所・食い違い", ""]
    if problems:
        lines += [f"- `{folder}`: {_plain(text)}" for folder, text in problems]
    else:
        lines += ["- 無し"]
    lines.append("")
    return "\n".join(lines)


def _render_group(group: dict[str, Any], report: dict[str, Any]) -> list[str]:
    runs = {r["run"]: r for r in report["runs"] if r["group"] == group["group"]}
    lines = [f"## {group['group']}", ""]
    found = "、".join(str(n) for n in group["runs_found"])
    lines.append(
        f"- 記録のある回: {found}(1 入力あたり {report['expected_runs_per_input']} 回の予定)"
    )
    if group["runs_missing"]:
        lines.append("- 記録の無い回: " + "、".join(str(n) for n in group["runs_missing"]))
    if group["runs_beyond"]:
        lines.append("- 予定の外の回: " + "、".join(str(n) for n in group["runs_beyond"]))
    validation = group["validation"]
    lines.append(f"- 検証の合否・落ちた検査の番号: {_verdict_text(validation['same'])}")
    duration = group["duration_seconds"]
    if duration is not None:
        lines.append(
            f"- 所要時間(呼び出し)秒: 最短 {duration['min']:.1f}・最長 {duration['max']:.1f}"
        )
    lines.append("")
    if not group["cves"]:
        lines += ["CVE ごとの数: 数えられた答えが無い。", ""]
    for cve in group["cves"]:
        lines += _render_cve(group, cve, runs)
    return lines


def _render_cve(
    group: dict[str, Any], cve: dict[str, Any], runs: dict[int, dict[str, Any]]
) -> list[str]:
    lines = [
        f"### {group['group']} / {cve['cve_id']}",
        "",
        "| 回 | 合否 | conditions | needs_review | codebase | runtime | commands "
        "| 未検証 | criteria の内訳 |",
        "| ---: | --- | ---: | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for key in sorted(cve["per_run"], key=int):
        count = cve["per_run"][key]
        status = _cell(runs[int(key)]["status"])
        if count is None:
            lines.append(f"| {key} | {status} | " + " | ".join([ABSENT] * 7) + " |")
            continue
        commands = count["commands"]
        lines.append(
            f"| {key} | {status} | {_cell(count['conditions'])} | {_cell(count['needs_review'])} | "
            f"{_cell(count['codebase_items'])} | {_cell(count['runtime_items'])} | "
            f"{_cell(None if commands is None else len(commands))} | "
            f"{_cell(count['unverified_commands'])} | {_verdict_cell(count['verdicts'])} |"
        )
    lines += [
        "",
        "| 指標 | 回の間 | 回ごとの値 | 数えられなかった回 |",
        "| --- | --- | --- | --- |",
    ]
    for name, label in MEASURES:
        diff = cve["differences"][name]
        values = " / ".join(f"回{r}={_value_cell(name, v)}" for r, v in diff["values"].items())
        missing = "、".join(str(n) for n in diff["missing_runs"]) or ABSENT
        lines.append(
            f"| {label} | {_verdict_text(diff['same'])} | {values or ABSENT} | {missing} |"
        )
    lines.append("")
    for name, label in (("quotes", "quote"), ("commands", "コマンド")):
        only = cve["differences"][name].get("only_in", [])
        if not only:
            continue
        lines += [f"{label}のうち、回によって出たり出なかったりしたもの:", ""]
        for entry in only:
            runs_text = "、".join(str(n) for n in entry["runs"])
            lines.append(f"- 回 {runs_text} だけ: {_plain(entry['item'])}")
        lines.append("")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.variance", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--root", required=True, type=Path, help="the folder of the runs")
    parser.add_argument(
        "--rules",
        type=Path,
        help="the rule files (default: plugin/skills/advisory-runbook/references of this checkout)",
    )
    parser.add_argument("--expected-runs", type=_positive, default=DEFAULT_EXPECTED_RUNS)
    parser.add_argument("--md-out", type=Path, help="write the Markdown here")
    parser.add_argument("--json-out", type=Path, help="write the JSON here")
    args = parser.parse_args(argv)

    rules_dir: Path = args.rules or (
        Path(__file__).resolve().parents[1]
        / "plugin"
        / "skills"
        / "advisory-runbook"
        / "references"
    )
    if not args.root.is_dir():
        print(f"tools.variance: not a folder: {args.root}", file=sys.stderr)
        return 2
    try:
        rules: RuleSet | None = load_rules(rules_dir)
    except Exception as exc:  # the rule files being unreadable must not hide the other figures
        print(
            f"tools.variance: rule files not read ({type(exc).__name__}); "
            f"the unverified counts will be {ABSENT}",
            file=sys.stderr,
        )
        rules = None
    runs = read_runs(args.root, rules)
    if not runs:
        print(
            f"tools.variance: no run folder (<product>-<version>-r<N>) in {args.root}",
            file=sys.stderr,
        )
        return 2
    report = build_report(runs, root=args.root.name, expected_runs=args.expected_runs)
    markdown = render_markdown(report)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(markdown, encoding="utf-8")
    if args.md_out is None and args.json_out is None:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
