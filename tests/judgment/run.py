"""Run the judgment tests by hand: ``python -m tests.judgment.run <command>``.

This is not collected by pytest and is not run in CI (see ``docs/judgment-tests.md``). It builds
the containers of ``cases.py`` and runs the commands of a runbook inside them with ``docker exec``,
recording each output as it came.

Every container is started with ``--network none`` and no published port, no mount and no
privilege. ``docker_args`` and ``write_reason`` hold no Docker call and are covered by
``test_definitions.py``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from tests.judgment.cases import CASES, CASES_05, IMAGES, IMAGES_05, LABEL, NAME_PREFIX, Case

DOCKER_DIR: Final = Path(__file__).parent / "docker"
EXEC_TIMEOUT: Final = 60

#: The suites that can be run. "04" is the fourth stage's nine containers (Node.js 20); "05" is
#: the fifth stage's (the same, with Node.js 22 in place of Node.js 20). ``--suite`` picks one.
SUITES: Final[dict[str, tuple[Case, ...]]] = {"04": CASES, "05": CASES_05}
IMAGE_SETS: Final = {"04": IMAGES, "05": IMAGES_05}
DEFAULT_SUITE: Final = "05"

#: What ``check`` runs: only reading the configuration back, never a runbook command.
CONFIG_CHECKS: Final[dict[str, str]] = {
    "nginx": "nginx -t",
    "apache": "httpd -t",
    "php": "php-fpm -t",
}

#: Commands that write (or end a process). ``exec`` refuses them: a runbook command is meant to
#: only read, so one that writes is itself a fault of the runbook.
_WRITE_WORDS: Final = (
    "rm",
    "mv",
    "cp",
    "touch",
    "chmod",
    "chown",
    "mkdir",
    "rmdir",
    "ln",
    "tee",
    "dd",
    "kill",
    "pkill",
    "killall",
    "truncate",
    "install",
)
_WRITE_WORD_RE: Final = re.compile(
    r"(?:^|[\s;&|(`])(?:" + "|".join(_WRITE_WORDS) + r")(?=$|[\s;&|)`])"
)
_SED_INPLACE_RE: Final = re.compile(r"\bsed\b[^|;&]*\s-[A-Za-z]*i")
_REDIRECT_RE: Final = re.compile(r"\d?>>?\s*(?!/dev/null\b|&\d)\S")


def write_reason(command: str) -> str | None:
    """Why ``command`` looks like it writes, or ``None`` when it looks read-only."""
    if _REDIRECT_RE.search(command):
        return "redirects output into a file"
    if _SED_INPLACE_RE.search(command):
        return "sed -i edits a file"
    m = _WRITE_WORD_RE.search(command)
    if m is not None:
        return f"uses {m.group(0).strip(' ;&|(`')!r}, which writes or ends a process"
    return None


def case_by_id(case_id: str, suite: str = DEFAULT_SUITE) -> Case:
    cases = SUITES[suite]
    for case in cases:
        if case.case_id == case_id:
            return case
    raise SystemExit(
        f"unknown case: {case_id} in suite {suite} (known: {', '.join(c.case_id for c in cases)})"
    )


def docker_args(action: str, case: Case) -> list[str]:
    """The ``docker`` command line of ``build`` or ``run`` for one case."""
    image = {**IMAGES, **IMAGES_05}[case.product]
    if action == "build":
        return [
            "docker",
            "build",
            "--network",
            "none",
            "--label",
            LABEL,
            "--build-arg",
            f"BASE={image.reference}",
            "--build-arg",
            f"VARIANT={case.variant}",
            "--tag",
            case.image_name,
            str(DOCKER_DIR / case.product),
        ]
    if action == "run":
        return [
            "docker",
            "run",
            "--detach",
            "--name",
            case.container,
            "--label",
            LABEL,
            "--network",
            "none",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "256",
            "--memory",
            "512m",
            case.image_name,
            *case.command,
        ]
    raise ValueError(f"unknown action: {action}")


def _docker(args: Sequence[str], *, timeout: int | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, check=False)


def _show(result: subprocess.CompletedProcess[str]) -> None:
    for text in (result.stdout, result.stderr):
        if text.strip():
            print(text.rstrip())


def _labelled(*, all_states: bool = True) -> list[str]:
    args = ["docker", "ps", "--filter", f"label={LABEL}", "--format", "{{.Names}}"]
    if all_states:
        args.insert(2, "-a")
    names = _docker(args).stdout.split()
    return [n for n in names if n.startswith(f"{NAME_PREFIX}-")]


def cmd_pull(args: argparse.Namespace) -> int:
    rc = 0
    for image in IMAGE_SETS[args.suite].values():
        result = _docker(["docker", "pull", image.reference])
        _show(result)
        rc |= result.returncode
    return rc


def cmd_build(args: argparse.Namespace) -> int:
    rc = 0
    for case in SUITES[args.suite]:
        result = _docker(docker_args("build", case))
        print(f"build {case.image_name}: exit {result.returncode}")
        if result.returncode != 0:
            _show(result)
        rc |= result.returncode
    return rc


def cmd_up(args: argparse.Namespace) -> int:
    rc = 0
    for case in SUITES[args.suite]:
        result = _docker(docker_args("run", case))
        print(f"run {case.container}: exit {result.returncode}")
        if result.returncode != 0:
            _show(result)
        rc |= result.returncode
    return rc


def cmd_status(_: argparse.Namespace) -> int:
    _show(
        _docker(
            [
                "docker",
                "ps",
                "-a",
                "--filter",
                f"label={LABEL}",
                "--format",
                "table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}",
            ]
        )
    )
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Is each container running, and does its configuration load. No runbook command."""
    rc = 0
    for case in SUITES[args.suite]:
        running = _docker(
            ["docker", "inspect", "--format", "{{.State.Running}}", case.container]
        ).stdout.strip()
        line = f"{case.container}: running={running}"
        if running != "true":
            rc = 1
        check = CONFIG_CHECKS.get(case.product)
        if check is not None:
            result = _docker(["docker", "exec", case.container, "sh", "-c", f"{check} 2>&1"])
            line += f" | {check}: exit {result.returncode}: {result.stdout.strip()}"
            rc |= result.returncode
        print(line)
    return rc


