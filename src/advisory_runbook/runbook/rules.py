"""Read the rule files (``references/<product>.md`` and ``access.md``), strictly.

The rule files are Markdown a person reads and the script reads **mechanically**. The format
is fixed (``docs/rules-format.md``); any deviation raises ``RulesError`` -- a rule file that
is broken in a way that could let an unverified command pass as verified must stop the run,
not be guessed around.

What the script takes from a file:

* ``commands``: the list of verified, read-only commands (one per line of the single ``sh``
  block of the ``## commands`` section);
* ``prepare.ja`` / ``prepare.en``: text copied as is into "1. Preparation";
* ``distro.ja`` / ``distro.en``: the distribution-package step (product files only);
* ``sources``: one official URL per command (checked to match ``commands`` one to one).

Two rules protect the "verified" mark:

* every command in a shell block of ``prepare.*`` / ``distro.*`` is also in ``commands`` (and
  both languages show the same commands), so a command is never printed without having been
  verified;
* ``is_verified`` is an exact match after trimming and collapsing runs of whitespace. A
  command that merely starts with a verified one is **not** verified. (A consequence of the
  collapsing: two spaces inside a quoted argument compare equal to one.)
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal

from advisory_runbook.models import Product

Lang = Literal["ja", "en"]
Kind = Literal["product", "access"]

ACCESS_FILE: Final = "access.md"

#: ``##`` headings, in this order. ``access.md`` has no distro step.
PRODUCT_SECTIONS: Final[tuple[str, ...]] = (
    "commands",
    "prepare.ja",
    "prepare.en",
    "distro.ja",
    "distro.en",
    "sources",
)
ACCESS_SECTIONS: Final[tuple[str, ...]] = (
    "commands",
    "prepare.ja",
    "prepare.en",
    "sources",
)

#: Fence info strings whose blocks hold commands to run (an empty info string counts too).
SHELL_INFOS: Final[frozenset[str]] = frozenset({"", "sh", "bash", "shell", "zsh", "console"})

_HEADING_RE = re.compile(r"^ {0,3}##[ \t]+(\S.*?)[ \t]*$")
_FENCE_OPEN_RE = re.compile(r"^( *)(`{3,}|~{3,})(.*)$")
_SOURCE_LINE_RE = re.compile(r"^- `(?P<command>.+)`: (?P<url>https?://\S+)$")


class RulesError(Exception):
    """A rule file is missing or does not follow the format. The message names the file."""


def normalize_command(command: str) -> str:
    """Trim and collapse each run of whitespace into one space (the whole of the rule)."""
    return " ".join(command.split())


# ---------------------------------------------------------------------------
# Markdown scanning (headings and fenced blocks)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Block:
    info: str
    lines: tuple[str, ...]


def _closes(line: str, char: str, length: int) -> bool:
    stripped = line.strip()
    return len(stripped) >= length and set(stripped) == {char}


def _split_sections(lines: list[str], where: str) -> list[tuple[str, list[str]]]:
    """Split at ``##`` headings that are outside fenced blocks. Text before the first is dropped."""
    sections: list[tuple[str, list[str]]] = []
    fence: tuple[str, int] | None = None
    opened_at = 0
    for number, line in enumerate(lines, start=1):
        if fence is not None:
            if _closes(line, *fence):
                fence = None
            if sections:
                sections[-1][1].append(line)
            continue
        opening = _FENCE_OPEN_RE.match(line)
        if opening is not None and not (opening.group(2)[0] == "`" and "`" in opening.group(3)):
            fence = (opening.group(2)[0], len(opening.group(2)))
            opened_at = number
            if sections:
                sections[-1][1].append(line)
            continue
        heading = _HEADING_RE.match(line)
        if heading is not None:
            sections.append((heading.group(1), []))
        elif sections:
            sections[-1][1].append(line)
    if fence is not None:
        raise RulesError(f"{where}: the code block opened at line {opened_at} is never closed")
    return sections


def _blocks(lines: Iterable[str]) -> list[_Block]:
    """The fenced blocks of a section (already known to be well formed)."""
    found: list[_Block] = []
    fence: tuple[str, int] | None = None
    info = ""
    body: list[str] = []
    for line in lines:
        if fence is not None:
            if _closes(line, *fence):
                found.append(_Block(info, tuple(body)))
                fence = None
            else:
                body.append(line)
            continue
        opening = _FENCE_OPEN_RE.match(line)
        if opening is not None and not (opening.group(2)[0] == "`" and "`" in opening.group(3)):
            fence = (opening.group(2)[0], len(opening.group(2)))
            info = opening.group(3).strip().split(" ")[0].lower()
            body = []
    return found


def _body(lines: list[str]) -> str:
    """The section text without leading and trailing blank lines."""
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return "\n".join(lines[start:end])


# ---------------------------------------------------------------------------
# one rule file
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleFile:
    """One parsed rule file. ``distro`` is empty for ``access.md``."""

    path: Path
    #: Verified commands in file order, each already ``normalize_command``-ed.
    commands: tuple[str, ...]
    prepare: Mapping[Lang, str]
    distro: Mapping[Lang, str] = field(default_factory=dict)
    #: command (normalised) -> official URL, in file order.
    sources: Mapping[str, str] = field(default_factory=dict)


