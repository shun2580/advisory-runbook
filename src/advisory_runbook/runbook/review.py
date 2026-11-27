"""Two facts about a finished runbook that the issue and the notice need: does it hold anything to
review, and how many commands does it show that the rule files do not hold.

Both are worked out **when the runbook is built**, from the same data the Markdown is built from
(the event, the skill's validated output and the rule set). The Markdown is never read back.

"Needs review" is true when the runbook prints a to-review mark anywhere. That is every place
the builders write one:

* the "items to verify" section of the overview (``header.review_lines``: the one place that
  decides what that section holds);
* an advisory without a CVE id, or without a readable fixed version that the source does not
  state as "no fix" (marked in the table of the overview);
* an event without any CVE id;
* a CVE event for which no fixed series could be read, and an nginx event with no fixed version
  at all (the overview says the series could not be read);
* an advisory that could not be handed to the skill (no official text or no CVE id: the section
  of advisories that could not be checked, and the section of a CVE without an official text);
* a CVE the skill itself marked ``needs_review``, one with no condition or no criterion (the
  runbook says so), and a criterion whose verdict is ``needs_review``.

The tests build runbooks of many shapes and hold ``needs_review`` against the words in the
Markdown, so a new mark added to the builders without a change here is caught.

An advisory update is a short note: it needs review when the collection step raised a note, when
the advisory has no CVE id yet, or when the reasons to review are what changed.
"""

from __future__ import annotations

from dataclasses import dataclass

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease
from advisory_runbook.models import Product
from advisory_runbook.runbook.header import review_lines
from advisory_runbook.runbook.output import RunbookOutput
from advisory_runbook.runbook.rules import RuleSet
from advisory_runbook.runbook.validate import claude_input


@dataclass(frozen=True)
class ReviewFacts:
    needs_review: bool = False
    #: Commands shown in the runbook that are not in the rule files (one per command entry).
    unverified_commands: int = 0


def review_facts(event: NewRelease | NewCve, output: RunbookOutput, rules: RuleSet) -> ReviewFacts:
    """The facts for a runbook built from ``event`` and the validated ``output``."""
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    review = (
        bool(review_lines(event))
        or not any(a.cve_ids for a in advisories)
        or any(not a.cve_ids or (not a.fixed_versions and not a.no_fix_stated) for a in advisories)
        or (isinstance(event, NewCve) and not event.series)
        or (event.product is Product.NGINX and not any(a.fixed_versions for a in advisories))
        or bool(claude_input(event).skipped)
    )
    unverified = 0
    for cve in output.cves:
        review = review or cve.needs_review or not cve.conditions or not cve.criteria
        review = review or any(c.verdict == "needs_review" for c in cve.criteria)
        unverified += len(rules.unverified(event.product, (c.command for c in cve.commands)))
    return ReviewFacts(needs_review=review, unverified_commands=unverified)


def update_facts(event: AdvisoryUpdate) -> ReviewFacts:
    """The facts for the note built from an advisory update (it shows no command)."""
    review = (
        bool(event.review_note)
        or not event.advisory.cve_ids
        or any(c.field == "review_reasons" for c in event.changes)
    )
    return ReviewFacts(needs_review=review)
