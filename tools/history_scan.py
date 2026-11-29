"""Scan the whole git history for text that should not be published.

The scan reads every commit of every ref (``git log --all``) and looks at

* the added and the removed lines of each diff, and the path of each changed file,
* the commit message,
* the author and committer name and e-mail fields.

It looks for three kinds of thing:

``internal-word``
    Words from a list the caller supplies with ``--words-file``.  The list is kept out
    of the repository on purpose: a list inside the repository would itself be found by
    the scan, and the scan could then never report zero.
``absolute-path`` / ``email`` / ``user-or-host``
    Absolute paths into a home directory, e-mail addresses, and the user name, host name
    and any extra name of the machine that runs the scan (taken at run time, never
    written in this file).
``secret-shape``
    The shape of a token or key.  Only the shape is looked for.  A matched value is never
    printed; the report shows ``<redacted:N>`` with the length instead.

The scan only reads.  It never rewrites history, never touches the working tree and never
uses the network.  Exit codes: 0 nothing found, 1 something found, 2 the scan itself
failed, 64 the command was used wrongly.

Usage::

    python -m tools.history_scan --repo . --words-file words.txt --output scan.md
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import json
import re
import secrets
import socket
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NoReturn

EXIT_CLEAN = 0
EXIT_FOUND = 1
EXIT_SCAN_ERROR = 2
EXIT_USAGE = 64

KIND_WORD = "internal-word"
KIND_PATH = "absolute-path"
KIND_EMAIL = "email"
KIND_IDENTITY = "user-or-host"
KIND_SECRET = "secret-shape"

#: Where in a commit a finding was made.
WHERE_ADDED = "added-line"
WHERE_REMOVED = "removed-line"
WHERE_FILE_PATH = "file-path"
WHERE_MESSAGE = "message"
METADATA_FIELDS = ("author-name", "author-email", "committer-name", "committer-email")

_MAX_SHOWN = 80


class ScanError(Exception):
    """The scan could not be completed (git failed, the output could not be read)."""


class RulesError(ValueError):
    """A words file or a rule is not usable."""


@dataclass(frozen=True)
class Rule:
    """One thing to look for."""

    name: str
    kind: str
    pattern: re.Pattern[str]
    secret: bool = False


@dataclass(frozen=True)
class Finding:
    """One place where a rule matched."""

    commit: str
    where: str
    path: str | None
    line: int | None
    kind: str
    rule: str
    match: str


@dataclass(frozen=True)
class ScanResult:
    """What a scan of a repository found."""

    commits: int
    findings: tuple[Finding, ...]


def _join(*parts: str) -> str:
    """Join pieces of text.

    The shapes of secrets are built from pieces so that this file does not contain a
    string that looks like a token.
    """
    return "".join(parts)


def _secret_rules() -> list[Rule]:
    shapes: list[tuple[str, str]] = [
        ("anthropic-key", _join("s", "k-ant-", r"[A-Za-z0-9_\-]{8,}")),
        ("openai-style-key", _join("s", "k-", r"[A-Za-z0-9]{20,}")),
        ("github-token", _join("gh", "[pousr]", "_", r"[A-Za-z0-9]{20,}")),
        ("github-fine-grained-token", _join("github", "_pat_", r"[A-Za-z0-9_]{20,}")),
        ("bearer-value", _join("Bea", "rer", r"\s+", r"[A-Za-z0-9._~+/=\-]{8,}")),
        ("aws-access-key-id", _join("AK", "IA", "[0-9A-Z]{16}")),
        ("slack-token", _join("xo", "x[baprs]-", r"[A-Za-z0-9\-]{10,}")),
        (
            "slack-webhook-url",
            _join("hooks", r"\.slack", r"\.com/services/", r"[A-Za-z0-9/_\-]{10,}"),
        ),
        ("private-key-block", _join("-----BEGIN ", r"[A-Z ]*", "PRIVATE KEY", "-----")),
        (
            "json-web-token",
            _join("ey", "J", r"[A-Za-z0-9_\-]{10,}\.", "ey", "J", r"[A-Za-z0-9_\-]{10,}\."),
        ),
    ]
    return [Rule(name, KIND_SECRET, re.compile(text), secret=True) for name, text in shapes]


def _builtin_rules() -> list[Rule]:
    return [
        Rule(
            "home-directory-path",
            KIND_PATH,
            re.compile(r"(?<![\w.])/(?:home|Users|root|var/home)(?:/[^\s'\"`<>)\]]*)?"),
        ),
        Rule("mount-path", KIND_PATH, re.compile(r"(?<![\w.])/mnt/[A-Za-z](?:/[^\s'\"`<>)\]]*)?")),
        Rule(
            "windows-user-path",
            KIND_PATH,
            re.compile(r"[A-Za-z]:\\+(?:Users|Documents and Settings)\\+[^\s'\"`<>]*"),
        ),
        Rule(
            "email-address",
            KIND_EMAIL,
            re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}"),
        ),
        *_secret_rules(),
    ]


def identity_rules(names: Iterable[str]) -> list[Rule]:
    """Rules for names of the machine and its user (whole-word, case-insensitive).

    Names shorter than three characters are ignored because they would match inside
    ordinary words.
    """
    rules: list[Rule] = []
    seen: set[str] = set()
    for raw in names:
        name = raw.strip()
        if len(name) < 3 or name.lower() in seen:
            continue
        seen.add(name.lower())
        pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.IGNORECASE)
        rules.append(Rule(f"name:{name}", KIND_IDENTITY, pattern))
    return rules


def runtime_identities() -> list[str]:
    """The user name, the home directory name and the host name of this machine."""
    names: list[str] = []
    with contextlib.suppress(KeyError, OSError):
        names.append(getpass.getuser())
    names.append(Path.home().name)
    names.append(socket.gethostname())
    return [n for n in names if n]


def load_words(path: Path) -> list[Rule]:
    """Read a words file.

    One entry per line.  Blank lines and lines starting with ``#`` are skipped.  A line
    starting with ``re:`` is a regular expression; any other line is a literal.  Both
    are matched without regard to case.  An unreadable file, an empty list or a
    regular expression that does not compile is an error: a scan with no words would
    report zero for the wrong reason.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RulesError(f"cannot read the words file: {type(exc).__name__}") from exc
    rules: list[Rule] = []
    for number, line in enumerate(text.splitlines(), start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith("re:"):
            body = entry[3:]
            if not body:
                raise RulesError(f"words file line {number}: empty regular expression")
            try:
                pattern = re.compile(body, re.IGNORECASE)
            except re.error as exc:
                raise RulesError(
                    f"words file line {number}: bad regular expression: {exc}"
                ) from exc
            if pattern.search(""):
                raise RulesError(f"words file line {number}: the expression matches empty text")
            rules.append(Rule(f"word:{body}", KIND_WORD, pattern))
        else:
            rules.append(Rule(f"word:{entry}", KIND_WORD, re.compile(re.escape(entry), re.I)))
    if not rules:
        raise RulesError("the words file has no entries")
    return rules


def default_rules(identities: Iterable[str]) -> list[Rule]:
    """The built-in rules plus the rules for the given names."""
    return [*_builtin_rules(), *identity_rules(identities)]


def _shown(rule: Rule, text: str) -> str:
    if rule.secret:
        return f"<redacted:{len(text)}>"
    text = text.replace("\n", " ")
    return text if len(text) <= _MAX_SHOWN else text[:_MAX_SHOWN] + "..."


def scan_text(text: str, rules: Sequence[Rule]) -> list[tuple[Rule, str]]:
    """Every match of every rule in ``text``, as (rule, matched text)."""
    found: list[tuple[Rule, str]] = []
    for rule in rules:
        for m in rule.pattern.finditer(text):
            if m.group(0):
                found.append((rule, m.group(0)))
    return found


_HUNK = re.compile(r"^(@@+) (.*?) @@+")
_OLD_START = re.compile(r"-(\d+)(?:,\d+)?")
_NEW_START = re.compile(r"\+(\d+)(?:,\d+)?")


def _header_path(line: str) -> str | None:
    """The path in a ``diff --git`` or ``diff --cc`` header line."""
    if line.startswith("diff --git "):
        rest = line[len("diff --git a/") :]
        half = (len(rest) - len(" b/")) // 2
        if half > 0 and rest[:half] == rest[half + len(" b/") :] and rest[half : half + 3] == " b/":
            return rest[:half]
        if " b/" in rest:
            return rest.rsplit(" b/", 1)[1]
        return None
    for prefix in ("diff --cc ", "diff --combined "):
        if line.startswith(prefix):
            return line[len(prefix) :]
    return None


def _diff_findings(commit: str, diff: str, rules: Sequence[Rule]) -> list[Finding]:
    findings: list[Finding] = []
    path: str | None = None
    in_hunk = False
    parents = 1
    old_line = new_line = 0

    def add(where: str, line_no: int | None, text: str) -> None:
        for rule, matched in scan_text(text, rules):
            findings.append(
                Finding(commit, where, path, line_no, rule.kind, rule.name, _shown(rule, matched))
            )

    for raw in diff.split("\n"):
        header = _header_path(raw)
        if header is not None:
            path = header
            in_hunk = False
            add(WHERE_FILE_PATH, None, header)
            continue
        if not in_hunk:
            if raw.startswith("--- a/"):
                path = raw[len("--- a/") :]
            elif raw.startswith("+++ b/"):
                path = raw[len("+++ b/") :]
            elif raw.startswith("rename from ") or raw.startswith("rename to "):
                pass
        hunk = _HUNK.match(raw)
        if hunk is not None:
            in_hunk = True
            parents = len(hunk.group(1)) - 1
            old = _OLD_START.search(hunk.group(2))
            new = _NEW_START.search(hunk.group(2))
            old_line = int(old.group(1)) if old else 0
            new_line = int(new.group(1)) if new else 0
            continue
        if not in_hunk or raw.startswith("\\"):
            continue
        if len(raw) < parents:
            continue
        prefix, text = raw[:parents], raw[parents:]
        if "+" in prefix:
            add(WHERE_ADDED, new_line, text)
            new_line += 1
        elif "-" in prefix:
            add(WHERE_REMOVED, old_line, text)
            old_line += 1
        else:
            new_line += 1
            old_line += 1
    return findings


def _message_findings(commit: str, message: str, rules: Sequence[Rule]) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(message.split("\n"), start=1):
        for rule, matched in scan_text(line, rules):
            findings.append(
                Finding(
                    commit, WHERE_MESSAGE, None, number, rule.kind, rule.name, _shown(rule, matched)
                )
            )
    return findings


def _metadata_findings(commit: str, fields: Sequence[str], rules: Sequence[Rule]) -> list[Finding]:
    findings: list[Finding] = []
    for label, value in zip(METADATA_FIELDS, fields, strict=True):
        for rule, matched in scan_text(value, rules):
            findings.append(
                Finding(commit, label, None, None, rule.kind, rule.name, _shown(rule, matched))
            )
    return findings


def _run_git_log(repo: Path, marker: str) -> str:
    """The log of every ref with each commit's diff.

    ``marker`` is a fresh random string.  It separates the fields of the log, so a
    commit message or a file that happens to hold control characters cannot confuse
    the reader.
    """
    fmt = f"{marker}S%H{marker}F%an{marker}F%ae{marker}F%cn{marker}F%ce{marker}F%B{marker}E"
    cmd = [
        "git",
        "-C",
        str(repo),
        "-c",
        "core.quotepath=off",
        "log",
        "--all",
        "--no-color",
        "--no-ext-diff",
        "--no-renames",
        "--text",
        "--cc",
        "-U0",
        f"--format={fmt}",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=False)
    except OSError as exc:
        raise ScanError(f"cannot run git: {type(exc).__name__}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ScanError(f"git log failed with exit code {proc.returncode}: {' '.join(detail[:3])}")
    return proc.stdout.decode("utf-8", "replace")


def scan_repo(repo: Path, rules: Sequence[Rule]) -> ScanResult:
    """Scan every commit reachable from any ref of ``repo``."""
    marker = secrets.token_hex(16)
    output = _run_git_log(repo, marker)
    findings: list[Finding] = []
    commits = 0
    for chunk in output.split(f"{marker}S")[1:]:
        head, sep, diff = chunk.partition(f"{marker}E")
        fields = head.split(f"{marker}F")
        if not sep or len(fields) != 6:
            raise ScanError("could not read the output of git log")
        commit, *meta, message = fields
        commits += 1
        findings.extend(_metadata_findings(commit, meta, rules))
        findings.extend(_message_findings(commit, message, rules))
        findings.extend(_diff_findings(commit, diff, rules))
    return ScanResult(commits=commits, findings=tuple(dict.fromkeys(findings)))


def _location(f: Finding) -> str:
    if f.path is not None and f.line is not None:
        return f"{f.path}:{f.line}"
    if f.path is not None:
        return f.path
    if f.line is not None:
        return f"{f.where}:{f.line}"
    return f.where


def render_json(result: ScanResult) -> str:
    """A machine-readable report (the matched text of a secret shape is already redacted)."""
    body = {
        "commits": result.commits,
        "findings": [
            {
                "commit": f.commit,
                "where": f.where,
                "path": f.path,
                "line": f.line,
                "kind": f.kind,
                "rule": f.rule,
                "match": f.match,
            }
            for f in result.findings
        ],
    }
    return json.dumps(body, ensure_ascii=False, indent=2) + "\n"


def render_markdown(result: ScanResult, *, repo: Path, generated_at: datetime) -> str:
    """A report for people.

    Findings of the same text in the author and committer fields are grouped, because
    one identity is repeated in every commit.
    """
    lines = [
        "# History scan",
        "",
        f"- repository: `{repo}`",
        f"- generated: {generated_at.isoformat(timespec='seconds')}",
        f"- commits scanned: {result.commits}",
        f"- findings: {len(result.findings)}",
        "",
    ]
    if not result.findings:
        lines += ["No findings.", ""]
        return "\n".join(lines)
    by_kind: dict[str, int] = defaultdict(int)
    by_rule: dict[tuple[str, str], int] = defaultdict(int)
    for f in result.findings:
        by_kind[f.kind] += 1
        by_rule[(f.kind, f.rule)] += 1
    lines += ["## Summary", "", "| kind | findings |", "| --- | --- |"]
    lines += [f"| {kind} | {count} |" for kind, count in sorted(by_kind.items())]
    lines += ["", "| kind | rule | findings |", "| --- | --- | --- |"]
    lines += [f"| {k} | `{r}` | {c} |" for (k, r), c in sorted(by_rule.items())]
    lines.append("")

    texts: dict[tuple[str, str, str], list[Finding]] = defaultdict(list)
    for f in result.findings:
        texts[(f.kind, f.rule, f.match)].append(f)
    lines += ["## Matches by text", "", "| kind | rule | match | findings | commits |"]
    lines.append("| --- | --- | --- | --- | --- |")
    for (kind, rule, match), group in sorted(texts.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        cell = match.replace("|", "\\|")
        commits = len({g.commit for g in group})
        lines.append(f"| {kind} | `{rule}` | `{cell}` | {len(group)} | {commits} |")
    lines.append("")

    metadata = [f for f in result.findings if f.where in METADATA_FIELDS]
    others = [f for f in result.findings if f.where not in METADATA_FIELDS]
    if metadata:
        grouped: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
        for f in metadata:
            grouped[(f.where, f.kind, f.rule, f.match)].append(f.commit)
        lines += [
            "## Author and committer fields",
            "",
            "| field | kind | rule | match | commits | hashes |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for (where, kind, rule, match), hashes in sorted(grouped.items()):
            shown = ", ".join(h[:12] for h in hashes)
            lines.append(f"| {where} | {kind} | `{rule}` | `{match}` | {len(hashes)} | {shown} |")
        lines.append("")
    if others:
        lines += [
            "## Findings in diffs, paths and messages",
            "",
            "| commit | where | location | kind | rule | match |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for f in others:
            cell = f.match.replace("|", "\\|")
            row = f"| {f.commit[:12]} | {f.where} | {_location(f)} | {f.kind} | `{f.rule}` |"
            lines.append(f"{row} `{cell}` |")
        lines.append("")
    return "\n".join(lines)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        sys.stderr.write(f"{self.prog}: error: {message}\n")
        raise SystemExit(EXIT_USAGE)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="history_scan", description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--repo", type=Path, default=Path("."), help="repository to scan")
    parser.add_argument(
        "--words-file",
        type=Path,
        required=True,
        help="file with the words to look for (one per line; 're:' starts a regular expression)",
    )
    parser.add_argument("--output", "-o", type=Path, help="write the report here (default: stdout)")
    parser.add_argument("--format", choices=("md", "json"), default="md")
    parser.add_argument(
        "--identity",
        action="append",
        default=[],
        metavar="NAME",
        help="an extra user or host name to look for (repeatable)",
    )
    parser.add_argument(
        "--no-runtime-identity",
        action="store_true",
        help="do not add the user name and host name of this machine",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the scan.  Returns the exit code."""
    args = _build_parser().parse_args(argv)
    repo: Path = args.repo
    if not repo.is_dir():
        sys.stderr.write("history_scan: the repository path is not a directory\n")
        return EXIT_USAGE
    try:
        words = load_words(args.words_file)
    except RulesError as exc:
        sys.stderr.write(f"history_scan: {exc}\n")
        return EXIT_USAGE
    names: list[str] = list(args.identity)
    if not args.no_runtime_identity:
        names += runtime_identities()
    rules = [*words, *default_rules(names)]
    try:
        result = scan_repo(repo, rules)
    except ScanError as exc:
        sys.stderr.write(f"history_scan: {exc}\n")
        return EXIT_SCAN_ERROR
    if args.format == "json":
        report = render_json(result)
    else:
        report = render_markdown(result, repo=repo.resolve(), generated_at=datetime.now(UTC))
    if args.output is None:
        sys.stdout.write(report)
    else:
        args.output.write_text(report, encoding="utf-8")
    sys.stderr.write(f"history_scan: commits={result.commits} findings={len(result.findings)}\n")
    return EXIT_FOUND if result.findings else EXIT_CLEAN


if __name__ == "__main__":
    raise SystemExit(main())