def cmd_down(_: argparse.Namespace) -> int:
    rc = 0
    for name in _labelled():
        for action in (["docker", "stop", "--time", "2", name], ["docker", "rm", name]):
            result = _docker(action)
            if result.returncode != 0:
                _show(result)
                rc = 1
    return rc


def cmd_clean(args: argparse.Namespace) -> int:
    rc = 0
    for case in SUITES[args.suite]:
        result = _docker(["docker", "rmi", case.image_name])
        print(f"rmi {case.image_name}: exit {result.returncode}")
        rc |= 0 if result.returncode == 0 else 1
    return rc


def run_in_container(case: Case, command: str, log_dir: Path) -> dict[str, object]:
    """Run one command in a case's container; append what happened to ``log_dir/exec.jsonl``."""
    record: dict[str, object] = {
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
        "case": case.case_id,
        "container": case.container,
        "command": command,
    }
    reason = write_reason(command)
    if reason is not None:
        record.update(status="refused", reason=reason)
    else:
        try:
            result = _docker(
                ["docker", "exec", case.container, "sh", "-c", command], timeout=EXEC_TIMEOUT
            )
            record.update(
                status="ran",
                returncode=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr,
            )
        except subprocess.TimeoutExpired:
            record.update(status="timeout", reason=f"no end within {EXEC_TIMEOUT} seconds")
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "exec.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def _print_record(record: dict[str, object]) -> None:
    print(f"[{record['case']}] $ {record['command']}  -> {record['status']}")
    for key in ("reason", "stdout", "stderr"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            print(value.rstrip())


def cmd_exec(args: argparse.Namespace) -> int:
    record = run_in_container(case_by_id(args.case, args.suite), args.command, args.log_dir)
    _print_record(record)
    return 0 if record["status"] == "ran" else 1


def cmd_exec_file(args: argparse.Namespace) -> int:
    items = json.loads(args.file.read_text(encoding="utf-8"))
    rc = 0
    for item in items:
        record = run_in_container(
            case_by_id(item["case"], args.suite), item["command"], args.log_dir
        )
        _print_record(record)
        rc |= 0 if record["status"] == "ran" else 1
    return rc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m tests.judgment.run", description=__doc__)
    parser.add_argument(
        "--suite",
        choices=sorted(SUITES),
        default=DEFAULT_SUITE,
        help="04 = the fourth stage (Node.js 20); 05 = the fifth stage (Node.js 22). Default: 05",
    )
    sub = parser.add_subparsers(dest="command_name", required=True)
    for name, func, help_ in (
        ("pull", cmd_pull, "pull the four official images by digest"),
        ("build", cmd_build, "build one image per configuration (offline)"),
        ("up", cmd_up, "start the nine containers (no network, no ports)"),
        ("status", cmd_status, "list the containers of this suite"),
        ("check", cmd_check, "running? does the configuration load? (no runbook command)"),
        ("down", cmd_down, "stop and remove the containers of this suite"),
        ("clean", cmd_clean, "remove the images built here (official images stay)"),
    ):
        sub.add_parser(name, help=help_).set_defaults(func=func)
    one = sub.add_parser("exec", help="run one command in one container and record it")
    one.add_argument("case")
    one.add_argument("--log-dir", type=Path, required=True)
    one.add_argument("command", metavar="COMMAND", help="run with sh -c")
    one.set_defaults(func=cmd_exec)
    many = sub.add_parser("exec-file", help='run [{"case": ..., "command": ...}, ...]')
    many.add_argument("file", type=Path)
    many.add_argument("--log-dir", type=Path, required=True)
    many.set_defaults(func=cmd_exec_file)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
