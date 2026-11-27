"""The one open "failures" Issue: created when something fails, rewritten while it goes on,
commented on and closed once nothing fails any more.

* The Issue carries the label ``advisory-runbook-failure`` **and** a hidden marker in its body;
  an Issue with only the label (put there by a person) is never touched.
* While failures go on there is **one** open Issue and its body is rewritten to the state now.
  No comment is added, so GitHub sends no new notification for the Issue.
* When no item is left, the open Issue gets a comment "recovered" and is closed.
* If more than one open Issue with the marker is found (a run that died between two steps, a
  person who re-opened one), the **oldest** is kept and rewritten; each of the others is closed
  with a comment that points to it. Nothing is dropped silently and nothing stays open with a
  stale body.

Every text that comes from outside (a reason, an ``event_key``, a CVE id, a version) is shown
inside a code span, where GitHub does not make ``@name``, ``#123`` or ``owner/repo#5`` into a
mention or a link. The body holds no secret value and says nothing about urgency or priority.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC
from typing import Final, Literal

from pydantic import AwareDatetime

from advisory_runbook.failures.model import (
    MAX_GENERATION_FAILURES,
    FailureItem,
    Failures,
)
from advisory_runbook.github.api import GitHubApi, Issue
from advisory_runbook.runbook.header import PRODUCT_NAMES, Lang
from advisory_runbook.runbook.mdtext import code, inline, link_or_code

FAILURE_LABEL: Final = "advisory-runbook-failure"
FAILURE_MARKER: Final = "<!-- advisory-runbook:failure-issue -->"
RECOVERED_MARKER: Final = "<!-- advisory-runbook:failure-recovered -->"
MERGED_MARKER: Final = "<!-- advisory-runbook:failure-merged -->"

#: GitHub refuses a body past 65,536 characters; stay well under it.
MAX_BODY_CHARS: Final = 60_000

_TITLE: Final[dict[Lang, str]] = {
    "ja": "[advisory-runbook] 処理の失敗",
    "en": "[advisory-runbook] Processing failures",
}

_KIND: Final[dict[Lang, dict[str, str]]] = {
    "ja": {
        "auth": "認証",
        "fetch": "製品の取得",
        "runbook": "手順書の生成",
        "issue": "Issue の作成",
        "notify": "通知",
    },
    "en": {
        "auth": "Authentication",
        "fetch": "Fetching a product",
        "runbook": "Generating a runbook",
        "issue": "Creating an Issue",
        "notify": "Sending a notification",
    },
}

_TEXT: Final[dict[Lang, dict[str, str]]] = {
    "ja": {
        "heading": "処理の失敗({n} 件)",
        "intro": (
            "失敗が続いている間は、この Issue の本文だけを書き換えます(コメントは足さず、"
            "新しい通知は出しません)。すべて直ると、コメントを書いて閉じます。"
        ),
        "updated": "本文の更新",
        "items": "失敗中の項目",
        "event_key": "event_key",
        "stage": "段",
        "reason": "理由",
        "first": "最初の失敗",
        "last": "最後の失敗",
        "count": "続けて失敗した回数",
        "state": "状態",
        "renotified": "24 時間の再通知: 済み",
        "waiting": "24 時間の再通知: まだ",
        "needs_human": (
            "要人手。手動実行(release)で再試行してください。"
            f"同じイベントで手順書の生成が {MAX_GENERATION_FAILURES} 回続けて失敗したため、"
            "定期実行は Claude を呼ばずにこの項目だけを残しています。"
        ),
        "new_cve_note": (
            "このイベントは new_cve(既に出たリリースへ後から付いた CVE)です。"
            "手動実行(release)が作る Issue の event_key は `<製品>:release:<版>` で、"
            "この項目の event_key とは同じになりません。"
            "人が Issue を作り、ラベル `advisory-runbook` を付け、本文に印 "
            "`<!-- advisory-runbook:event_key=<この項目の event_key> -->` を入れれば、"
            "次の定期実行がその Issue を見つけて、この項目を解きます。"
        ),
        "info": "手順書の冒頭に当たる情報",
        "product": "製品",
        "version": "版",
        "cves": "CVE",
        "urls": "根拠の URL",
        "none": "なし",
        "omitted": (
            "(項目が多いため、残り {n} 件は省きました。"
            "全件は記録のブランチの failures.json にあります)"
        ),
        "recovered": "回復した: 失敗中の項目はなくなりました。この Issue を閉じます。",
        "merged": "重複のため、#{keep} にまとめました。この Issue を閉じます。",
    },
    "en": {
        "heading": "Processing failures ({n})",
        "intro": (
            "While failures go on, only the body of this Issue is rewritten (no comment is "
            "added and no new notification goes out). When everything is fixed, a comment is "
            "written and the Issue is closed."
        ),
        "updated": "Body updated",
        "items": "Failing items",
        "event_key": "event_key",
        "stage": "Stage",
        "reason": "Reason",
        "first": "First failure",
        "last": "Last failure",
        "count": "Failed in a row",
        "state": "State",
        "renotified": "24-hour reminder: sent",
        "waiting": "24-hour reminder: not yet",
        "needs_human": (
            "Needs a human. Retry with the manual run (release). "
            f"Generating the runbook of this event failed {MAX_GENERATION_FAILURES} runs in a "
            "row, so the scheduled run keeps this item and does not call Claude for it."
        ),
        "new_cve_note": (
            "This event is a new_cve (a CVE added later to a release that was already reported). "
            "The Issue made by the manual run (release) has the event_key "
            "`<product>:release:<version>`, which is not the event_key of this item. "
            "If a person makes an Issue by hand, gives it the label `advisory-runbook`, and puts "
            "the mark `<!-- advisory-runbook:event_key=<the event_key of this item> -->` in its "
            "body, the next scheduled run finds that Issue and clears this item."
        ),
        "info": "What the top of the runbook would say",
        "product": "Product",
        "version": "Version",
        "cves": "CVEs",
        "urls": "Evidence URLs",
        "none": "none",
        "omitted": (
            "({n} more items are left out because there are many. "
            "All of them are in failures.json on the record branch)"
        ),
        "recovered": "Recovered: no item is failing any more. Closing this Issue.",
        "merged": "Merged into #{keep} as a duplicate. Closing this Issue.",
    },
}

SyncAction = Literal["created", "updated", "unchanged", "recovered", "none"]


@dataclass(frozen=True)
class FailureIssueResult:
    action: SyncAction
    #: The Issue this call made, rewrote, left as it was, or closed (``None`` for ``none``).
    number: int | None
    url: str | None
    #: Numbers of duplicate open Issues that were closed in favour of the one kept.
    merged: tuple[int, ...] = ()

    @property
    def created(self) -> bool:
        """A new Issue was made this call (the caller sends the "failure Issue" notice)."""
        return self.action == "created"

    @property
    def closed(self) -> bool:
        """The Issue was closed because nothing fails any more."""
        return self.action == "recovered"


_NOTICE: Final[dict[Lang, dict[str, str]]] = {
    "ja": {
        "issue": "処理の失敗が {n} 件あります。詳しくは失敗用 Issue を見てください。",
        "renotify": "{kind}の失敗が 24 時間以上続いています: {what}",
    },
    "en": {
        "issue": "{n} processing failures are open. See the failures Issue for details.",
        "renotify": "{kind} has been failing for over 24 hours: {what}",
    },
}


def failure_issue_notice_title(failures: Failures, lang: Lang) -> str:
    """One line for the notice "a failures Issue was made" (plain text, not escaped)."""
    return _NOTICE[lang]["issue"].format(n=len(failures.items))


def renotify_notice_title(item: FailureItem, lang: Lang) -> str:
    """One line for the 24-hour reminder of one item (plain text, not escaped).

    It names the kind, the product and the ``event_key``; it never carries the reason (a reason
    may quote text from outside) and says nothing about urgency.
    """
    parts = [PRODUCT_NAMES[item.product]] if item.product is not None else []
    if item.event_key is not None:
        parts.append(item.event_key)
    if item.kind == "notify":
        parts.append(item.stage)
    what = " / ".join(parts) if parts else _KIND[lang][item.kind]
    return _NOTICE[lang]["renotify"].format(kind=_KIND[lang][item.kind], what=what)


def failure_title(lang: Lang) -> str:
    return _TITLE[lang]


def _time(t: AwareDatetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _item_lines(index: int, item: FailureItem, lang: Lang) -> list[str]:
    w = _TEXT[lang]
    kind = _KIND[lang][item.kind]
    head = f"### {index}. {kind}"
    if item.product is not None:
        head += f" — {PRODUCT_NAMES[item.product]}"
    lines = [head, ""]
    if item.event_key is not None:
        lines.append(f"- {w['event_key']}: {code(item.event_key)}")
    lines += [
        f"- {w['stage']}: {code(item.stage)}",
        f"- {w['reason']}: {code(item.reason)}",
        f"- {w['first']}: {_time(item.first_failed_at)}",
        f"- {w['last']}: {_time(item.last_failed_at)}",
        f"- {w['count']}: {item.consecutive}",
        f"- {w['renotified'] if item.renotified else w['waiting']}",
    ]
    if item.needs_human:
        lines.append(f"- {w['state']}: {w['needs_human']}")
        if item.event_key is not None and item.event_key.split(":")[1:2] == ["cve"]:
            lines.append(f"  - {w['new_cve_note']}")
        lines.append(f"  - {w['info']}:")
        info = item.info
        product = PRODUCT_NAMES[item.product] if item.product is not None else w["none"]
        version = code(info.version) if info and info.version else w["none"]
        cves = ", ".join(code(c) for c in info.cves) if info and info.cves else w["none"]
        urls = ", ".join(link_or_code(u) for u in info.urls) if info and info.urls else w["none"]
        lines += [
            f"    - {w['product']}: {inline(product)}",
            f"    - {w['version']}: {version}",
            f"    - {w['cves']}: {cves}",
            f"    - {w['urls']}: {urls}",
        ]
    lines.append("")
    return lines


def render_failure_body(failures: Failures, now: AwareDatetime, lang: Lang) -> str:
    """The body of the failures Issue for the state in ``failures``.

    If the items do not fit in ``MAX_BODY_CHARS`` the last ones are left out and the body says
    how many (the record file has them all).
    """
    w = _TEXT[lang]
    head = [
        FAILURE_MARKER,
        "",
        f"# {w['heading'].format(n=len(failures.items))}",
        "",
        w["intro"],
        "",
        f"{w['updated']}: {_time(now)}",
        "",
        f"## {w['items']}",
        "",
    ]
    text = "\n".join(head)
    kept = 0
    for index, item in enumerate(failures.items, start=1):
        block = "\n".join(_item_lines(index, item, lang)) + "\n"
        if len(text) + len(block) + len(w["omitted"]) + 16 > MAX_BODY_CHARS:
            break
        text += block
        kept = index
    omitted = len(failures.items) - kept
    if omitted:
        text += w["omitted"].format(n=omitted) + "\n"
    return text.rstrip("\n") + "\n"


def _open_failure_issues(api: GitHubApi) -> list[Issue]:
    found = [
        i
        for i in api.list_issues(label=FAILURE_LABEL, state="open")
        if i.state == "open" and FAILURE_MARKER in i.body
    ]
    return sorted(found, key=lambda i: i.number)


def _close_with_comment(api: GitHubApi, issue: Issue, text: str, marker: str) -> None:
    """Comment (once: not if the last comment is already this one) and close."""
    comments = api.list_comments(issue.number)
    if not comments or marker not in comments[-1].body:
        api.create_comment(issue.number, f"{marker}\n{text}")
    api.update_issue(issue.number, state="closed")


def sync_failure_issue(
    api: GitHubApi, failures: Failures, now: AwareDatetime, lang: Lang
) -> FailureIssueResult:
    """Make the failures Issue match ``failures``. A ``GitHubError`` is not caught here."""
    w = _TEXT[lang]
    open_issues = _open_failure_issues(api)

    if not failures.items:
        for issue in open_issues:
            _close_with_comment(api, issue, w["recovered"], RECOVERED_MARKER)
        if open_issues:
            first = open_issues[0]
            return FailureIssueResult("recovered", first.number, first.html_url)
        return FailureIssueResult("none", None, None)

    body = render_failure_body(failures, now, lang)
    if not open_issues:
        api.ensure_label(FAILURE_LABEL)
        made = api.create_issue(title=failure_title(lang), body=body, labels=[FAILURE_LABEL])
        return FailureIssueResult("created", made.number, made.html_url)

    keep, extras = open_issues[0], open_issues[1:]
    for issue in extras:
        _close_with_comment(api, issue, w["merged"].format(keep=keep.number), MERGED_MARKER)
    merged = tuple(i.number for i in extras)
    if keep.body == body:
        return FailureIssueResult("unchanged", keep.number, keep.html_url, merged)
    api.update_issue(keep.number, body=body)
    return FailureIssueResult("updated", keep.number, keep.html_url, merged)
