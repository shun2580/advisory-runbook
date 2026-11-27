"""Prepare what the skill is handed: one empty folder holding ``input.json`` and ``evidence/``.

Nothing else goes into the folder (no rule files: the skill reads those from the plugin; no
severity, affected versions or fixed versions: the script puts those into the runbook itself).

``input.json``::

    {"product": "nginx|apache|php|node", "version": "<version>", "language": "ja|en",
     "cves": [{"cve_id": "CVE-...", "evidence_file": "evidence/CVE-....txt", "urls": ["..."]}]}

* ``evidence/<CVE id>.txt`` holds the advisory's ``evidence_text`` byte for byte (UTF-8, no
  newline translation): it is the text the quotes are checked against.
* ``urls`` are the evidence URLs of the advisories that carry the CVE. The union over all
  CVEs is the set of URLs the output may cite (``PreparedInput.urls``).

Which advisories are handed over is decided **once**, by ``validate.claude_input`` (the same
count the validation uses): an advisory needs an official text *and* a CVE id. The others are
not handed over and are listed in ``PreparedInput.skipped`` (never dropped silently).

One CVE carried by several advisories (Node.js) has several texts. The file then holds them one
after another, each unchanged, with ``TEXT_SEPARATOR`` between them. A quote that runs across the
separator is in no single text, so the validation refuses it: that is the safe side.

For a ``new_cve`` event there is no single release; ``version`` is the releases the CVE was
attached to, joined by ``, ``, or ``unknown`` when the source names none.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from advisory_runbook.events import NewCve, NewRelease
from advisory_runbook.models import CVE_ID_RE, Advisory
from advisory_runbook.runbook.validate import ClaudeInput, SkippedAdvisory, claude_input

#: What the skill is told to do. ``<plugin>:<skill>`` then the file to read.
PROMPT: Final = "/advisory-runbook:advisory-runbook input.json"

INPUT_FILE: Final = "input.json"
EVIDENCE_DIR: Final = "evidence"

#: Between two texts of one CVE in its evidence file. A line of its own so that it cannot be
#: mistaken for part of either text.
TEXT_SEPARATOR: Final = "\n\n----\n\n"

UNKNOWN_VERSION: Final = "unknown"

_ASCII_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class InputError(Exception):
    """The input folder could not be prepared (a message of one line)."""


@dataclass(frozen=True)
class PreparedInput:
    """What was written, and what the validation needs."""

    claude_in: ClaudeInput
    #: The URLs the output may cite: the union of every CVE's ``urls``.
    urls: tuple[str, ...]

    @property
    def skipped(self) -> tuple[SkippedAdvisory, ...]:
        return self.claude_in.skipped

    @property
    def has_cves(self) -> bool:
        return bool(self.claude_in.texts)


def event_version(event: NewRelease | NewCve) -> str:
    if isinstance(event, NewRelease):
        return event.release.version
    return ", ".join(event.release_versions) or UNKNOWN_VERSION


def _advisories(event: NewRelease | NewCve) -> tuple[Advisory, ...]:
    return event.advisories if isinstance(event, NewRelease) else (event.advisory,)


def _urls_by_cve(event: NewRelease | NewCve, cves: Iterable[str]) -> dict[str, list[str]]:
    """The evidence URLs of the advisories that were handed over and carry each CVE."""
    wanted = set(cves)
    urls: dict[str, list[str]] = {cve: [] for cve in wanted}
    for adv in _advisories(event):
        if adv.evidence_text is None:
            continue  # not handed over (see ``claude_input``)
        for cve in adv.cve_ids:
            if cve in wanted:
                for url in adv.evidence_urls:
                    if url not in urls[cve]:
                        urls[cve].append(url)
    return urls


def evidence_file_text(texts: Iterable[str]) -> str:
    """The text of one CVE's evidence file: its texts, each unchanged."""
    return TEXT_SEPARATOR.join(texts)


def prepare_input(event: NewRelease | NewCve, workdir: Path, lang: str) -> PreparedInput:
    """Write ``input.json`` and ``evidence/<CVE id>.txt`` into ``workdir``.

    ``workdir`` must be an existing **empty** folder: the skill is run inside it, and a folder
    with anything else in it is refused (nothing is written). Raises ``InputError``.
    """
    if lang not in ("ja", "en"):
        raise InputError(f"unknown language {lang!r} (use ja or en)")
    if not workdir.is_dir():
        raise InputError(f"the work folder does not exist: {workdir}")
    if any(workdir.iterdir()):
        raise InputError(f"the work folder is not empty: {workdir}")
    claude_in = claude_input(event)
    cve_ids = sorted(claude_in.texts)
    for cve in cve_ids:
        # The CVE id is a file name: it must be the plain form (the models already enforce it).
        if not CVE_ID_RE.match(cve) or not _ASCII_SAFE_RE.match(cve):
            raise InputError(f"not a plain CVE id, refused as a file name: {cve!r}")
    urls = _urls_by_cve(event, cve_ids)
    evidence = workdir / EVIDENCE_DIR
    evidence.mkdir()
    entries: list[dict[str, object]] = []
    for cve in cve_ids:
        rel = f"{EVIDENCE_DIR}/{cve}.txt"
        data = evidence_file_text(claude_in.texts[cve]).encode("utf-8")
        (workdir / rel).write_bytes(data)
        entries.append({"cve_id": cve, "evidence_file": rel, "urls": urls[cve]})
    document = {
        "product": event.product.value,
        "version": event_version(event),
        "language": lang,
        "cves": entries,
    }
    (workdir / INPUT_FILE).write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    union: list[str] = []
    for cve in cve_ids:
        for url in urls[cve]:
            if url not in union:
                union.append(url)
    return PreparedInput(claude_in=claude_in, urls=tuple(union))
