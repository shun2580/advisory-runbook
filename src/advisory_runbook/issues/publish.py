"""Make the GitHub issues of a run: one per event of the report, from the runbook already built.

For each event of the report (the result of the runbook step says which have a Markdown):

* ``new_release`` / ``new_cve``: one issue whose body is the runbook. Before making it, the
  issues labelled ``advisory-runbook`` (closed ones too) are listed and the one whose first lines
  hold this event's mark is looked for; if there is one, nothing is made (``already_exists``).
  So a run that stopped after making the issue and before recording it does not make it twice.
* ``advisory_update``: the update note is posted as a **comment** on the issue that holds the
  mark of the same advisory (a closed issue too; it is not reopened). The comment starts with a
  mark of this very update, so the same update is not posted twice. When no issue holds the
  advisory, an issue of the update alone is made (label ``advisory-update``), with the same marks.
* an event whose runbook failed gets nothing (``not_attempted``).

A failure of one event (GitHub refuses, the runbook file cannot be read, a text cannot be made
short enough) is that event's ``failed`` item with a one-line reason; the others go on.

Before a text is posted, every mention and reference outside code is put in a code span
(``sanitize``). A text longer than ``split.LIMIT_BYTES`` is cut at headings: the first part is the
body, the rest follows as comments, and the body ends with a line saying so. The search API is
not used (its index lags); the issue list is.

Nothing here sends a notification, reads the recorded state or decides whether an event counts as
done. ``docs/issue.md`` is the description for a reader.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from advisory_runbook.events import AdvisoryUpdate, NewCve, NewRelease, Report
from advisory_runbook.github.api import GitHubApi, GitHubError, Issue
from advisory_runbook.issues import markers, split
from advisory_runbook.issues.layout import Lang, labels_of, title_of, words
from advisory_runbook.issues.markers import Marks
from advisory_runbook.issues.model import (
    Action,
    PublishItem,
    PublishResult,
)
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.runbook.pipeline import EventResult, RunbookResult

#: The label every issue made here carries; the list that the duplicate check reads is the
#: issues with this label.
SEARCH_LABEL = "advisory-runbook"

_MAX_REASON = 300


class _Failed(Exception):
    """An event could not be published; ``item`` carries what is known (an issue that exists)."""

    def __init__(self, reason: str, issue: Issue | None = None, comment_urls: Sequence[str] = ()):
        reason = " ".join(reason.split())[:_MAX_REASON] or "failed"
        super().__init__(reason)
        self.reason = reason
        self.issue = issue
        self.comment_urls = tuple(comment_urls)


@dataclass
class _Entry:
    issue: Issue
    marks: Marks


@dataclass
class _Context:
    api: GitHubApi
    lang: Lang
    entries: list[_Entry] | None = None
    ensured: set[str] = field(default_factory=set)

    # -- the list of issues, read once ---------------------------------------------------

    def _all(self) -> list[_Entry]:
        if self.entries is None:
            issues = self.api.list_issues(label=SEARCH_LABEL, state="all")
            self.entries = [_Entry(i, markers.read_marks(i.body)) for i in issues]
            self.entries.sort(key=lambda e: e.issue.number)
        return self.entries

    def by_event_key(self, event_key: str) -> _Entry | None:
        want = markers.encode(event_key)
        return next((e for e in self._all() if e.marks.event_key == want), None)

    def by_advisory(self, advisory_key: str) -> _Entry | None:
        want = markers.encode(advisory_key)
        return next((e for e in self._all() if want in e.marks.advisories), None)

    def remember(self, issue: Issue) -> None:
        entries = self._all()
        entries[:] = [e for e in entries if e.issue.number != issue.number]
        entries.append(_Entry(issue, markers.read_marks(issue.body)))
        entries.sort(key=lambda e: e.issue.number)

    def ensure_labels(self, labels: Sequence[str]) -> None:
        for name in labels:
            if name not in self.ensured:
                self.api.ensure_label(name)
                self.ensured.add(name)


# ---------------------------------------------------------------------------
# putting a text together
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Posting:
    """What to post for one text: the first body (or comment) and the comments that follow."""

    first: str
    rest: tuple[str, ...]


def _compose(markdown: str, head: Sequence[str], continuation_value: str, lang: Lang) -> Posting:
    """``head`` (the marks) + the text, cut into parts when it does not fit.

    The first part holds the marks and, when there are more parts, a ``parts`` mark and the line
    that says the text goes on. Every further part is a comment that starts with a continuation
    mark. Joining the text of the parts gives ``markdown`` back exactly.
    """
    text = neutralize(markdown)
    sep = "\n\n"
    single = sep.join(["\n".join(head), text])
    if split.size(single) <= split.LIMIT_BYTES:
        return Posting(single, ())
    notice = words(lang).continues
    widest = 9999
    head_multi = "\n".join([*head, markers.parts_mark(widest)])
    first_budget = (
        split.LIMIT_BYTES - split.size(head_multi + sep) - split.size(sep + notice + "\n")
    )
    cont = markers.continuation_mark(continuation_value, widest, widest)
    rest_budget = split.LIMIT_BYTES - split.size(cont + sep)
    try:
        parts = split.split_text(text, first_budget, rest_budget)
    except split.TooLong as exc:
        raise _Failed(f"the text is too long for GitHub and cannot be split: {exc}") from exc
    count = len(parts)
    first_head = "\n".join([*head, markers.parts_mark(count)])
    first = f"{first_head}{sep}{parts[0]}{sep}{notice}\n"
    rest = tuple(
        f"{markers.continuation_mark(continuation_value, n, count)}{sep}{part}"
        for n, part in enumerate(parts[1:], start=2)
    )
    return Posting(first, rest)


def _read(path: str | None) -> str:
    if path is None:
        raise _Failed("the runbook has no file")
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise _Failed(f"could not read the runbook file: {type(exc).__name__}") from exc


# ---------------------------------------------------------------------------
# one event
# ---------------------------------------------------------------------------


def _series_complete(ctx: _Context, entry: _Entry, value: str) -> bool:
    """Whether the continuation comments of an issue that went on in comments are all there."""
    if entry.marks.parts <= 1:
        return True
    comments = ctx.api.list_comments(entry.issue.number)
    merged = markers.merge(markers.read_marks(c.body) for c in comments)
    return markers.has_all(merged, value, entry.marks.parts)


def _supersede(ctx: _Context, entry: _Entry, value: str) -> None:
    """Take the marks off an issue whose continuation is incomplete and close it, so that a
    complete one can be made in its place."""
    note = words(ctx.lang).superseded
    body = (
        f"{markers.mark('superseded', value)}\n\n{note}\n\n{markers.strip_marks(entry.issue.body)}"
    )
    updated = ctx.api.update_issue(entry.issue.number, body=body, state="closed")
    ctx.remember(updated)


def _make_issue(
    ctx: _Context,
    *,
    title: str,
    labels: Sequence[str],
    head: Sequence[str],
    continuation_value: str,
    markdown: str,
) -> tuple[Issue, list[str]]:
    posting = _compose(markdown, head, continuation_value, ctx.lang)
    ctx.ensure_labels(labels)
    issue = ctx.api.create_issue(title=title, body=posting.first, labels=labels)
    ctx.remember(issue)
    urls: list[str] = []
    for text in posting.rest:
        try:
            urls.append(ctx.api.create_comment(issue.number, text).html_url)
        except GitHubError as exc:
            raise _Failed(
                f"the issue was made but a continuation comment failed: {exc}", issue, urls
            ) from exc
    return issue, urls


def _success(action: Action, issue: Issue, comment_urls: Sequence[str] = ()) -> dict[str, object]:
    return {
        "status": "success",
        "action": action,
        "issue_number": issue.number,
        "issue_url": issue.html_url,
        "comment_urls": tuple(comment_urls),
    }


def _runbook_issue(
    ctx: _Context, event: NewRelease | NewCve, rr: EventResult, markdown: str
) -> dict[str, object]:
    key = rr.event_key
    existing = ctx.by_event_key(key)
    if existing is not None:
        if _series_complete(ctx, existing, key):
            return _success("already_exists", existing.issue)
        _supersede(ctx, existing, key)
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    head = [markers.event_key_mark(key)]
    for adv in advisories:
        mark = markers.advisory_mark(event.product.value, adv.advisory_id)
        if mark not in head:
            head.append(mark)
    labels = labels_of(
        event, needs_review=rr.needs_review, unverified_commands=rr.unverified_commands
    )
    issue, urls = _make_issue(
        ctx,
        title=title_of(event, ctx.lang),
        labels=labels,
        head=head,
        continuation_value=key,
        markdown=markdown,
    )
    return _success("created", issue, urls)


def _update_issue(
    ctx: _Context, event: AdvisoryUpdate, rr: EventResult, markdown: str
) -> dict[str, object]:
    adv = event.advisory
    product = event.product.value
    akey = markers.advisory_key(product, adv.advisory_id)
    value = markers.update_value(product, adv.advisory_id, adv.content_hash())
    update_enc = markers.encode(value)
    target = ctx.by_advisory(akey)
    if target is not None:
        if update_enc in target.marks.updates:  # the update-only issue made for this update
            if _series_complete(ctx, target, rr.event_key):
                return _success("update_issue_exists", target.issue)
            _supersede(ctx, target, rr.event_key)
        else:
            return _comment_update(
                ctx, target, value, update_enc, product, adv.advisory_id, event, markdown
            )
    head = [
        markers.event_key_mark(rr.event_key),
        markers.advisory_mark(product, adv.advisory_id),
        markers.update_mark(product, adv.advisory_id, adv.content_hash()),
    ]
    issue, urls = _make_issue(
        ctx,
        title=title_of(event, ctx.lang),
        labels=labels_of(event, needs_review=rr.needs_review, unverified_commands=0),
        head=head,
        continuation_value=rr.event_key,
        markdown=markdown,
    )
    return _success("update_issue_created", issue, urls)


def _comment_update(
    ctx: _Context,
    target: _Entry,
    value: str,
    update_enc: str,
    product: str,
    advisory_id: str,
    event: AdvisoryUpdate,
    markdown: str,
) -> dict[str, object]:
    comments = ctx.api.list_comments(target.issue.number)
    parsed = [(c, markers.read_marks(c.body)) for c in comments]
    first = next(((c, m) for c, m in parsed if update_enc in m.updates), None)
    if first is not None:
        c, m = first
        if m.parts > 1:
            merged = markers.merge(mk for _, mk in parsed)
            if not markers.has_all(merged, value, m.parts):
                raise _Failed(
                    "the update was posted but its continuation comments are incomplete",
                    target.issue,
                )
        return _success("comment_exists", target.issue, [c.html_url])
    head = [markers.update_mark(product, advisory_id, event.advisory.content_hash())]
    posting = _compose(markdown, head, value, ctx.lang)
    urls: list[str] = []
    try:
        for text in (posting.first, *posting.rest):
            urls.append(ctx.api.create_comment(target.issue.number, text).html_url)
    except GitHubError as exc:
        raise _Failed(f"posting the update comment failed: {exc}", target.issue, urls) from exc
    return _success("commented", target.issue, urls)


# ---------------------------------------------------------------------------
# the whole report
# ---------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(text.split())[:_MAX_REASON] or "failed"


def _item(
    event: NewRelease | NewCve | AdvisoryUpdate, rr: EventResult, **fields: object
) -> PublishItem:
    return PublishItem.model_validate(
        {
            "event_key": rr.event_key,
            "kind": rr.kind,
            "product": event.product,
            **fields,
        }
    )


def publish_events(
    report: Report, result: RunbookResult, *, api: GitHubApi, lang: Lang
) -> PublishResult:
    """Make the issue (or comment) of every event of ``report`` whose runbook succeeded.

    ``result`` is the result of ``runbook`` for the same report: its entries are the report's
    events in the same order (anything else is a ``ValueError``: they do not belong together).
    GitHub is read and written through ``api`` only. Nothing is raised for an event that fails:
    it is ``failed`` in the result, and the next event is processed.
    """
    if len(result.results) != len(report.events):
        raise ValueError("the runbook result does not belong to this report (different length)")
    ctx = _Context(api=api, lang=lang)
    items: list[PublishItem] = []
    for position, (event, rr) in enumerate(zip(report.events, result.results, strict=True)):
        if rr.index != position or rr.kind != event.kind or rr.product != event.product:
            raise ValueError(
                f"the runbook result does not belong to this report (entry {position})"
            )
        if rr.status == "failed":
            items.append(_item(event, rr, status="not_attempted"))
            continue
        try:
            markdown = _read(rr.markdown_path)
            if isinstance(event, AdvisoryUpdate):
                done = _update_issue(ctx, event, rr, markdown)
            else:
                done = _runbook_issue(ctx, event, rr, markdown)
            items.append(_item(event, rr, **done))
        except _Failed as failure:
            extra: dict[str, object] = {}
            if failure.issue is not None:
                extra = {
                    "issue_number": failure.issue.number,
                    "issue_url": failure.issue.html_url,
                    "comment_urls": failure.comment_urls,
                }
            items.append(
                _item(event, rr, status="failed", stage="issue", reason=failure.reason, **extra)
            )
        except GitHubError as exc:
            items.append(
                _item(event, rr, status="failed", stage="issue", reason=_one_line(str(exc)))
            )
        except Exception as exc:  # a broken piece must not stop the other events
            items.append(
                _item(
                    event,
                    rr,
                    status="failed",
                    stage="issue",
                    reason=f"unexpected error: {type(exc).__name__}",
                )
            )
    return PublishResult(results=tuple(items))
