"""Fenced code blocks of a Markdown text, told apart line by line (shared by ``sanitize`` and
``split``: both must treat the same lines as inside a fence)."""

from __future__ import annotations

import re

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def opening(line: str) -> str | None:
    """The run of backticks or tildes if ``line`` opens a fenced block, else ``None``."""
    m = _FENCE_RE.match(line)
    return m.group(1) if m is not None else None


def closes(line: str, fence: str) -> bool:
    """Whether ``line`` closes the block opened by ``fence``: a run of the same character, at
    least as long, with nothing after it but spaces."""
    run = opening(line)
    return run is not None and run[0] == fence[0] and len(run) >= len(fence) and line.strip() == run
