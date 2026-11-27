"""Small Markdown helpers shared by the parts of the runbook that are built by the script.

Everything that comes from outside (an official source, the skill's output) is **data**: it must
not be able to change the structure of the Markdown around it. There are three ways to show it:

* ``inline``: plain text inside a sentence or a list item (whitespace collapsed, Markdown
  specials escaped; the reader sees the same characters, not their Markdown meaning);
* ``code``: a code span (the characters are shown as they are, whatever backticks they hold);
* ``fenced``: a fenced block, for text that must be shown **character for character**, line
  breaks included (a quotation from an official text).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_ESCAPE_RE = re.compile(r"([\\`*_\[\]<>|&~$])")
_BACKTICKS_RE = re.compile(r"`+")
_PLAIN_URL_RE = re.compile(r"^https?://[^\s<>]+$")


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


def link_or_code(url: str) -> str:
    """``<url>`` for a plain http(s) URL, a code span for anything that could break the link."""
    return f"<{url}>" if _PLAIN_URL_RE.match(url) else code(url)