def _read_commands(lines: list[str], where: str) -> tuple[str, ...]:
    blocks = _blocks(lines)
    if len(blocks) != 1:
        raise RulesError(
            f"{where}: '## commands' needs exactly one ```sh block, found {len(blocks)}"
        )
    block = blocks[0]
    if block.info != "sh":
        raise RulesError(f"{where}: the '## commands' block must be ```sh, not ```{block.info}")
    commands: list[str] = []
    for raw in block.lines:
        line = raw.strip()
        if not line:
            raise RulesError(f"{where}: '## commands' has a blank line (one command per line)")
        if line.startswith("#"):
            raise RulesError(f"{where}: '## commands' has a comment line: {line!r}")
        if line.endswith("\\"):
            raise RulesError(
                f"{where}: a command must be one line (ends with a backslash): {line!r}"
            )
        command = normalize_command(line)
        if command in commands:
            raise RulesError(f"{where}: '## commands' lists a command twice: {command!r}")
        commands.append(command)
    if not commands:
        raise RulesError(f"{where}: '## commands' is empty")
    return tuple(commands)


def _shown_commands(name: str, lines: list[str], known: set[str], where: str) -> set[str]:
    """The commands in the shell blocks of a text section; each must be in ``commands``."""
    shown: set[str] = set()
    for block in _blocks(lines):
        if block.info not in SHELL_INFOS:
            continue
        for raw in block.lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            command = normalize_command(line)
            if command not in known:
                raise RulesError(
                    f"{where}: '## {name}' shows a command that is not in '## commands': "
                    f"{command!r}"
                )
            shown.add(command)
    return shown


def _read_sources(lines: list[str], commands: tuple[str, ...], where: str) -> dict[str, str]:
    sources: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        m = _SOURCE_LINE_RE.match(line)
        if m is None:
            raise RulesError(f"{where}: '## sources' line is not '- `<command>`: <URL>': {line!r}")
        command = normalize_command(m.group("command"))
        if command in sources:
            raise RulesError(f"{where}: '## sources' names a command twice: {command!r}")
        sources[command] = m.group("url")
    missing = [c for c in commands if c not in sources]
    extra = [c for c in sources if c not in commands]
    if missing:
        raise RulesError(f"{where}: '## sources' has no URL for: {missing[0]!r}")
    if extra:
        raise RulesError(
            f"{where}: '## sources' names a command not in '## commands': {extra[0]!r}"
        )
    return sources


def parse_rule_file(text: str, path: Path, kind: Kind) -> RuleFile:
    """Parse the text of a rule file; raise ``RulesError`` for anything off the format."""
    where = str(path)
    expected = PRODUCT_SECTIONS if kind == "product" else ACCESS_SECTIONS
    sections = _split_sections(text.splitlines(), where)
    names = tuple(name for name, _ in sections)
    if names != expected:
        raise RulesError(
            f"{where}: the '##' headings must be exactly {list(expected)} in this order; "
            f"found {list(names)}"
        )
    by_name = dict(sections)
    commands = _read_commands(by_name["commands"], where)
    known = set(commands)
    texts: dict[str, str] = {}
    shown: dict[str, set[str]] = {}
    for name in expected:
        if name in ("commands", "sources"):
            continue
        body = _body(by_name[name])
        if not body:
            raise RulesError(f"{where}: '## {name}' is empty")
        texts[name] = body
        shown[name] = _shown_commands(name, by_name[name], known, where)
    for topic in ("prepare", "distro"):
        if f"{topic}.ja" in shown and shown[f"{topic}.ja"] != shown[f"{topic}.en"]:
            only = sorted(shown[f"{topic}.ja"] ^ shown[f"{topic}.en"])
            raise RulesError(
                f"{where}: '## {topic}.ja' and '## {topic}.en' show different commands: {only[0]!r}"
            )
    sources = _read_sources(by_name["sources"], commands, where)
    return RuleFile(
        path=path,
        commands=commands,
        prepare={"ja": texts["prepare.ja"], "en": texts["prepare.en"]},
        distro=({"ja": texts["distro.ja"], "en": texts["distro.en"]} if kind == "product" else {}),
        sources=sources,
    )


def load_rule_file(path: Path, kind: Kind) -> RuleFile:
    """Read and parse one rule file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RulesError(f"{path}: cannot be read: {exc}") from exc
    return parse_rule_file(text, path, kind)


# ---------------------------------------------------------------------------
# the whole rule set
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleSet:
    """``access.md`` plus one file per product."""

    access: RuleFile
    products: Mapping[Product, RuleFile]

    def known_commands(self, product: Product) -> frozenset[str]:
        """The verified commands for ``product``: its file united with ``access.md``."""
        return frozenset(self.access.commands) | frozenset(self.products[product].commands)

    def is_verified(self, product: Product, command: str) -> bool:
        """Exact match (after ``normalize_command``) with a verified command; nothing looser."""
        return normalize_command(command) in self.known_commands(product)

    def unverified(self, product: Product, commands: Iterable[str]) -> tuple[str, ...]:
        """The given commands that are not verified, in the given order (the input texts)."""
        known = self.known_commands(product)
        return tuple(c for c in commands if normalize_command(c) not in known)


def load_rules(directory: Path, products: Iterable[Product] = tuple(Product)) -> RuleSet:
    """Load ``access.md`` and ``<product>.md`` for each product from ``directory``."""
    access = load_rule_file(directory / ACCESS_FILE, "access")
    loaded = {p: load_rule_file(directory / f"{p.value}.md", "product") for p in products}
    return RuleSet(access=access, products=loaded)
