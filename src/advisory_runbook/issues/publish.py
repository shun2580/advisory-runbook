"""Make the GitHub issues of a run: one per event of the report, from the runbook already built.

For each event of the report:

* ``new_release`` / ``new_cve``: one issue whose body is the runbook. Before making it, the
  issues labelled ``advisory-runbook`` (closed ones too) are listed and the one whose first lines
  hold this event's mark is looked for (for a ``new_cve``, the mark of its advisory counts too);
  if there is one, nothing is made (``already_exists``). So a run that stopped after making the
  issue and before recording it does not make it twice.
* ``advisory_update``: the update note is posted as a **comment** on the issue that holds the
  mark of the same advisory (a closed issue too; it is not reopened). The comment starts with a
  mark of this very update, so the same update is not posted twice. When no issue holds the
  advisory, an issue of the update alone is made (label ``advisory-update``), with the same marks.
* an event whose runbook failed, or that has no entry in the runbook result (the skill was not
  run for it), is still looked up: an issue made earlier for it counts as done
  (``already_exists``); with none, it is ``not_attempted``.

An issue made for ``new_release`` / ``new_cve`` carries, for each advisory, a ``content`` mark with
the content hash the advisory had then. When such an issue is found for an event (the earlier run
stopped before the record moved) and the advisory is not as the issue has it, the change is posted
on that issue as an update comment, built from the facts alone (no skill run): it names the hash
the issue was made from and the hash now, because the old content is not kept. An issue with no
``content`` mark (made before the mark existed, or by hand) counts as possibly changed. The same
update is not posted twice (its comment carries the ``update`` mark). The item stays
``already_exists`` (the record of what is done depends on that value); the URLs of these comments
are in its ``caught_up_urls`` as well as its ``comment_urls``, which is how the notice step knows a
change was written and says so (``update_commented``).

When an incomplete issue is replaced by a whole one, the new issue's address is left as a comment
on the old one, which is closed. If that comment cannot be left, the event fails (the new issue
exists and its address is in the reason): the old issue pointing nowhere is not passed over
silently.

A new issue is checked once it is made: the answer to the create call lists the labels it really
got (GitHub drops them without a word when the token has no push access), and an issue that lacks
one of the labels asked for is ``failed``, not a success.

A failure of one event (GitHub refuses, the runbook file cannot be read, a text cannot be made
short enough) is that event's ``failed`` item with a one-line reason; the others go on.

Before a text is posted, every mention and reference outside code is put in a code span
(``sanitize``). A text longer than ``split.LIMIT_BYTES`` is cut at headings: the first part is the
body, the rest follows as comments, every part carries a ``part`` mark, and the body ends with a
line saying so. When a text that was cut is found with parts missing (the run that made it
stopped), the missing parts are added when this run's text is the same as what is already there;
if it is not the same, an issue is replaced by a whole one made now, and where that cannot be done
the event fails. A text is never left half posted as a success.

Nothing here sends a notification, reads the recorded state or decides whether an event counts as
done. ``docs/issue.md`` is the description for a reader.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from advisory_runbook.events import AdvisoryUpdate, FieldChange, NewCve, NewRelease, Report
from advisory_runbook.github.api import Comment, GitHubApi, GitHubError, Issue
from advisory_runbook.issues import markers, split
from advisory_runbook.issues.index import Found, IssueIndex
from advisory_runbook.issues.layout import LABEL_BASE, Lang, issue_title, labels_of, words
from advisory_runbook.issues.model import Action, PublishItem, PublishResult
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.models import Advisory
from advisory_runbook.runbook.pipeline import EventResult, RunbookResult, event_key
from advisory_runbook.runbook.update import build_update

_MAX_REASON = 300


class _Failed(Exception):
    """An event could not be published; the issue that exists is carried (if there is one)."""

    def __init__(self, reason: str, issue: Issue | None = None, comment_urls: Sequence[str] = ()):
        reason = " ".join(reason.split())[:_MAX_REASON] or "failed"
        super().__init__(reason)
        self.reason = reason
        self.issue = issue
        self.comment_urls = tuple(comment_urls)


@dataclass
class _Context:
    index: IssueIndex
    lang: Lang
    ensured: set[str]

    @property
    def api(self) -> GitHubApi:
        return self.index.api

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

    @property
    def texts(self) -> tuple[str, ...]:
        return (self.first, *self.rest)


def _compose(markdown: str, head: Sequence[str], value: str, lang: Lang) -> Posting:
    """``head`` (the marks) + the text, cut into parts when it does not fit.

    Every part carries a ``part`` mark. The first part holds the head and, when there are more
    parts, the line that says the text goes on. Every further part is a comment that starts with
    its mark. Joining the text of the parts gives ``markdown`` back exactly.
    """
    text = neutralize(markdown)
    sep = "\n\n"
    single = sep.join(["\n".join(head), text])
    if split.size(single) <= split.LIMIT_BYTES:
        return Posting(single, ())
    notice = words(lang).continues
    widest = 9999
    head_multi = "\n".join([*head, markers.part_mark(value, widest, widest)])
    first_budget = (
        split.LIMIT_BYTES - split.size(head_multi + sep) - split.size(sep + notice + "\n")
    )
    cont = markers.part_mark(value, widest, widest)
    rest_budget = split.LIMIT_BYTES - split.size(cont + sep)
    try:
        parts = split.split_text(text, first_budget, rest_budget)
    except split.TooLong as exc:
        raise _Failed(f"the text is too long for GitHub and cannot be split: {exc}") from exc
    count = len(parts)
    first_head = "\n".join([*head, markers.part_mark(value, 1, count)])
    first = f"{first_head}{sep}{parts[0]}{sep}{notice}\n"
    rest = tuple(
        f"{markers.part_mark(value, n, count)}{sep}{part}"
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


def _head_of(event: NewRelease | NewCve | AdvisoryUpdate, key: str) -> list[str]:
    """The marks at the head of the issue made for ``event``."""
    product = event.product.value
    if isinstance(event, AdvisoryUpdate):
        adv = event.advisory
        return [
            markers.event_key_mark(key),
            markers.advisory_mark(product, adv.advisory_id),
            markers.update_mark(product, adv.advisory_id, adv.content_hash()),
        ]
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    head = [markers.event_key_mark(key)]
    for adv in advisories:
        mark = markers.advisory_mark(product, adv.advisory_id)
        if mark not in head:
            head.append(mark)
    for adv in advisories:
        mark = markers.content_mark(product, adv.advisory_id, adv.content_hash())
        if mark not in head:
            head.append(mark)
    return head


def _success(action: Action, issue: Issue, comment_urls: Sequence[str] = ()) -> dict[str, object]:
    return {
        "status": "success",
        "action": action,
        "issue_number": issue.number,
        "issue_url": issue.html_url,
        "comment_urls": tuple(comment_urls),
    }


# ---------------------------------------------------------------------------
# a text that went on in comments, found with parts missing
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Gap:
    total: int
    missing: tuple[int, ...]
    #: The text posted so far, by part number (the body or comment as it is on GitHub).
    texts: dict[int, str]
    comments: tuple[Comment, ...]


def _same(a: str, b: str) -> bool:
    return a.replace("\r\n", "\n") == b.replace("\r\n", "\n")


def _gap(ctx: _Context, found: Found) -> _Gap | None:
    """``None`` when the text of ``found`` is whole (or was never cut); else what is missing."""
    issue = found.entry.issue
    if found.comment is not None:  # a comment series: the comments were read to find it
        comments = found.comments
        body_marks: list[markers.Marks] = []
        body_text: dict[int, str] = {}
    else:
        if markers.part_state(found.part_value, [found.entry.marks]) is None:
            return None
        comments = tuple(ctx.api.list_comments(issue.number))
        body_marks = [found.entry.marks]
        body_text = {1: issue.body}
    comment_marks = [(c, markers.read_marks(c.body)) for c in comments]
    state = markers.part_state(found.part_value, [*body_marks, *(m for _, m in comment_marks)])
    if state is None:
        return None
    total, seen = state
    if seen >= set(range(1, total + 1)):
        return None
    texts = dict(body_text)
    for comment, marks in comment_marks:
        for value, number, count in marks.parts:
            if value == found.part_value and count == total:
                texts[number] = comment.body
    missing = tuple(n for n in range(1, total + 1) if n not in seen)
    return _Gap(total, missing, texts, comments)


def _fits(gap: _Gap, posting: Posting) -> bool:
    """This run's text is what is posted already (so the missing parts can be added to it).

    The last part is not compared: it ends with the time the runbook was made.
    """
    if len(posting.texts) != gap.total:
        return False
    return all(_same(text, posting.texts[n - 1]) for n, text in gap.texts.items() if n != gap.total)


def _fill(ctx: _Context, found: Found, gap: _Gap, posting: Posting) -> list[str]:
    issue = found.entry.issue
    urls: list[str] = []
    for n in gap.missing:
        try:
            urls.append(ctx.api.create_comment(issue.number, posting.texts[n - 1]).html_url)
        except GitHubError as exc:
            raise _Failed(f"adding a missing part failed: {exc}", issue, urls) from exc
    return urls


def _supersede(ctx: _Context, found: Found) -> Issue:
    """Take the marks off an issue that went on in comments and is missing some, and close it, so
    that a whole one can be made in its place. The closed issue is returned."""
    issue = found.entry.issue
    key = found.entry.marks.event_key or ""
    note = words(ctx.lang).superseded
    body = f"{markers.mark('superseded', key)}\n\n{note}\n\n{markers.strip_marks(issue.body)}"
    try:
        updated = ctx.api.update_issue(issue.number, body=body, state="closed")
    except GitHubError as exc:
        raise _Failed(f"could not replace the incomplete issue: {exc}", issue) from exc
    ctx.index.remember(updated)
    return updated


def _resolve(ctx: _Context, found: Found, posting: Posting | None) -> dict[str, object] | Issue:
    """Report ``found`` as done, once its text is whole.

    Whole already: done. Parts missing and ``posting`` is the same text: add them. Not the same,
    for an issue made for this event: replace it (the closed old issue is returned and the caller
    makes a new one). Anything else: the event fails, because the text cannot be made whole.
    """
    gap = _gap(ctx, found)
    issue = found.entry.issue
    if gap is None:
        return _success(found.action, issue, [found.comment.html_url] if found.comment else [])
    where = f"part {', '.join(str(n) for n in gap.missing)} of {gap.total}"
    if posting is not None and _fits(gap, posting):
        return _success(found.action, issue, _fill(ctx, found, gap, posting))
    if posting is not None and found.own and found.comment is None:
        return _supersede(ctx, found)
    reason = (
        f"#{issue.number} was posted in parts and {where} are missing; "
        "the runbook cannot be added to it"
        if posting is None
        else f"#{issue.number} was posted in parts and {where} are missing, and this run's text "
        "differs from what is posted"
    )
    raise _Failed(reason, issue)


# ---------------------------------------------------------------------------
# making
# ---------------------------------------------------------------------------


def _make_issue(
    ctx: _Context,
    *,
    title: str,
    labels: Sequence[str],
    head: Sequence[str],
    value: str,
    markdown: str,
) -> tuple[Issue, list[str]]:
    posting = _compose(markdown, head, value, ctx.lang)
    ctx.ensure_labels(labels)
    issue = ctx.api.create_issue(title=title, body=posting.first, labels=labels)
    ctx.index.remember(issue)
    urls: list[str] = []
    for text in posting.rest:
        try:
            urls.append(ctx.api.create_comment(issue.number, text).html_url)
        except GitHubError as exc:
            raise _Failed(
                f"the issue was made but a continuation comment failed: {exc}", issue, urls
            ) from exc
    _check_labels(issue, labels, urls)
    return issue, urls


def _check_labels(issue: Issue, wanted: Sequence[str], comment_urls: Sequence[str]) -> None:
    """GitHub drops the labels of a new issue without a word when the token has no push access
    ("Labels are silently dropped otherwise", docs/ci.md section 3). The answer to the create
    call lists the labels the issue really got: every wanted label must be in it, or the event
    fails (an issue without its labels is not a success; ``advisory-runbook`` is what the next run
    finds it by). Label names do not differ by letter case on GitHub.
    """
    have = {name.casefold() for name in issue.labels}
    missing = [name for name in wanted if name.casefold() not in have]
    if missing:
        reason = (
            f"#{issue.number} was made but GitHub did not put these labels on it: "
            f"{', '.join(missing)} (the token may lack push access)"
        )
        if LABEL_BASE.casefold() in {name.casefold() for name in missing}:
            reason += f"; without {LABEL_BASE} the next run cannot find it and may make it again"
        raise _Failed(reason, issue, comment_urls)


def _post_comment(
    ctx: _Context, target: Issue, head: Sequence[str], value: str, markdown: str
) -> list[str]:
    posting = _compose(markdown, head, value, ctx.lang)
    urls: list[str] = []
    try:
        for text in posting.texts:
            urls.append(ctx.api.create_comment(target.number, text).html_url)
    except GitHubError as exc:
        raise _Failed(f"posting the update comment failed: {exc}", target, urls) from exc
    return urls


_HASH_RE = re.compile(r"[0-9a-f]{64}")


def _old_hash(marks: markers.Marks, product: str, advisory: Advisory) -> str | None:
    """The hash the issue was made from, for ``advisory``; ``None`` when it has none (or has two
    that disagree, which is as good as none)."""
    prefix = markers.encode(markers.advisory_key(product, advisory.advisory_id)) + ":"
    found = {
        value[len(prefix) :]
        for value in marks.contents
        if value.startswith(prefix) and _HASH_RE.fullmatch(value[len(prefix) :])
    }
    return found.pop() if len(found) == 1 else None


def _catch_up(ctx: _Context, event: NewRelease | NewCve, found: Found) -> list[str]:
    """Post as updates the changes of the event's advisories that the found issue does not have.

    An issue found for a ``new_release`` / ``new_cve`` was made by an earlier run that stopped
    before the record moved, so the record will now move to the advisory as it is **today**. If
    the advisory changed in between, nothing else would ever say so. The issue's ``content`` mark
    tells which content it was made from; an update comment tells which content it was brought up
    to (its ``update`` mark). An advisory whose hash is in neither is posted as an update, built
    from the facts alone (the old text is not kept, so it names the two hashes). An issue with no
    ``content`` mark counts as possibly changed. Returns the URLs of the comments posted.
    """
    product = event.product.value
    entry = found.entry
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    behind: list[tuple[Advisory, str]] = []
    for adv in advisories:
        value = markers.update_value(product, adv.advisory_id, adv.content_hash())
        enc = markers.encode(value)
        if enc not in entry.marks.contents and enc not in entry.marks.updates:
            behind.append((adv, value))
    if not behind:
        return []
    number = entry.issue.number
    try:
        comments = ctx.api.list_comments(number)
    except GitHubError as exc:
        raise _Failed(f"could not read the comments of #{number}: {exc}", entry.issue) from exc
    posted = {u for c in comments for u in markers.read_marks(c.body).updates}
    versions = event.release_versions if isinstance(event, NewCve) else (event.release.version,)
    series = event.series if isinstance(event, NewCve) else (event.series,)
    urls: list[str] = []
    for adv, value in behind:
        if markers.encode(value) in posted:
            continue
        note = AdvisoryUpdate(
            product=event.product,
            advisory=adv,
            changes=(
                FieldChange(
                    field="content_hash",
                    old=_old_hash(entry.marks, product, adv),
                    new=adv.content_hash(),
                ),
            ),
            release_versions=versions,
            series=series,
            review_note=event.review_note,
        )
        head = [markers.update_mark(product, adv.advisory_id, adv.content_hash())]
        try:
            urls += _post_comment(ctx, entry.issue, head, value, build_update(note, ctx.lang))
        except _Failed as failure:
            raise _Failed(
                failure.reason, failure.issue, [*urls, *failure.comment_urls]
            ) from failure
    return urls


def _leave_address(ctx: _Context, old: Issue, new: Issue, comment_urls: Sequence[str] = ()) -> None:
    """Say on the closed old issue where the new one is (a person who lands on the old one can
    follow it). The text is passed through ``neutralize`` like every other text posted; the URL
    is the one GitHub gave for the new issue and a URL is left alone there.

    When the comment cannot be left the event fails, with both numbers and the new address in the
    reason: the new issue exists, and a closed issue that points nowhere is not to be passed over
    silently. The next run finds the new issue and counts the event done; the address is then
    left by hand.
    """
    text = neutralize(words(ctx.lang).replaced_by.format(url=new.html_url))
    try:
        ctx.api.create_comment(old.number, text)
    except GitHubError as exc:
        raise _Failed(
            f"the new issue {new.html_url} was made, but its address could not be left on the"
            f" replaced #{old.number}: {exc}",
            new,
            comment_urls,
        ) from exc


def _compose_for(
    event: NewRelease | NewCve | AdvisoryUpdate, key: str, found: Found, markdown: str, lang: Lang
) -> Posting:
    """This run's text for an event that was found, composed the way it was posted."""
    if isinstance(event, AdvisoryUpdate) and found.comment is not None:  # an update comment
        adv, product = event.advisory, event.product.value
        head = [markers.update_mark(product, adv.advisory_id, adv.content_hash())]
        value = markers.update_value(product, adv.advisory_id, adv.content_hash())
        return _compose(markdown, head, value, lang)
    return _compose(markdown, _head_of(event, key), key, lang)


