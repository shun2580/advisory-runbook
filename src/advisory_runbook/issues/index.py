"""The issues made by this tool, read once, and the look-up of what a run already made.

``IssueIndex`` lists the issues labelled ``advisory-runbook`` (closed ones too) the first time it
is asked, and keeps that list up to date as issues are made or replaced during the run, so a run
reads the list once however many events it has. The search API is not used (its index lags).

``IssueIndex.find_existing(event)`` is the look-up that every step that would otherwise spend
work on an event (run the skill, make an issue) can use first: it answers with the issue that
was made for the event, or ``None``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease
from advisory_runbook.github.api import Comment, GitHubApi, Issue
from advisory_runbook.issues import markers
from advisory_runbook.issues.layout import LABEL_UPDATE
from advisory_runbook.issues.markers import Marks
from advisory_runbook.issues.model import Action
from advisory_runbook.runbook.pipeline import event_key

#: The label every issue made here carries. The list that the duplicate look-up reads is the
#: issues with this label.
SEARCH_LABEL: Final = "advisory-runbook"

Event = NewRelease | NewCve | AdvisoryUpdate


@dataclass
class Entry:
    issue: Issue
    marks: Marks


@dataclass(frozen=True)
class Found:
    """What was made earlier for an event.

    * ``action``: what a run reports for it (``already_exists``, ``update_issue_exists``,
      ``comment_exists``).
    * ``entry``: the issue (the one that holds the update comment, for ``comment_exists``).
    * ``own``: the issue was made for this very event (its ``event_key`` mark is the event's), so
      this run's text for the event is the text that should be there.
    * ``comment``: the update comment found (``comment_exists`` only); ``comments`` are all the
      comments of the issue that were read to find it.
    * ``part_value``: the encoded value of the part marks of the text: the issue's own
      ``event_key`` for an issue, the ``update`` value for a comment.
    """

    action: Action
    entry: Entry
    own: bool
    part_value: str
    comment: Comment | None = None
    comments: tuple[Comment, ...] = ()


class IssueIndex:
    def __init__(self, api: GitHubApi) -> None:
        self.api = api
        self._entries: list[Entry] | None = None

    # -- the list, read once ----------------------------------------------------------------

    def entries(self) -> list[Entry]:
        if self._entries is None:
            issues = self.api.list_issues(label=SEARCH_LABEL, state="all")
            self._entries = sorted(
                (Entry(i, markers.read_marks(i.body)) for i in issues), key=lambda e: e.issue.number
            )
        return self._entries

    def remember(self, issue: Issue) -> None:
        """Take an issue just made (or just changed) into the list."""
        entries = self.entries()
        entries[:] = [e for e in entries if e.issue.number != issue.number]
        entries.append(Entry(issue, markers.read_marks(issue.body)))
        entries.sort(key=lambda e: e.issue.number)

    def by_event_key(self, key: str) -> Entry | None:
        """The issue (the lowest number) whose head holds the mark of ``key``."""
        want = markers.encode(key)
        return next((e for e in self.entries() if e.marks.event_key == want), None)

    def by_advisory(
        self, product: str, advisory_id: str, *, runbooks_only: bool = False
    ) -> Entry | None:
        """The issue (the lowest number) whose head holds the mark of the advisory.

        ``runbooks_only`` leaves out the issues of an update alone: they hold a note of what
        changed, not the runbook of the advisory.
        """
        want = markers.encode(markers.advisory_key(product, advisory_id))
        return next(
            (
                e
                for e in self.entries()
                if want in e.marks.advisories
                and not (runbooks_only and LABEL_UPDATE in e.issue.labels)
            ),
            None,
        )

    # -- the look-up ------------------------------------------------------------------------

    def find(self, event: Event, key: str | None = None) -> Found | None:
        """What was made earlier for ``event``, or ``None``.

        * ``new_release``: the issue with the event's mark.
        * ``new_cve``: the issue with the event's mark, or else one with the mark of the advisory
          (a release issue made by hand carries it).
        * ``advisory_update``: the update-only issue made for this very update, or else a comment
          that starts with the mark of this very update (on the issue of the advisory).
        """
        key = key if key is not None else event_key(event)
        if isinstance(event, AdvisoryUpdate):
            return self._find_update(event, key)
        entry = self.by_event_key(key)
        own = entry is not None
        if entry is None and isinstance(event, NewCve):
            entry = self.by_advisory(
                event.product.value, event.advisory.advisory_id, runbooks_only=True
            )
        if entry is None:
            return None
        return Found("already_exists", entry, own, entry.marks.event_key or "")

    def _find_update(self, event: AdvisoryUpdate, key: str) -> Found | None:
        adv = event.advisory
        product = event.product.value
        value = markers.update_value(product, adv.advisory_id, adv.content_hash())
        update_enc = markers.encode(value)
        target = self.by_advisory(product, adv.advisory_id)
        if target is None:
            return None
        if update_enc in target.marks.updates:
            own = target.marks.event_key == markers.encode(key)
            return Found("update_issue_exists", target, own, target.marks.event_key or "")
        comments = tuple(self.api.list_comments(target.issue.number))
        for comment in comments:
            if update_enc in markers.read_marks(comment.body).updates:
                return Found("comment_exists", target, True, update_enc, comment, comments)
        return None

    def find_existing(self, event: Event) -> Issue | None:
        """The issue that was made for ``event`` (or that holds its comment), or ``None``."""
        found = self.find(event)
        return found.entry.issue if found is not None else None
