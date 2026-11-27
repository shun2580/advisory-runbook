"""The invisible marks that tie an issue (or a comment) to what it was made for.

A mark is an HTML comment on a line of its own::

    <!-- advisory-runbook:event_key=nginx:release:1.30.3 -->
    <!-- advisory-runbook:advisory=nginx:CVE-2026-100001 -->
    <!-- advisory-runbook:update=nginx:CVE-2026-100001:<content hash> -->
    <!-- advisory-runbook:parts=3 -->
    <!-- advisory-runbook:continuation=<event key>:2/3 -->

They are how a later run finds what an earlier run made, so that nothing is made twice:

* ``event_key``: the event the issue was made for (``events`` ids, stable across runs);
* ``advisory``: one per advisory the issue is about (``<product>:<advisory id>``); an update of
  that advisory is posted on the issue that carries this mark;
* ``update``: one update already posted (in the body of an update-only issue, or at the head of
  an update comment); the content hash tells one update of an advisory from the next;
* ``parts`` / ``continuation``: a text that did not fit in one body and continues in comments.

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


def parts_mark(parts: int) -> str:
    return mark("parts", str(parts))


def continuation_mark(value: str, number: int, parts: int) -> str:
    return mark("continuation", f"{value}:{number}/{parts}")


@dataclass(frozen=True)
class Marks:
    """The marks found at the head of a text, values still encoded."""

    event_key: str | None = None
    advisories: frozenset[str] = field(default_factory=frozenset)
    updates: frozenset[str] = field(default_factory=frozenset)
    continuations: frozenset[str] = field(default_factory=frozenset)
    parts: int = 1


def read_marks(text: str) -> Marks:
    """The marks in the leading block of ``text`` (empty ``Marks`` when there are none)."""
    found: dict[str, list[str]] = {}
    for line in text.lstrip("\ufeff").splitlines():
        m = _MARK_RE.match(line.strip())
        if m is None:
            break
        found.setdefault(m.group(1), []).append(m.group(2))
    parts = 1
    for raw in found.get("parts", []):
        if raw.isdigit() and int(raw) > 1:
            parts = int(raw)
    return Marks(
        event_key=found["event_key"][0] if "event_key" in found else None,
        advisories=frozenset(found.get("advisory", [])),
        updates=frozenset(found.get("update", [])),
        continuations=frozenset(found.get("continuation", [])),
        parts=parts,
    )


def has_all(marks: Marks, continuation_value: str, parts: int) -> bool:
    """Whether ``marks`` (of every comment of an issue put together by the caller) hold the
    continuation marks ``2..parts`` of ``continuation_value``."""
    want = {encode(f"{continuation_value}:{n}/{parts}") for n in range(2, parts + 1)}
    return want <= marks.continuations


def merge(items: Iterable[Marks]) -> Marks:
    """All the continuation marks of several texts as one ``Marks``."""
    conts: set[str] = set()
    for m in items:
        conts |= m.continuations
    return Marks(continuations=frozenset(conts))


def strip_marks(text: str) -> str:
    """``text`` without its leading block of marks (and the blank lines after it)."""
    lines = text.split("\n")
    i = 0
    while i < len(lines) and _MARK_RE.match(lines[i].strip()):
        i += 1
    return "\n".join(lines[i:]).lstrip("\n")
