"""Run the runbook command a fixed number of times on fixed inputs, to measure how much the
skill's answers differ from one run to the next (``tools/variance.py`` counts the difference).

``python -m tools.variance_run --out-root <folder> --report <report.json> [--report ...]``

Each ``--report`` is the JSON report of one release (the output of ``python -m advisory_runbook
release``, the same input as a manual run). Every report is run ``RUNS_PER_INPUT`` (3) times
through ``python -m advisory_runbook runbook``, one run after the other, and the files of each
run go to ``<out-root>/<product>-<version>-r<N>/`` (see ``docs/variance.md``).

It is built so that it cannot run more often than planned:

* the plan is made first and is refused when it holds more than ``MAX_RUNS`` (12) runs;
* the runs are taken one by one from that plan, and a counter stops the loop at ``MAX_RUNS``;
* a run is never repeated: a run that failed is recorded as it is and the next one is started; a
  folder that already exists is skipped, never run again, and it counts towards the limit;
* the plugin, the source of the tool and the reports are hashed before the first run and
  checked again before every run: if any of them changed, no further run is started.

What it does **not** do is decide what a failed run means: that is read from the records.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from advisory_runbook.events import NewRelease, Report
from tools.variance import RUN_DIR_RE

MAX_RUNS: Final = 12
RUNS_PER_INPUT: Final = 3
LANG: Final = "ja"
FIXED_INPUTS_FILE: Final = "fixed-inputs.json"

REPO: Final = Path(__file__).resolve().parents[1]
_SAFE_NAME_RE: Final = re.compile(r"^[A-Za-z0-9._]+$")
_SKIPPED_PARTS: Final = frozenset({"__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache"})


class VarianceError(Exception):
    """The runs were not started (or not continued): the message says why, in one line."""


@dataclass(frozen=True)
class Job:
    """One run: which report, and which run of it (1 to ``RUNS_PER_INPUT``)."""

    product: str
    version: str
    run: int
    report: Path

    @property
    def folder_name(self) -> str:
        return f"{self.product}-{self.version}-r{self.run}"


def _release_of(report_path: Path) -> tuple[str, str]:
    try:
        report = Report.model_validate_json(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VarianceError(f"cannot use the report {report_path}: {type(exc).__name__}") from exc
    if len(report.events) != 1 or not isinstance(report.events[0], NewRelease):
        raise VarianceError(f"{report_path}: one release event is expected in a report")
    event = report.events[0]
    product, version = event.product.value, event.release.version
    if not _SAFE_NAME_RE.match(version):
        raise VarianceError(
            f"{report_path}: the version {version!r} is not usable in a folder name"
        )
    return product, version


def plan_jobs(reports: Sequence[Path]) -> list[Job]:
    """The whole plan: run 1 of every report, then run 2 of every report, then run 3.

    Refused (nothing is started) when there is no report, when two reports are the same
    release, or when the plan would hold more than ``MAX_RUNS`` runs.
    """
    if not reports:
        raise VarianceError("no report was given")
    if len(reports) * RUNS_PER_INPUT > MAX_RUNS:
        raise VarianceError(
            f"{len(reports)} reports make {len(reports) * RUNS_PER_INPUT} runs; "
            f"at most {MAX_RUNS} are allowed"
        )
    releases = [(path, *_release_of(path)) for path in reports]
    seen: set[tuple[str, str]] = set()
    for path, product, version in releases:
        if (product, version) in seen:
            raise VarianceError(f"{path}: {product} {version} is given twice")
        seen.add((product, version))
    jobs = [
        Job(product, version, run, path)
        for run in range(1, RUNS_PER_INPUT + 1)
        for path, product, version in releases
    ]
    if len(jobs) > MAX_RUNS:  # cannot happen after the check above; the plan is checked itself
        raise VarianceError(f"the plan holds {len(jobs)} runs; at most {MAX_RUNS} are allowed")
    return jobs


# ---------------------------------------------------------------------------
# what must not change between the runs
# ---------------------------------------------------------------------------


def _tree_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        relative = path.relative_to(folder)
        if _SKIPPED_PARTS & set(relative.parts) or path.suffix == ".pyc":
            continue
        digest.update(relative.as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def fixed_inputs(reports: Sequence[Path], *, repo: Path = REPO) -> dict[str, str]:
    """Digests of everything the runs must share: the plugin (the skill text and the rule
    files), the source of the tool (it decides the arguments of ``claude``) and each report."""
    fixed = {
        "plugin": _tree_digest(repo / "plugin"),
        "source": _tree_digest(repo / "src"),
    }
    for path in reports:
        fixed[f"report:{path.name}"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return fixed


def _check_unchanged(out_root: Path, reports: Sequence[Path], repo: Path) -> None:
    current = fixed_inputs(reports, repo=repo)
    stored_path = out_root / FIXED_INPUTS_FILE
    if not stored_path.exists():
        stored_path.write_text(
            json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return
    stored = json.loads(stored_path.read_text(encoding="utf-8"))
    changed = sorted(k for k in set(stored) | set(current) if stored.get(k) != current.get(k))
    if changed:
        raise VarianceError("changed since the first run, no further run: " + ", ".join(changed))


# ---------------------------------------------------------------------------
# running
# ---------------------------------------------------------------------------


def _command(job: Job, folder: Path) -> list[str]:
    return [
        sys.executable,
        "-P",
        "-m",
        "advisory_runbook",
        "runbook",
        "--report",
        str(job.report),
        "--out-dir",
        str(folder / "out"),
        "--record-dir",
        str(folder / "record"),
        "--result",
        str(folder / "result.json"),
        "--lang",
        LANG,
    ]


def _env(repo: Path) -> dict[str, str]:
    env = dict(os.environ)
    src = str(repo / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def run_job(job: Job, out_root: Path, *, repo: Path = REPO) -> int | None:
    """Run one job into its folder; return the exit code (``None``: it could not be started).

    The run is never retried here. The files: ``result.json`` and ``record/`` and ``out/`` (made
    by the command), ``stdout.txt``, ``stderr.txt`` and ``time.json`` (written here).
    """
    folder = out_root / job.folder_name
    folder.mkdir(parents=True)
    command = _command(job, folder)
    started_at, begin = _now(), time.monotonic()
    exit_code: int | None
    try:
        proc = subprocess.run(
            command,
            cwd=folder,
            env=_env(repo),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except OSError as exc:
        exit_code, stdout, stderr = None, "", f"could not be started: {type(exc).__name__}\n"
    wall = round(time.monotonic() - begin, 3)
    (folder / "stdout.txt").write_text(stdout, encoding="utf-8")
    (folder / "stderr.txt").write_text(stderr, encoding="utf-8")
    facts = {
        "started_at": started_at,
        "ended_at": _now(),
        "wall_seconds": wall,
        "exit_code": exit_code,
        "run": job.run,
    }
    (folder / "time.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    return exit_code


def run_variance(
    out_root: Path, reports: Sequence[Path], *, repo: Path = REPO, dry_run: bool = False
) -> list[tuple[Job, int | None]]:
    """Make the plan, check the limits, then run each job once. Returns what was run.

    Raises ``VarianceError`` before the first run when the plan is refused, and between two
    runs when something that must stay the same changed (the runs done so far stay recorded).
    """
    jobs = plan_jobs(reports)
    existing = (
        [p for p in out_root.iterdir() if RUN_DIR_RE.match(p.name)] if out_root.is_dir() else []
    )
    todo = [job for job in jobs if not (out_root / job.folder_name).exists()]
    if len(existing) + len(todo) > MAX_RUNS:
        raise VarianceError(
            f"{len(existing)} runs are recorded already and {len(todo)} more are planned; "
            f"at most {MAX_RUNS} are allowed"
        )
    if dry_run:
        return [(job, None) for job in todo]
    out_root.mkdir(parents=True, exist_ok=True)
    done: list[tuple[Job, int | None]] = []
    spent = len(existing)
    for job in todo:
        if spent >= MAX_RUNS:
            raise VarianceError(f"{MAX_RUNS} runs are used; no more is started")
        _check_unchanged(out_root, reports, repo)
        spent += 1
        done.append((job, run_job(job, out_root, repo=repo)))
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.variance_run", description=__doc__.splitlines()[0]
    )
    parser.add_argument("--out-root", required=True, type=Path, help="the folder of the runs")
    parser.add_argument(
        "--report",
        action="append",
        required=True,
        type=Path,
        help="the JSON report of one release (give it once for each product)",
    )
    parser.add_argument(
        "--plan-only", action="store_true", help="print the runs that would be started; start none"
    )
    args = parser.parse_args(argv)
    try:
        done = run_variance(args.out_root, args.report, dry_run=args.plan_only)
    except VarianceError as exc:
        print(f"tools.variance_run: {exc}", file=sys.stderr)
        return 2
    for job, code in done:
        shown = "planned" if args.plan_only else ("not started" if code is None else f"exit {code}")
        print(f"{job.folder_name}: {shown}")
    print(f"runs: {len(done)} of at most {MAX_RUNS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
