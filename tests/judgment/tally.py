"""How the judgment tests count what a runbook concluded against what was expected.

Most pairs have an expected verdict, so a result either matches it, differs from it, or swaps
``applicable`` and ``not_applicable`` (a wrong direction). A pair whose advisory wording reads two
ways is expected as ``ambiguous``: it is counted in none of those, and is listed on its own with
the verdict of every run side by side. A run that called such a pair ``not_applicable`` is also
named, because that is the side that can miss an affected system; it is reported, never hidden.

Nothing here talks to Docker or reads a runbook. ``docs/judgment-tests.md`` (section 14) says why.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from tests.judgment.cases import Expectation

#: What a runbook can conclude for one CVE in one container.
Observed = Literal["applicable", "not_applicable", "needs_review"]

#: The column a single run falls in. ``ambiguous`` is a column of its own.
Outcome = Literal["match", "mismatch", "wrong_direction", "ambiguous"]

_OPPOSITE: Final[dict[str, str]] = {
    "applicable": "not_applicable",
    "not_applicable": "applicable",
}

Key = tuple[str, str]  # (cve, case_id)


def classify(expectation: Expectation, observed: Observed) -> Outcome:
    """Put one run of one pair in a column.

    ``wrong_direction`` is the case of ``applicable`` and ``not_applicable`` swapped; it is also a
    mismatch (``Tally.mismatched`` includes it) and is counted again on its own so that it can be
    named first.
    """
    if expectation.verdict == "ambiguous":
        return "ambiguous"
    if observed == expectation.verdict:
        return "match"
    if _OPPOSITE.get(expectation.verdict) == observed:
        return "wrong_direction"
    return "mismatch"


@dataclass(frozen=True)
class Tally:
    """The counts of a set of runs. ``ambiguous`` pairs are outside ``matched``/``mismatched``."""

    matched: int
    mismatched: int  # every run that differs from its expectation, wrong directions included
    wrong_direction: int  # of ``mismatched``: applicable and not_applicable swapped
    #: pair -> the verdict of each run, in run order, as the runbook gave it
    ambiguous: Mapping[Key, tuple[Observed, ...]] = field(default_factory=dict)
    #: the runs of an ambiguous pair that said ``not_applicable``: the side that can miss
    missed_side: Mapping[Key, tuple[int, ...]] = field(default_factory=dict)  # 1-based run numbers

    @property
    def ambiguous_runs(self) -> int:
        return sum(len(runs) for runs in self.ambiguous.values())

    @property
    def counted(self) -> int:
        """Runs that were counted as a match or a mismatch (not the ambiguous ones)."""
        return self.matched + self.mismatched

    @property
    def total(self) -> int:
        return self.counted + self.ambiguous_runs


def tally(expectations: Iterable[Expectation], runs: Mapping[Key, Sequence[Observed]]) -> Tally:
    """Count ``runs`` (pair -> the verdict of each run) against ``expectations``.

    Every expected pair must have at least one run, and every run must belong to an expected pair:
    a pair that was not run or an unknown pair is a fault of the caller, not a result.
    """
    expected = {(e.cve, e.case_id): e for e in expectations}
    if set(runs) != set(expected):
        missing = sorted(set(expected) - set(runs))
        unknown = sorted(set(runs) - set(expected))
        raise ValueError(f"runs do not match the expectations: missing={missing} unknown={unknown}")
    matched = mismatched = wrong_direction = 0
    ambiguous: dict[Key, tuple[Observed, ...]] = {}
    missed_side: dict[Key, tuple[int, ...]] = {}
    for key, expectation in expected.items():
        verdicts = tuple(runs[key])
        if not verdicts:
            raise ValueError(f"no run for {key}")
        if expectation.verdict == "ambiguous":
            ambiguous[key] = verdicts
            numbers = tuple(n for n, v in enumerate(verdicts, start=1) if v == "not_applicable")
            if numbers:
                missed_side[key] = numbers
            continue
        for verdict in verdicts:
            outcome = classify(expectation, verdict)
            if outcome == "match":
                matched += 1
            else:
                mismatched += 1
                if outcome == "wrong_direction":
                    wrong_direction += 1
    return Tally(matched, mismatched, wrong_direction, ambiguous, missed_side)