def _publish(
    ctx: _Context,
    event: NewRelease | NewCve | AdvisoryUpdate,
    rr: EventResult | None,
    key: str,
) -> dict[str, object]:
    """Publish one event. ``rr`` is ``None`` or failed when there is no runbook to post."""
    found = ctx.index.find(event, key)
    replaced: Issue | None = None
    markdown: str | None = None
    read_failure: _Failed | None = None
    if rr is not None and rr.status == "success":
        try:
            markdown = _read(rr.markdown_path)
        except _Failed as failure:
            read_failure = failure
    if found is not None:
        posting: Posting | None = None
        if markdown is not None:
            try:
                posting = _compose_for(event, key, found, markdown, ctx.lang)
            except _Failed:
                posting = None
        done = _resolve(ctx, found, posting)
        if not isinstance(done, Issue):
            if found.action == "already_exists" and not isinstance(event, AdvisoryUpdate):
                caught = _catch_up(ctx, event, found)
                if caught:
                    posted = done["comment_urls"]
                    assert isinstance(posted, tuple)
                    done = {
                        **done,
                        "comment_urls": (*posted, *caught),
                        "caught_up_urls": tuple(caught),
                    }
            return done
        replaced = done
        # the incomplete issue was replaced: make a whole one below (``markdown`` is set)
    elif markdown is None:
        if read_failure is not None:
            raise read_failure
        return {"status": "not_attempted"}
    assert markdown is not None and rr is not None
    if isinstance(event, AdvisoryUpdate):
        return _make_update(ctx, event, rr, key, markdown, replaced)
    issue, urls = _make_issue(
        ctx,
        title=issue_title(event, ctx.lang),
        labels=labels_of(
            event, needs_review=rr.needs_review, unverified_commands=rr.unverified_commands
        ),
        head=_head_of(event, key),
        value=key,
        markdown=markdown,
    )
    if replaced is not None:
        _leave_address(ctx, replaced, issue, urls)
    return _success("created", issue, urls)


