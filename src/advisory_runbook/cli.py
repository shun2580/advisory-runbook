"""Command line: ``python -m advisory_runbook check`` and ``... release``.

Exit codes: 0 completed (events, if any, are in the JSON report); 2 at least one product
failed (the others were processed; the report still lists everything); 3 the state file
is unreadable or invalid (nothing written); 64 bad command line.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import NoReturn

from advisory_runbook.events import EXIT_STATE_ERROR, EXIT_USAGE, Report
from advisory_runbook.http import HttpClient, UrllibClient
from advisory_runbook.models import Product
from advisory_runbook.run import (
    ALL_PRODUCTS,
    SourceRegistry,
    default_registry,
    run_check,
    run_release,
)
from advisory_runbook.state import StateError

DEFAULT_STATE = Path("state/state.json")
OUTPUT_HELP = "write the JSON report here (default: stdout)"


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
    check.add_argument("--today", type=_date, help=argparse.SUPPRESS)

    rel = sub.add_parser("release", help="report one named release (manual run; state untouched)")
    rel.add_argument("--product", "-p", required=True, type=_product)
    rel.add_argument("--version", "-v", required=True, help="release version, e.g. 8.4.28")
    rel.add_argument(
        "--output", "-o", type=Path, help="write the JSON report here (default: stdout)"
    )
    rel.add_argument("--today", type=_date, help=argparse.SUPPRESS)
    return parser


def _emit(report: Report, output: Path | None) -> None:
    text = report.model_dump_json(indent=2) + "\n"
    if output is None:
        sys.stdout.write(text)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")


def main(
    argv: Sequence[str] | None = None,
    *,
    client: HttpClient | None = None,
    registry: SourceRegistry = default_registry,
) -> int:
    """Run the command. ``client`` and ``registry`` are for tests (defaults: the real ones)."""
    args = build_parser().parse_args(argv)
    now = datetime.now(UTC)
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
