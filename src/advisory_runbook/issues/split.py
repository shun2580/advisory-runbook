"""Cut a Markdown text that is too long for one issue body into parts at its headings.

GitHub does not give a limit for the length of an issue body or a comment in its documents, so
the limit used here is a value on the safe side (``LIMIT_BYTES``, counted in UTF-8 bytes, which is
never fewer than the characters). See ``docs/issue.md``.

The cuts are made before a heading, outside fenced code blocks, at the highest level that is
enough: first before every ``##``; a piece that is still too long is cut before every ``###``
inside it, and so on down to ``######``. Neighbouring pieces are then put back together as long as
they fit. Nothing is cut inside a fenced block or in the middle of a paragraph, and nothing is
dropped or changed: joining the parts gives back the text exactly.

A piece with no heading to cut at that is still too long (a very long quotation, say) cannot be
split: ``TooLong`` is raised, and the caller makes that event a failure.
"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import Final

from advisory_runbook.issues import fences

#: Largest size, in UTF-8 bytes, of one posted body or comment. GitHub's own limit (65,536
#: characters is the figure often quoted; its documents give none) is not stated anywhere
#: official, so this is the safe side of it, with room for what the posting adds.
LIMIT_BYTES: Final = 60_000

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]")


class TooLong(Exception):
    """A piece cannot be cut small enough (one line, one fenced block, one paragraph)."""


def size(text: str) -> int:
    return len(text.encode("utf-8"))


def _heading_offsets(text: str) -> list[tuple[int, int]]:
    """``(offset, level)`` of every heading line outside a fenced block."""
    found: list[tuple[int, int]] = []
    fence: str | None = None
    offset = 0
    for line in text.split("\n"):
        if fence is None:
            fence = fences.opening(line)
            if fence is None:
                h = _HEADING_RE.match(line)
                if h is not None:
                    found.append((offset, len(h.group(1))))
        elif fences.closes(line, fence):
            fence = None
        offset += len(line) + 1
    return found


def _pieces(text: str, budget: int, level: int) -> list[str]:
    """``text`` cut into pieces of at most ``budget`` bytes, at headings of ``level`` or deeper."""
    if size(text) <= budget:
        return [text]
    while level <= 6:
        cuts = [o for o, lv in _heading_offsets(text) if lv == level and o > 0]
        if cuts:
            bounds = [0, *cuts, len(text)]
            out: list[str] = []
            for a, b in pairwise(bounds):
                out.extend(_pieces(text[a:b], budget, level + 1))
            return out
        level += 1
    raise TooLong(f"a piece of {size(text)} bytes cannot be cut at a heading to fit {budget} bytes")


def split_text(text: str, first_budget: int, rest_budget: int) -> list[str]:
    """Parts of ``text`` (the first at most ``first_budget`` bytes, each other at most
    ``rest_budget``) whose concatenation is ``text``. Raises ``TooLong``."""
    if size(text) <= first_budget:
        return [text]
    if first_budget < 1 or rest_budget < 1:
        raise TooLong("no room is left for the text after what the posting adds")
    pieces = _pieces(text, min(first_budget, rest_budget), 1)
    parts: list[str] = []
    current = ""
    for piece in pieces:
        budget = first_budget if not parts else rest_budget
        if current and size(current) + size(piece) > budget:
            parts.append(current)
            current = piece
        else:
            current += piece
    if current:
        parts.append(current)
    return parts