def _make_update(
    ctx: _Context,
    event: AdvisoryUpdate,
    rr: EventResult,
    key: str,
    markdown: str,
    replaced: Issue | None = None,
) -> dict[str, object]:
    adv = event.advisory
    product = event.product.value
    target = ctx.index.by_advisory(product, adv.advisory_id)
    if target is not None:
        value = markers.update_value(product, adv.advisory_id, adv.content_hash())
        head = [markers.update_mark(product, adv.advisory_id, adv.content_hash())]
        urls = _post_comment(ctx, target.issue, head, value, markdown)
        return _success("commented", target.issue, urls)
    issue, urls = _make_issue(
        ctx,
        title=issue_title(event, ctx.lang),
        labels=labels_of(event, needs_review=rr.needs_review, unverified_commands=0),
        head=_head_of(event, key),
        value=key,
        markdown=markdown,
    )
    if replaced is not None:
        _leave_address(ctx, replaced, issue, urls)
    return _success("update_issue_created", issue, urls)


# ---------------------------------------------------------------------------
# the whole report
# ---------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(text.split())[:_MAX_REASON] or "failed"


def _item(event: NewRelease | NewCve | AdvisoryUpdate, key: str, **fields: object) -> PublishItem:
    return PublishItem.model_validate(
        {"event_key": key, "kind": event.kind, "product": event.product, **fields}
    )


