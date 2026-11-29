"""Check what the skill returned against the input it was given.

A runbook is built only from an output that passes **every** check below. Any one failing
means: no runbook, and a failure that says which check and why (one line).

1. the shape fits (``output.RunbookOutput``: required fields, types, no unknown field);
2. every CVE that was handed in is present, none that was not, none twice;
3. every ``quote`` is found literally in the official text of **that** CVE;
4. ``needs_review`` false -> at least one condition; true -> a reason (and a reason only then);
   and the criteria rest on conditions that exist: every number a criterion names is a position
   in its CVE's ``conditions``; an ``applicable`` / ``not_applicable`` criterion names at least
   one; with no condition at all, ``needs_review`` is true and every criterion is
   ``needs_review`` (nothing can be called applicable or not applicable without a condition);
5. every evidence URL of a CVE is one of the URLs that were handed in **for that CVE** (a URL
   handed in for another CVE is refused: a CVE's evidence must not be another CVE's page);
6. severity, affected versions and fixed versions are not in the output (the script puts them
   in from the source). The models have no such field, so the document fails as an unknown
   field; this module reports that case as check 6.

Which text the quote is compared with
-------------------------------------
``Advisory.evidence_text`` as the sources store it: **already decoded**. nginx's XML is parsed
(``&lt;`` is ``<``, ``&mdash;`` is ``—``, ``<br/>`` is a newline, runs of whitespace are one
space); the JSON sources (Apache, PHP's GHSA, Node.js) carry their text as written. The quote
is compared with that form. A quote that keeps an entity reference (``&lt;``) does not match
and fails: the skill is handed the decoded text and must quote it.

Before the comparison the only thing done to either side is collapsing each run of whitespace
(space, tab, newline, other Unicode whitespace) into one space. Nothing else: no case folding,
no replacing of quotation marks or dashes, no trimming (a quote that begins or ends with a
space must match that space too), no Unicode normalisation.

What is handed to the skill (``claude_input``)
----------------------------------------------
Only advisories that have an official text (``evidence_text``) **and** at least one CVE id can
be handed over: the skill's answer is keyed by CVE id and every quote needs a text. The others
are not dropped silently: ``ClaudeInput.skipped`` lists them with the reason, and the caller
must show them in the runbook as needing review. The CVE ids of the handed-over advisories
are the set check 2 compares with. One CVE may be carried by several advisories (Node.js) and
one advisory may carry several CVEs: a CVE's texts are all texts of the advisories that carry
it, and a quote is accepted when it is found in any one of them. The same goes for the URLs: a
CVE's URLs are the evidence URLs of the advisories that carry it (``ClaudeInput.urls``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import ValidationError

from advisory_runbook.events import NewCve, NewRelease
from advisory_runbook.runbook.output import CveRunbook, RunbookOutput

#: Field names whose presence is reported as check 6 (the script supplies these facts).
FORBIDDEN_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "severity",
        "affected_versions",
        "fixed_versions",
        "affected",
        "fixed",
        "versions",
        "vulnerable",
        "vulnerable_versions",
        "patched",
        "patched_versions",
        "affected_version",
        "fixed_version",
    }
)

_WS_RE = re.compile(r"\s+")
_MAX_LISTED = 3
_MAX_SNIPPET = 60


def normalize_text(text: str) -> str:
    """Collapse every run of whitespace into one space. Nothing else (see the module doc)."""
    return _WS_RE.sub(" ", text)


# ---------------------------------------------------------------------------
# what is handed to the skill
# ---------------------------------------------------------------------------

SkipReason = Literal["no_text", "no_cve_id"]


@dataclass(frozen=True)
class SkippedAdvisory:
    """An advisory that cannot be handed to the skill, and why."""

    advisory_id: str
    reasons: tuple[SkipReason, ...]


@dataclass(frozen=True)
class ClaudeInput:
    """The official texts, by CVE id, and the advisories that could not be handed over."""

    texts: Mapping[str, tuple[str, ...]]
    skipped: tuple[SkippedAdvisory, ...]
    #: The evidence URLs handed over with each CVE (those of the advisories that carry it).
    #: Check 5 holds a CVE's ``evidence_urls`` to its own entry here and to nothing wider: a CVE
    #: without an entry may cite no URL.
    urls: Mapping[str, tuple[str, ...]]

    @property
    def cve_ids(self) -> frozenset[str]:
        return frozenset(self.texts)


def claude_input(event: NewRelease | NewCve) -> ClaudeInput:
    """The texts of an event that go to the skill (see the module doc for the rule)."""
    if isinstance(event, NewRelease):
        advisories = event.advisories
    elif isinstance(event, NewCve):
        advisories = (event.advisory,)
    else:
        raise TypeError(f"no runbook text is built for {type(event).__name__}")
    texts: dict[str, list[str]] = {}
    urls: dict[str, list[str]] = {}
    skipped: list[SkippedAdvisory] = []
    for adv in advisories:
        text = adv.evidence_text
        reasons: list[SkipReason] = []
        if text is None:
            reasons.append("no_text")
        if not adv.cve_ids:
            reasons.append("no_cve_id")
        if text is None or reasons:
            skipped.append(SkippedAdvisory(adv.advisory_id, tuple(reasons)))
            continue
        for cve in adv.cve_ids:
            bucket = texts.setdefault(cve, [])
            if text not in bucket:
                bucket.append(text)
            url_bucket = urls.setdefault(cve, [])
            url_bucket.extend(u for u in adv.evidence_urls if u not in url_bucket)
    return ClaudeInput(
        texts={cve: tuple(t) for cve, t in texts.items()},
        skipped=tuple(skipped),
        urls={cve: tuple(u) for cve, u in urls.items()},
    )


# ---------------------------------------------------------------------------
# result
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Failure:
    """One failed check (1-6) and a one-line reason."""

    check: int
    reason: str

    def __str__(self) -> str:
        return f"check {self.check}: {self.reason}"


@dataclass(frozen=True)
class Valid:
    output: RunbookOutput


@dataclass(frozen=True)
class Invalid:
    """At least one check failed. ``failures`` is in check order, one entry per check."""

    failures: tuple[Failure, ...]

    @property
    def check(self) -> int:
        return self.failures[0].check

    @property
    def reason(self) -> str:
        return self.failures[0].reason

    def __str__(self) -> str:
        return "; ".join(str(f) for f in self.failures)


ValidationResult = Valid | Invalid


# ---------------------------------------------------------------------------
# helpers for one-line reasons
# ---------------------------------------------------------------------------


def _snippet(text: str) -> str:
    one = normalize_text(text).strip()
    if len(one) > _MAX_SNIPPET:
        one = one[: _MAX_SNIPPET - 1] + "…"
    return repr(one)


def _join(messages: list[str]) -> str:
    shown = "; ".join(messages[:_MAX_LISTED])
    rest = len(messages) - _MAX_LISTED
    return f"{shown} (+{rest} more)" if rest > 0 else shown


def _loc(loc: tuple[int | str, ...]) -> str:
    return ".".join(str(p) for p in loc) if loc else "(document)"


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


def _check_shape(raw: str) -> tuple[RunbookOutput | None, list[Failure]]:
    try:
        return RunbookOutput.model_validate_json(raw), []
    except ValidationError as exc:
        forbidden: list[str] = []
        other: list[str] = []
        for err in exc.errors():
            loc = err["loc"]
            if err["type"] == "extra_forbidden" and loc and str(loc[-1]) in FORBIDDEN_FIELDS:
                forbidden.append(_loc(loc))
            else:
                other.append(f"{_loc(loc)}: {err['msg']}")
        failures: list[Failure] = []
        if other:
            failures.append(Failure(1, _join(other)))
        if forbidden:
            failures.append(
                Failure(
                    6,
                    "not allowed in the output (the script supplies severity and versions): "
                    + _join(forbidden),
                )
            )
        failures.sort(key=lambda f: f.check)
        return None, failures


def _check_cves(output: RunbookOutput, expected: frozenset[str]) -> list[Failure]:
    seen: list[str] = [c.cve_id for c in output.cves]
    duplicated = sorted({c for c in seen if seen.count(c) > 1})
    missing = sorted(expected - set(seen))
    unknown = sorted(set(seen) - expected)
    parts: list[str] = []
    if missing:
        parts.append("missing from the output: " + ", ".join(missing))
    if unknown:
        parts.append("not in the input: " + ", ".join(unknown))
    if duplicated:
        parts.append("given more than once: " + ", ".join(duplicated))
    return [Failure(2, "; ".join(parts))] if parts else []


def _check_quotes(output: RunbookOutput, claude_in: ClaudeInput) -> list[Failure]:
    problems: list[str] = []
    for cve in output.cves:
        official = claude_in.texts.get(cve.cve_id)
        if official is None:
            continue  # not an input CVE: already check 2; there is no text to compare with
        normalized = [normalize_text(t) for t in official]
        for i, cond in enumerate(cve.conditions, start=1):
            quote = normalize_text(cond.quote)
            if not any(quote in text for text in normalized):
                problems.append(
                    f"{cve.cve_id} condition {i}: quote is not in the official text: "
                    f"{_snippet(cond.quote)}"
                )
    return [Failure(3, _join(problems))] if problems else []


def _check_criteria(cve: CveRunbook) -> list[str]:
    """The criteria of one CVE against its conditions (a part of check 4)."""
    problems: list[str] = []
    count = len(cve.conditions)
    for i, crit in enumerate(cve.criteria, start=1):
        where = f"{cve.cve_id} criterion {i}"
        if crit.verdict != "needs_review" and count == 0:
            problems.append(
                f"{where} is {crit.verdict} but the CVE has no condition "
                "(only needs_review can be said without one)"
            )
            continue
        missing = sorted({n for n in crit.condition_numbers if n > count})
        if missing:
            numbers = ", ".join(str(n) for n in missing)
            problems.append(
                f"{where} names condition {numbers} but the CVE has {count} condition"
                f"{'' if count == 1 else 's'}"
            )
        if crit.verdict != "needs_review" and not crit.condition_numbers:
            problems.append(f"{where} is {crit.verdict} but names no condition")
    return problems


def _check_review(output: RunbookOutput) -> list[Failure]:
    problems: list[str] = []
    for cve in output.cves:
        if cve.needs_review:
            if cve.review_reason is None:
                problems.append(f"{cve.cve_id}: needs_review is true but there is no reason")
        else:
            if not cve.conditions:
                problems.append(f"{cve.cve_id}: needs_review is false but conditions is empty")
            if cve.review_reason is not None:
                problems.append(f"{cve.cve_id}: a reason is given but needs_review is false")
        problems.extend(_check_criteria(cve))
    return [Failure(4, _join(problems))] if problems else []


def _check_urls(output: RunbookOutput, claude_in: ClaudeInput) -> list[Failure]:
    """Each CVE may cite only the URLs handed in for **that** CVE (``claude_in.urls``)."""
    handed_in = {u for urls in claude_in.urls.values() for u in urls}
    foreign_problems: list[str] = []
    other_problems: list[str] = []
    for cve in output.cves:
        if cve.cve_id not in claude_in.texts:
            continue  # not an input CVE: already check 2; it has no URLs of its own
        own = claude_in.urls.get(cve.cve_id, ())
        foreign = [u for u in cve.evidence_urls if u not in handed_in]
        elsewhere = [u for u in cve.evidence_urls if u in handed_in and u not in own]
        if foreign:
            foreign_problems.append(f"{cve.cve_id}: " + ", ".join(_snippet(u) for u in foreign))
        if elsewhere:
            other_problems.append(f"{cve.cve_id}: " + ", ".join(_snippet(u) for u in elsewhere))
    parts: list[str] = []
    if foreign_problems:
        parts.append("URL not among those handed in: " + _join(foreign_problems))
    if other_problems:
        parts.append("URL handed in for another CVE only: " + _join(other_problems))
    return [Failure(5, "; ".join(parts))] if parts else []


def validate_for_input(claude_in: ClaudeInput, raw: str) -> ValidationResult:
    """Run checks 1-6 of ``raw`` (the skill's output text) against what was handed in.

    If the shape fails (checks 1 and 6) nothing else can be checked and only those failures
    are returned. Otherwise checks 2-5 all run and every failing check is reported.
    """
    output, failures = _check_shape(raw)
    if output is None:
        return Invalid(tuple(failures))
    failures.extend(_check_cves(output, claude_in.cve_ids))
    failures.extend(_check_quotes(output, claude_in))
    failures.extend(_check_review(output))
    failures.extend(_check_urls(output, claude_in))
    if failures:
        return Invalid(tuple(failures))
    return Valid(output)


def validate_output(event: NewRelease | NewCve, raw: str) -> ValidationResult:
    """``validate_for_input`` for the texts and URLs of one event (see ``claude_input``)."""
    return validate_for_input(claude_input(event), raw)
