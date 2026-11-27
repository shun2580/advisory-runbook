"""The processed-record file: what has already been seen, per product.

The file is plain JSON in the repository (format in ``docs/state.md``). This module
holds its models, the fingerprint of an advisory, and atomic load / save.

Reading is strict on purpose: an unreadable or invalid file raises ``StateError`` and
nothing is written. Silently starting over would turn every published advisory into a
"first run" and swallow genuinely new ones.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from advisory_runbook.models import Advisory, Product, Release, Severity

SCHEMA_VERSION: Final = 1


class StateError(Exception):
    """The state file cannot be read or is not valid. Never fixed up silently."""


class _Rec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


def text_digest(text: str | None) -> str | None:
    """sha256 of the advisory text (the text itself is not stored in the file)."""
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ReleaseRecord(_Rec):
    first_seen_at: AwareDatetime
    released_on: date | None


class AdvisoryRecord(_Rec):
    """Fingerprint of an advisory: the hash, plus enough fields to say *what* changed."""

    first_seen_at: AwareDatetime
    updated_at: AwareDatetime
    content_hash: str
    severity: Severity | None
    cve_ids: tuple[str, ...]
    affected_versions: tuple[str, ...]
    fixed_versions: tuple[str, ...]
    no_fix_stated: bool = False
    title: str | None = None
    workaround_sha256: str | None = None
    evidence_text_sha256: str | None
    evidence_urls: tuple[str, ...]
    review_reasons: tuple[str, ...]


class ProductState(_Rec):
    initialized_at: AwareDatetime
    updated_at: AwareDatetime
    #: Only releases that carry a security fix are recorded (key = version). A release
    #: that later gains the security tag therefore shows up as new.
    releases: dict[str, ReleaseRecord]
    #: Every advisory the source published at the time seen (key = advisory_id).
    advisories: dict[str, AdvisoryRecord]


class State(_Rec):
    schema_version: Literal[1] = SCHEMA_VERSION
    #: When the tool first ran (``None`` = never). A product first read *after* this time
    #: (its first fetch failed) is not a "first run": what was published since is reported.
    initialized_at: AwareDatetime | None = None
    products: dict[Product, ProductState]


def empty_state() -> State:
    return State(products={})


def tool_initialized_at(state: State) -> AwareDatetime | None:
    """When the tool first ran, or ``None`` if the record shows it never did."""
    if state.initialized_at is not None:
        return state.initialized_at
    # A record written before the top-level time existed: its oldest product time.
    times = [p.initialized_at for p in state.products.values()]
    return min(times) if times else None


def release_record(release: Release, now: AwareDatetime) -> ReleaseRecord:
    return ReleaseRecord(first_seen_at=now, released_on=release.released_on)


def advisory_record(
    advisory: Advisory, *, first_seen_at: AwareDatetime, updated_at: AwareDatetime
) -> AdvisoryRecord:
    return AdvisoryRecord(
        first_seen_at=first_seen_at,
        updated_at=updated_at,
        content_hash=advisory.content_hash(),
        severity=advisory.severity,
        cve_ids=tuple(sorted(advisory.cve_ids)),
        affected_versions=advisory.affected_versions,
        fixed_versions=tuple(sorted(advisory.fixed_versions)),
        no_fix_stated=advisory.no_fix_stated,
        title=advisory.title,
        workaround_sha256=text_digest(advisory.workaround),
        evidence_text_sha256=text_digest(advisory.evidence_text),
        evidence_urls=tuple(sorted(advisory.evidence_urls)),
        review_reasons=tuple(sorted(advisory.review_reasons)),
    )


def dump_state(state: State) -> str:
    """Stable text form: sorted keys, 2-space indent, final newline (small git diffs)."""
    data = json.loads(state.model_dump_json())
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def parse_state(text: str) -> State:
    try:
        return State.model_validate_json(text)
    except ValidationError as exc:
        raise StateError(f"state file is not valid: {exc}") from exc


def load_state(path: Path) -> State:
    """Return the state in ``path``; a **missing** file is the empty state (first run).

    Anything else wrong with the file raises ``StateError``.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return empty_state()
    except (OSError, UnicodeDecodeError) as exc:
        raise StateError(f"cannot read state file {path}: {exc}") from exc
    try:
        return parse_state(text)
    except StateError as exc:
        raise StateError(f"{path}: {exc}") from exc


def save_state(path: Path, state: State) -> bool:
    """Write ``state`` atomically; return ``False`` (and do not touch the file) if unchanged."""
    text = dump_state(state)
    try:
        if path.read_text(encoding="utf-8") == text:
            return False
    except (FileNotFoundError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True