def publish_events(
    report: Report,
    result: RunbookResult,
    *,
    api: GitHubApi,
    lang: Lang,
    index: IssueIndex | None = None,
) -> PublishResult:
    """Make the issue (or comment) of every event of ``report`` whose runbook succeeded.

    ``result`` is the result of ``runbook`` for the same report. Its entries are tied to the
    report's events by ``event_key``; an event with no entry, or whose entry failed, is only
    looked up (an issue made earlier counts as done; with none it is ``not_attempted``). An entry
    for an event that is not in the report is a ``ValueError``: they do not belong together.

    GitHub is read and written through ``api`` only (``index``, when given, is the shared list of
    issues, read once by the caller). Nothing is raised for an event that fails: it is ``failed``
    in the result, and the next event is processed.
    """
    keys = {event_key(e): e for e in report.events}
    by_key: dict[str, EventResult] = {}
    for rr in result.results:
        event = keys.get(rr.event_key)
        if event is None or rr.kind != event.kind or rr.product != event.product:
            raise ValueError(
                f"the runbook result does not belong to this report ({rr.event_key!r})"
            )
        by_key[rr.event_key] = rr
    ctx = _Context(index=index or IssueIndex(api), lang=lang, ensured=set())
    items: list[PublishItem] = []
    for event in report.events:
        key = event_key(event)
        try:
            items.append(_item(event, key, **_publish(ctx, event, by_key.get(key), key)))
        except _Failed as failure:
            extra: dict[str, object] = {}
            if failure.issue is not None:
                extra = {
                    "issue_number": failure.issue.number,
                    "issue_url": failure.issue.html_url,
                    "comment_urls": failure.comment_urls,
                }
            items.append(
                _item(event, key, status="failed", stage="issue", reason=failure.reason, **extra)
            )
        except GitHubError as exc:
            items.append(
                _item(event, key, status="failed", stage="issue", reason=_one_line(str(exc)))
            )
        except Exception as exc:  # a broken piece must not stop the other events
            items.append(
                _item(
                    event,
                    key,
                    status="failed",
                    stage="issue",
                    reason=f"unexpected error: {type(exc).__name__}",
                )
            )
    return PublishResult(results=tuple(items))
