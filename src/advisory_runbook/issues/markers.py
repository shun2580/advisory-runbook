"""The invisible marks that tie an issue (or a comment) to what it was made for.

A mark is an HTML comment on a line of its own::

    <!-- advisory-runbook:event_key=nginx:release:1.30.3 -->
    <!-- advisory-runbook:advisory=nginx:CVE-2026-100001 -->
    <!-- advisory-runbook:content=nginx:CVE-2026-100001:<content hash> -->
    <!-- advisory-runbook:update=nginx:CVE-2026-100001:<content hash> -->
    <!-- advisory-runbook:part=<event key>:1/3 -->

They are how a later run finds what an earlier run made, so that nothing is made twice:

* ``event_key``: the event the issue was made for (``events`` ids, stable across runs);
* ``advisory``: one per advisory the issue is about (``<product>:<advisory id>``); an update of
  that advisory is posted on the issue that carries this mark;
* ``content``: one per advisory of a runbook issue: the content hash of the advisory when the
  issue was made. A later run that finds the issue for the same event (the record did not move
  after the issue was made) compares it with the advisory as it is now, so a change in between is
  posted as an update and not swallowed. An issue made before this mark existed has none: its
  advisories count as possibly changed;
* ``update``: one update already posted (in the body of an update-only issue, or at the head of
  an update comment); the content hash tells one update of an advisory from the next;
* ``part``: a text that did not fit in one body and continues in comments; every part (the body
  and each comment) carries ``part=<value>:<number>/<total>``, so a missing part can be told.

Only the **leading block** of a body (the marks at the very top, before anything else) or the
first line of a comment is read. A text further down (a quotation from an official text that
looks like a mark, say) is never taken for one.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Final

PREFIX: Final = "advisory-runbook:"

_MARK_RE = re.compile(r"^<!-- advisory-runbook:([a-z_]+)=(\S+) -->$")
_SAFE_RE = re.compile(r"[A-Za-z0-9._:/-]")


def encode(value: str) -> str:
    """A value that can sit in a mark: every character outside ``A-Za-z0-9._:/-`` becomes
    ``%XX`` (UTF-8), and ``--`` is broken up, so that nothing can end the comment early.

    Equal values give equal text, so marks are compared as text.
    """
    out = "".join(
        ch if _SAFE_RE.fullmatch(ch) else "".join(f"%{b:02X}" for b in ch.encode("utf-8"))
        for ch in value
    )
    while "--" in out:
        out = out.replace("--", "-%2D")
    return out


def mark(kind: str, value: str) -> str:
    return f"<!-- {PREFIX}{kind}={encode(value)} -->"


def event_key_mark(event_key: str) -> str:
    return mark("event_key", event_key)


def advisory_key(product: str, advisory_id: str) -> str:
    return f"{product}:{advisory_id}"


def advisory_mark(product: str, advisory_id: str) -> str:
    return mark("advisory", advisory_key(product, advisory_id))


def update_value(product: str, advisory_id: str, content_hash: str) -> str:
    return f"{advisory_key(product, advisory_id)}:{content_hash}"


def update_mark(product: str, advisory_id: str, content_hash: str) -> str:
    return mark("update", update_value(product, advisory_id, content_hash))


def content_mark(product: str, advisory_id: str, content_hash: str) -> str:
    return mark("content", update_value(product, advisory_id, content_hash))


def part_mark(value: str, number: int, total: int) -> str:
    """The mark of part ``number`` of ``total`` of a text that went on in comments. ``value`` is
    the event key (an issue) or the ``update`` value (a comment of an update)."""
    return mark("part", f"{value}:{number}/{total}")


_PART_RE = re.compile(r"^(.+):(\d+)/(\d+)$")


@dataclass(frozen=True)
class Marks:
    """The marks found at the head of a text, values still encoded.

    ``parts`` are the ``part`` marks as ``(value, number, total)``.
    """

    event_key: str | None = None
    advisories: frozenset[str] = field(default_factory=frozenset)
    updates: frozenset[str] = field(default_factory=frozenset)
    contents: frozenset[str] = field(default_factory=frozenset)
    parts: frozenset[tuple[str, int, int]] = field(default_factory=frozenset)


def read_marks(text: str) -> Marks:
    """The marks in the leading block of ``text`` (empty ``Marks`` when there are none)."""
    found: dict[str, list[str]] = {}
    for line in text.lstrip("\ufeff").splitlines():
        m = _MARK_RE.match(line.strip())
        if m is None:
            break
        found.setdefault(m.group(1), []).append(m.group(2))
    parts: set[tuple[str, int, int]] = set()
    for raw in found.get("part", []):
        pm = _PART_RE.match(raw)
        if pm is not None and 1 <= int(pm.group(2)) <= int(pm.group(3)):
            parts.add((pm.group(1), int(pm.group(2)), int(pm.group(3))))
    return Marks(
        event_key=found["event_key"][0] if "event_key" in found else None,
        advisories=frozenset(found.get("advisory", [])),
        updates=frozenset(found.get("update", [])),
        contents=frozenset(found.get("content", [])),
        parts=frozenset(parts),
    )


def part_state(want: str, marks: Iterable[Marks]) -> tuple[int, frozenset[int]] | None:
    """How many parts a text has and which of them were seen, from the marks of its body and
    comments put together. ``want`` is the encoded value of its part marks. ``None`` when no part
    mark of it was seen: the text was not cut. When marks disagree on the total, the largest
    total counts (the safe side: more parts are then missing)."""
    seen = [(n, total) for m in marks for v, n, total in m.parts if v == want]
    if not seen:
        return None
    total = max(t for _, t in seen)
    return total, frozenset(n for n, t in seen if t == total)


def strip_marks(text: str) -> str:
    """``text`` without its leading block of marks (and the blank lines after it)."""
    lines = text.split("\n")
    i = 0
    while i < len(lines) and _MARK_RE.match(lines[i].strip()):
        i += 1
    return "\n".join(lines[i:]).lstrip("\n")
