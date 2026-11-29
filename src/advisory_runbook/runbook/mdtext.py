"""Small Markdown helpers shared by the parts of the runbook that are built by the script.

Everything that comes from outside (an official source, the skill's output) is **data**: it must
not be able to change the structure of the Markdown around it. There are three ways to show it:

* ``inline``: plain text inside a sentence or a list item (whitespace collapsed, Markdown
  specials escaped; the reader sees the same characters, not their Markdown meaning);
* ``code``: a code span (the characters are shown as they are, whatever backticks they hold);
* ``fenced``: a fenced block, for text that must be shown **character for character**, line
  breaks included (a quotation from an official text);
* ``fold``: the one change a quotation gets before it is fenced, for reading only: a space
  becomes a line break (every other character stays).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Final

_ESCAPE_RE = re.compile(r"([\\`*_\[\]<>|&~$])")
_BACKTICKS_RE = re.compile(r"`+")
_PLAIN_URL_RE = re.compile(r"^https?://[^\s<>]+$")

# A sentence end: ``.``, ``?`` or ``!`` (closing quotes and brackets may follow), then exactly one
# space, then something that is not white space.
_SENTENCE_BREAK_RE = re.compile(r"([.?!][)\]\"'\u201d\u2019\u300d\u300f\uff09]*) (?=\S)")

# The widest line ``fold`` leaves, in characters. GitHub's pages do not state the width of a code
# block, so this is a value chosen here (a width most screens show whole), not a checked one.
FOLD_WIDTH: Final = 80


def inline(text: str) -> str:
    """Text for a sentence or a list item: whitespace collapsed, Markdown specials escaped."""
    return _ESCAPE_RE.sub(r"\\\1", " ".join(text.split()))


def code(text: str) -> str:
    """A code span that holds ``text`` literally, whatever backticks it contains."""
    body = " ".join(text.split())
    longest = max((len(run) for run in _BACKTICKS_RE.findall(body)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if body.startswith("`") or body.endswith("`") else ""
    return f"{fence}{pad}{body}{pad}{fence}"


def cell(text: str) -> str:
    """A table cell: the pipe would end the cell."""
    return text.replace("|", "\\|")


def row(cells: Iterable[str]) -> str:
    return "| " + " | ".join(cell(c) for c in cells) + " |"


def fenced(text: str, info: str = "text") -> str:
    """A fenced code block that shows ``text`` unchanged (only line endings become ``\\n``).

    The fence is longer than any run of backticks in the text, so nothing in the text can close
    it early. Inside a fenced block nothing is interpreted: not ``#``, ``-``, ``>``, ``<script>``,
    ``&amp;``, ``@name`` nor ``$x$``.
    """
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    longest = max((len(run) for run in _BACKTICKS_RE.findall(body)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{info}\n{body}\n{fence}"


def _wrap(line: str, width: int) -> str:
    """``line`` with single spaces turned into line breaks so that no line is longer than
    ``width``, where a space allows it. A word longer than ``width`` is never cut: the line ends
    at the first space after it. A run of spaces is never broken."""
    candidates = [
        i
        for i in range(1, len(line) - 1)
        if line[i] == " " and not line[i - 1].isspace() and not line[i + 1].isspace()
    ]
    breaks: list[int] = []
    start = 0
    while len(line) - start > width:
        limit = start + width
        before = [i for i in candidates if start < i <= limit]
        after = [i for i in candidates if i > limit]
        if before:
            at = before[-1]
        elif after:
            at = after[0]
        else:
            break
        breaks.append(at)
        start = at + 1
    chars = list(line)
    for i in breaks:
        chars[i] = "\n"
    return "".join(chars)


def fold(text: str, width: int = FOLD_WIDTH) -> str:
    """``text`` made easier to read in a fenced block, which does not wrap its lines.

    Only spaces change, and only into line breaks (line endings are first made ``\\n``):

    1. the single space after the end of a sentence (see ``_SENTENCE_BREAK_RE``);
    2. then, in a line that is still longer than ``width`` characters, the last single space
       before the width (a word or a URL is never cut).

    Nothing is added or removed, so the length is the same and a fence made for ``text`` is
    still long enough. The same input gives the same output.
    """
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    body = _SENTENCE_BREAK_RE.sub("\\1\n", body)
    return "\n".join(_wrap(line, width) for line in body.split("\n"))


def link_or_code(url: str) -> str:
    """``<url>`` for a plain http(s) URL, a code span for anything that could break the link."""
    return f"<{url}>" if _PLAIN_URL_RE.match(url) else code(url)
