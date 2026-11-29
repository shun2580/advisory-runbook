"""Command line: ``python -m advisory_runbook check``, ``... release`` and ``... runbook``.

Exit codes of ``check`` / ``release``: 0 completed (events, if any, are in the JSON report);
2 at least one product failed (the others were processed; the report still lists everything);
3 the state file is unreadable or invalid (nothing written); 64 bad command line.

``runbook`` builds the runbooks of a report (the JSON of ``check`` / ``release``). Its exit codes:
0 every event has its Markdown; 4 at least one event failed (the others were written); 5 the
report, the plugin or the rule files could not be read (nothing built); 64 bad command line.
It does not touch the state file.

``commit-state`` moves the record forward for the events whose runbook and Issue are made. Its exit
codes: 0 done (the record is written, or already as it should be); 6 an input cannot be read, is
not valid, or the inputs disagree (nothing written); 7 the record could not be written; 64 bad
command line.

``run-scheduled`` is the whole periodic run and ``run-manual`` the run for one named release (see
``docs/scheduled.md``). Their exit codes: 0 done and nothing failing; 8 done, but something failed
or is still failing; 9 nothing was processed (a record cannot be read, GitHub is not set up, the
rule files cannot be read); 10 (``run-scheduled``) done, but a record could not be saved; 64 bad
command line. ``run-manual`` reads and writes neither ``state.json`` nor ``failures.json``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NoReturn

from advisory_runbook.commit import (
    EXIT_COMMIT_INPUT,
    EXIT_COMMIT_WRITE,
    CommitInputError,
    commit_state_files,
)
from advisory_runbook.events import EXIT_STATE_ERROR, EXIT_USAGE, Report
from advisory_runbook.github.api import GitHubApi, GitHubError
from advisory_runbook.github.client import RestClient
from advisory_runbook.http import HttpClient, UrllibClient
from advisory_runbook.models import Product
from advisory_runbook.notify import Notifier, notifiers_from_env
from advisory_runbook.run import (
    ALL_PRODUCTS,
    SourceRegistry,
    registry_for,
    run_check,
    run_release,
)
from advisory_runbook.runbook.claude import FORBIDDEN_ENV_NAMES, ClaudeConfig, ClaudeResult
from advisory_runbook.runbook.pipeline import (
    DEFAULT_TIMEOUT_S,
    EXIT_BAD_INPUT,
    Components,
    default_components,
    run_runbook,
)
from advisory_runbook.runbook.rules import RulesError, RuleSet, load_rules
from advisory_runbook.scheduled import (
    EXIT_NOT_STARTED,
    Services,
    run_manual,
    run_scheduled,
)
from advisory_runbook.state import StateError

DEFAULT_STATE = Path("state/state.json")
#: The plugin of this checkout (``plugin/`` next to ``src/``); ``--plugin-dir`` overrides it.
DEFAULT_PLUGIN_DIR = Path(__file__).resolve().parents[2] / "plugin"
#: Where the rule files are, inside the plugin.
RULES_SUBDIR = Path("skills") / "advisory-runbook" / "references"
OUTPUT_HELP = "write the JSON report here (default: stdout)"
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
PASS_ENV_HELP = (
    "name of an environment variable to copy into the environment of the skill call (repeat the "
    "option for more); the name only, never a value. Use it for the variables that select "
    "Bedrock or Vertex, for example"
)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)


def _product(value: str) -> Product:
    try:
        return Product(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"unknown product {value!r} (choose from {', '.join(p.value for p in ALL_PRODUCTS)})"
        ) from None


def _date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None


def _env_name(value: str) -> str:
    """A name of an environment variable the skill call may be handed. The error never repeats
    the argument, since a value typed here by mistake must not reach a log."""
    if not _ENV_NAME_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "this is not an environment variable name (give the name only, not NAME=value)"
        )
    if value in FORBIDDEN_ENV_NAMES:
        raise argparse.ArgumentTypeError(f"environment variable may not be passed on: {value}")
    return value


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number of seconds: {value!r}") from None
    if not seconds > 0:
        raise argparse.ArgumentTypeError(f"must be more than 0 seconds: {value!r}")
    return seconds


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="advisory_runbook", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    check = sub.add_parser("check", help="detect new security releases / CVEs / advisory updates")
    check.add_argument(
        "--product",
        "-p",
        dest="products",
        action="append",
        type=_product,
        help="limit to this product (repeatable; default: all four)",
    )
    check.add_argument(
        "--state", type=Path, default=DEFAULT_STATE, help="state file (default: %(default)s)"
    )
    check.add_argument(
        "--output", "-o", type=Path, help="write the JSON report here (default: stdout)"
    )
    check.add_argument(
        "--no-write-state", action="store_true", help="detect only; leave the state file untouched"
    )
    check.add_argument(
        "--pending-state",
        type=Path,
        help="with --no-write-state: write the whole updated record here (the state file is "
        "left alone, except on the tool's very first run)",
    )
    check.add_argument("--today", type=_date, help=argparse.SUPPRESS)

    rel = sub.add_parser("release", help="report one named release (manual run; state untouched)")
    rel.add_argument("--product", "-p", required=True, type=_product)
    rel.add_argument("--version", "-v", required=True, help="release version, e.g. 8.4.28")
    rel.add_argument(
        "--output", "-o", type=Path, help="write the JSON report here (default: stdout)"
    )
    rel.add_argument("--today", type=_date, help=argparse.SUPPRESS)

    rb = sub.add_parser("runbook", help="build the runbooks of a check / release report")
    rb.add_argument("--report", required=True, type=Path, help="JSON report of check / release")
    rb.add_argument("--out-dir", required=True, type=Path, help="write <product>-<version>.md here")
    rb.add_argument("--lang", choices=("ja", "en"), default="ja", help="language (default: ja)")
    rb.add_argument(
        "--timeout",
        type=_positive_seconds,
        default=DEFAULT_TIMEOUT_S,
        help="seconds allowed for one call of the skill (default: %(default)s)",
    )
    rb.add_argument(
        "--record-dir", type=Path, help="save the record of every call of the skill here"
    )
    rb.add_argument(
        "--plugin-dir",
        type=Path,
        default=DEFAULT_PLUGIN_DIR,
        help="the plugin (default: plugin/ of this checkout)",
    )
    rb.add_argument(
        "--result", "-o", type=Path, help="write the JSON result here (default: stdout)"
    )
    rb.add_argument(
        "--pass-env",
        action="append",
        default=[],
        type=_env_name,
        metavar="NAME",
        help=PASS_ENV_HELP,
    )

    cs = sub.add_parser(
        "commit-state",
        help="move the record forward for the events whose runbook and Issue are made",
    )
    cs.add_argument("--state", required=True, type=Path, help="the real record (state.json)")
    cs.add_argument(
        "--pending", required=True, type=Path, help="the updated record of check --pending-state"
    )
    cs.add_argument("--report", required=True, type=Path, help="JSON report of check")
    cs.add_argument("--result", required=True, type=Path, help="JSON result of runbook")
    cs.add_argument("--publish", required=True, type=Path, help="JSON result of the Issue step")
    cs.add_argument(
        "--output", "-o", type=Path, help="write the JSON summary here (default: stdout)"
    )
    rs = sub.add_parser(
        "run-scheduled",
        help="the whole periodic run: check, runbooks, Issues, notices, failures, record",
    )
    rs.add_argument(
        "--state-dir",
        required=True,
        type=Path,
        help="the folder of state.json and failures.json (the record branch)",
    )
    _add_run_arguments(rs)

    rm = sub.add_parser(
        "run-manual",
        help="the run for one named release: runbook, Issue, notice (no record is touched)",
    )
    rm.add_argument("--product", "-p", required=True, type=_product)
    rm.add_argument("--version", "-v", required=True, help="release version, e.g. 8.4.28")
    _add_run_arguments(rm)
    return parser


def _add_run_arguments(sub: argparse.ArgumentParser) -> None:
    """The arguments ``run-scheduled`` and ``run-manual`` share."""
    sub.add_argument(
        "--out-dir", required=True, type=Path, help="working folder: runbooks and the JSON files"
    )
    sub.add_argument("--lang", choices=("ja", "en"), default="ja", help="language (default: ja)")
    sub.add_argument(
        "--timeout",
        type=_positive_seconds,
        default=DEFAULT_TIMEOUT_S,
        help="seconds allowed for one call of the skill (default: %(default)s)",
    )
    sub.add_argument(
        "--record-dir", type=Path, help="save the record of every call of the skill here"
    )
    sub.add_argument(
        "--plugin-dir",
        type=Path,
        default=DEFAULT_PLUGIN_DIR,
        help="the plugin (default: plugin/ of this checkout)",
    )
    sub.add_argument(
        "--pass-env",
        action="append",
        default=[],
        type=_env_name,
        metavar="NAME",
        help=PASS_ENV_HELP,
    )


def _with_passed_env(components: Components, names: Sequence[str]) -> Components:
    """``components`` whose skill call also copies the variables ``names`` (names only).

    The names are added to the settings of every call; ``build_env`` still refuses a name it may
    not pass on, so the ban on those names is not changed here."""
    if not names:
        return components
    inner = components.run_claude

    def run_claude(
        workdir: Path,
        prompt: str,
        plugin_dir: Path,
        *,
        config: ClaudeConfig,
        json_schema: Mapping[str, Any],
        record_dir: Path | None,
        record_name: str,
    ) -> ClaudeResult:
        more = tuple(n for n in dict.fromkeys(names) if n not in config.pass_env_names)
        return inner(
            workdir,
            prompt,
            plugin_dir,
            config=replace(config, pass_env_names=(*config.pass_env_names, *more)),
            json_schema=json_schema,
            record_dir=record_dir,
            record_name=record_name,
        )

    return replace(components, run_claude=run_claude)


def _commit_state(args: argparse.Namespace) -> int:
    try:
        summary = commit_state_files(
            state_path=args.state,
            pending_path=args.pending,
            report_path=args.report,
            result_path=args.result,
            publish_path=args.publish,
        )
    except CommitInputError as exc:
        print(f"advisory_runbook: commit-state: {exc}", file=sys.stderr)
        return EXIT_COMMIT_INPUT
    except OSError as exc:
        print(
            f"advisory_runbook: commit-state: cannot write the record: {_line(exc)}",
            file=sys.stderr,
        )
        return EXIT_COMMIT_WRITE
    text = summary.to_json()
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    for held in summary.held:
        print(
            f"advisory_runbook: record kept as it was for {held.event_key}: {held.reason}",
            file=sys.stderr,
        )
    return 0


def _default_api(environ: Mapping[str, str]) -> GitHubApi:
    """The real GitHub client (``GITHUB_TOKEN``, ``GITHUB_REPOSITORY``, ``GITHUB_API_URL``)."""
    return RestClient.from_env(environ)


def _run_chain(
    args: argparse.Namespace,
    *,
    client: HttpClient | None,
    registry: SourceRegistry,
    components: Components | None,
    api: GitHubApi | None,
    notifiers: Sequence[Notifier] | None,
    environ: Mapping[str, str],
    now: datetime,
) -> int:
    """``run-scheduled`` and ``run-manual``: set up what they talk to, then run."""
    try:
        rules: RuleSet = load_rules(args.plugin_dir / RULES_SUBDIR)
    except (RulesError, OSError) as exc:
        print(f"advisory_runbook: cannot read the rule files: {_line(exc)}", file=sys.stderr)
        return EXIT_NOT_STARTED
    try:
        github = api if api is not None else _default_api(environ)
    except GitHubError as exc:
        print(f"advisory_runbook: GitHub is not set up: {_line(exc)}", file=sys.stderr)
        return EXIT_NOT_STARTED
    services = Services(
        client=client or UrllibClient(),
        registry=registry,
        components=_with_passed_env(components or default_components(), args.pass_env),
        api=github,
        notifiers=(
            notifiers if notifiers is not None else notifiers_from_env(environ, lang=args.lang)
        ),
    )
    if args.command == "run-scheduled":
        return run_scheduled(
            state_dir=args.state_dir,
            out_dir=args.out_dir,
            lang=args.lang,
            plugin_dir=args.plugin_dir,
            rules=rules,
            record_dir=args.record_dir,
            timeout_s=args.timeout,
            services=services,
            environ=environ,
            now=now,
            pass_env=args.pass_env,
        )
    return run_manual(
        product=args.product,
        version=args.version,
        out_dir=args.out_dir,
        lang=args.lang,
        plugin_dir=args.plugin_dir,
        rules=rules,
        record_dir=args.record_dir,
        timeout_s=args.timeout,
        services=services,
        environ=environ,
        now=now,
        pass_env=args.pass_env,
    )


def _emit(report: Report, output: Path | None) -> None:
    text = report.model_dump_json(indent=2) + "\n"
    if output is None:
        sys.stdout.write(text)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")


def _runbook(args: argparse.Namespace, components: Components | None, now: datetime) -> int:
    try:
        report = Report.model_validate_json(args.report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # ValidationError and UnicodeDecodeError are ValueErrors
        print(
            f"advisory_runbook: cannot use the report {args.report}: {_line(exc)}", file=sys.stderr
        )
        return EXIT_BAD_INPUT
    try:
        rules = load_rules(args.plugin_dir / RULES_SUBDIR)
    except (RulesError, OSError) as exc:
        print(f"advisory_runbook: cannot read the rule files: {_line(exc)}", file=sys.stderr)
        return EXIT_BAD_INPUT
    result = run_runbook(
        report,
        out_dir=args.out_dir,
        lang=args.lang,
        plugin_dir=args.plugin_dir,
        rules=rules,
        components=_with_passed_env(components or default_components(), args.pass_env),
        now=now,
        timeout_s=args.timeout,
        record_dir=args.record_dir,
    )
    text = result.model_dump_json(indent=2) + "\n"
    if args.result is None:
        sys.stdout.write(text)
    else:
        args.result.parent.mkdir(parents=True, exist_ok=True)
        args.result.write_text(text, encoding="utf-8")
    for failed in result.failed:
        print(
            f"advisory_runbook: {failed.product.value} {failed.subject} FAILED "
            f"({failed.stage}): {failed.reason}",
            file=sys.stderr,
        )
    return result.exit_code


def _line(exc: BaseException) -> str:
    return " ".join(str(exc).split()) or type(exc).__name__


def main(
    argv: Sequence[str] | None = None,
    *,
    client: HttpClient | None = None,
    registry: SourceRegistry | None = None,
    components: Components | None = None,
    api: GitHubApi | None = None,
    notifiers: Sequence[Notifier] | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """Run the command. ``client``, ``registry``, ``components``, ``api``, ``notifiers`` and
    ``environ`` are for tests (defaults: the real ones, and ``os.environ``). The default
    ``registry`` hands ``GITHUB_TOKEN`` of ``environ`` to the sources that call GitHub's API."""
    env = os.environ if environ is None else environ
    if registry is None:
        registry = registry_for(env)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "check" and args.pending_state is not None:
        if not args.no_write_state:
            parser.error("--pending-state goes with --no-write-state")
        if args.pending_state.resolve() == args.state.resolve():
            parser.error("--pending-state must not be the state file")
    now = datetime.now(UTC)
    if args.command == "runbook":
        return _runbook(args, components, now)
    if args.command == "commit-state":
        return _commit_state(args)
    if args.command in ("run-scheduled", "run-manual"):
        return _run_chain(
            args,
            client=client,
            registry=registry,
            components=components,
            api=api,
            notifiers=notifiers,
            environ=env,
            now=now,
        )
    today: date = args.today or now.date()
    client = client or UrllibClient()
    try:
        if args.command == "check":
            products = args.products or list(ALL_PRODUCTS)
            report = run_check(
                products,
                client=client,
                state_path=args.state,
                now=now,
                today=today,
                registry=registry,
                write_state=not args.no_write_state,
                pending_state_path=args.pending_state,
            )
        else:
            report = run_release(
                args.product, args.version, client=client, now=now, today=today, registry=registry
            )
    except StateError as exc:
        print(f"advisory_runbook: {exc}", file=sys.stderr)
        return EXIT_STATE_ERROR
    _emit(report, args.output)
    for product, outcome in report.products.items():
        if outcome.status == "failed":
            print(
                f"advisory_runbook: {product.value} FAILED ({outcome.failure_stage}): "
                f"{outcome.failure_reason}",
                file=sys.stderr,
            )
    for note in report.notes:
        print(f"advisory_runbook: {note}", file=sys.stderr)
    return report.exit_code
