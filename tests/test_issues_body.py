"""What goes into the body: mentions made harmless, a long body cut into comments."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.issues import markers, publish_events, split
from advisory_runbook.issues.layout import words
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.runbook.pipeline import Lang, RunbookResult
from tests.factories import advisory
from tests.issue_helpers import build
from tests.memory_github import MemoryGitHub
from tests.output_samples import cve_entry, document
from tests.runbook_helpers import fails, good_answer, release_event
from tests.test_issues_sanitize import live_refs

QUOTE = "Report to @security-team about #77 and owner/repo#5 when the module crashes."
TEXT = QUOTE + "\nOnly the cache is affected."


def _with_refs(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
    entries = []
    for cve in handed["cves"]:
        entry = cve_entry(cve["cve_id"], quote=QUOTE)
        entry["evidence_urls"] = cve["urls"][:1]
        entry["conditions"][0]["summary"] = "Ask @someone about #123, GH-9 and owner/repo#5."
        entry["check_items"] = {
            "codebase": ["See @maintainer and abcdef1."],
            "runtime": ["Check #42 on the host."],
        }
        entry["commands"][0]["purpose"] = "Tell @ops what runs (#8)."
        entry["criteria"][0]["condition"] = "If @x says so (see owner/repo#1)."
        entries.append(entry)
    return document(*entries)


def test_mentions_and_references_are_harmless_in_the_body(tmp_path: Path) -> None:
    api = MemoryGitHub()
    adv = advisory("CVE-2026-100001", text=TEXT, reasons=("ask @reviewer about #9",))
    report, result, _ = build(tmp_path, release_event(adv), answer=_with_refs, lang="en")
    out = publish_events(report, result, api=api, lang="en")
    assert out.results[0].status == "success"
    body = api.issues[1].body
    assert live_refs(body) == []
    for shown in ("`@someone`", "`#123`", "`GH-9`", "`owner/repo#5`", "`@reviewer`", "`abcdef1`"):
        assert shown in body
    # the original quotation is untouched, inside its block
    assert f"```text\n{QUOTE}\n```" in body


def test_the_text_is_changed_only_where_a_reference_was(tmp_path: Path) -> None:
    api = MemoryGitHub()
    adv = advisory("CVE-2026-100001", text=TEXT, reasons=("ask @reviewer about #9",))
    report, result, _ = build(tmp_path, release_event(adv), answer=_with_refs)
    publish_events(report, result, api=api, lang="en")
    runbook = Path(result.results[0].markdown_path or "").read_text(encoding="utf-8")
    assert api.issues[1].body.split("\n\n", 1)[1] == neutralize(runbook)
    assert neutralize(runbook) != runbook


def test_the_title_and_the_marks_are_not_touched(tmp_path: Path) -> None:
    api = MemoryGitHub()
    adv = advisory("CVE-2026-100001", text=TEXT)
    report, result, _ = build(tmp_path, release_event(adv), answer=_with_refs)
    publish_events(report, result, api=api, lang="en")
    assert api.issues[1].title == "[advisory-runbook] nginx 1.2.4 security release (1 CVE)"
    assert markers.read_marks(api.issues[1].body).event_key == "nginx:release:1.2.4"


# ---------------------------------------------------------------------------
# a body that does not fit
# ---------------------------------------------------------------------------


def _big_release(count: int, text_size: int = 800) -> Any:
    advs = []
    for n in range(count):
        filler = f"word{n} " * (text_size // 7)
        advs.append(advisory(f"CVE-2026-{200000 + n}", text=f"Line one of {n}.\n{filler}"))
    return release_event(*advs)


def _pieces_of(api: MemoryGitHub, number: int, lang: Lang) -> tuple[str, int]:
    """The text posted for an issue, taken apart: the runbook text as joined back from the body
    and the comments, and how many parts the marks say there are. Every part's mark is checked."""
    issue = api.issues[number]
    head, _, rest = issue.body.partition("\n\n")
    key = "nginx:release:1.2.4"
    state = markers.part_state(markers.encode(key), [markers.read_marks(head)])
    assert state is not None
    total, _ = state
    assert head.split("\n")[-1] == markers.part_mark(key, 1, total)
    notice = words(lang).continues
    assert rest.endswith("\n\n" + notice + "\n")
    text = rest[: -len("\n\n" + notice + "\n")]
    for n, comment in enumerate(api.comments_of(number), start=2):
        first, _, part = comment.body.partition("\n\n")
        assert first == markers.part_mark(key, n, total)
        text += part
    return text, total


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_a_body_over_the_real_limit_is_cut_into_comments_and_all_of_it_is_there(
    tmp_path: Path, lang: Lang
) -> None:
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _big_release(180), lang=lang)
    runbook = Path(result.results[0].markdown_path or "").read_text(encoding="utf-8")
    assert split.size(runbook) > split.LIMIT_BYTES  # it really is too long for one body
    out = publish_events(report, result, api=api, lang=lang)
    item = out.results[0]
    assert (item.status, item.action) == ("success", "created")
    issue = api.issues[1]
    comments = api.comments_of(1)
    assert comments, "the rest went into comments"
    assert split.size(issue.body) <= split.LIMIT_BYTES
    assert all(split.size(c.body) <= split.LIMIT_BYTES for c in comments)
    assert split.LIMIT_BYTES < 65_536
    text, parts = _pieces_of(api, 1, lang)
    assert parts == len(comments) + 1
    assert text == neutralize(runbook)  # every character is posted, in order, none twice
    assert item.comment_urls == tuple(c.html_url for c in comments)
    # the body says so at its end, in the language asked
    assert issue.body.rstrip().endswith(words(lang).continues)
    assert "続きはコメントにあります" in words("ja").continues
    # the marks are still at the very top
    assert markers.read_marks(issue.body).event_key == "nginx:release:1.2.4"


def test_a_body_that_fits_has_no_notice_and_no_comment(tmp_path: Path) -> None:
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _big_release(3))
    publish_events(report, result, api=api, lang="ja")
    assert api.comments_of(1) == []
    assert words("ja").continues not in api.issues[1].body
    assert markers.read_marks(api.issues[1].body).parts == frozenset()  # not cut: no part mark


def test_the_cut_is_at_a_heading_and_never_in_a_fence(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(split, "LIMIT_BYTES", 6000)
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _big_release(12))
    out = publish_events(report, result, api=api, lang="en")
    assert out.results[0].status == "success"
    for comment in api.comments_of(1):
        part = comment.body.partition("\n\n")[2]
        assert part.startswith("#")
        assert part.count("```") % 2 == 0
        assert split.size(comment.body) <= 6000
    assert split.size(api.issues[1].body) <= 6000
    text, _ = _pieces_of(api, 1, "en")
    runbook = Path(result.results[0].markdown_path or "").read_text(encoding="utf-8")
    assert text == neutralize(runbook)


def test_a_text_that_cannot_be_cut_small_enough_is_a_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    huge = "Start of the text.\n" + ("y" * 200 + "\n") * 400
    api = MemoryGitHub()
    adv = advisory("CVE-2026-100001", text=huge)

    def whole(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
        text = (workdir / handed["cves"][0]["evidence_file"]).read_text(encoding="utf-8")
        entry = cve_entry(handed["cves"][0]["cve_id"], quote=text)
        entry["evidence_urls"] = handed["cves"][0]["urls"][:1]
        return document(entry)

    monkeypatch.setattr(split, "LIMIT_BYTES", 20_000)
    report, result, _ = build(tmp_path, release_event(adv), answer=whole)
    out = publish_events(report, result, api=api, lang="en")
    item = out.results[0]
    assert item.status == "failed" and item.stage == "issue"
    assert "too long" in (item.reason or "") and "\n" not in (item.reason or "")
    assert api.count("create_issue") == 0  # nothing half-posted


def test_a_quote_the_size_of_the_limit_is_still_split_around_it(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(split, "LIMIT_BYTES", 9000)
    api = MemoryGitHub()
    report, result, _ = build(tmp_path, _big_release(8, text_size=900))
    out = publish_events(report, result, api=api, lang="en")
    assert out.results[0].status == "success"
    assert len(api.comments_of(1)) >= 1


# ---------------------------------------------------------------------------
# a body cut into comments and a run that stops in the middle
# ---------------------------------------------------------------------------


def _live_issues(api: MemoryGitHub) -> list[int]:
    return [
        n
        for n, s in api.issues.items()
        if markers.read_marks(s.body).event_key == markers.encode("nginx:release:1.2.4")
    ]


def _stopped_run(tmp_path: Path, monkeypatch: Any, answer: Any = None) -> tuple[MemoryGitHub, Any]:
    """A run that made the issue and one of its comments and then failed on the next comment.

    The limit leaves room for the head of the body (a mark of the event, then two for each of the
    twelve advisories) and still puts text that the skill decides into the parts posted first, so
    that a run whose text differs can be told from the parts that are there.
    """
    monkeypatch.setattr(split, "LIMIT_BYTES", 7000)
    api = MemoryGitHub(fail={"create_comment": [2]})
    event = _big_release(12)
    report, result, _ = build(tmp_path / "1", event)
    first = publish_events(report, result, api=api, lang="en")
    item = first.results[0]
    assert item.status == "failed" and item.stage == "issue"
    assert item.issue_number == 1  # the issue exists, with one comment of the rest
    assert len(item.comment_urls) == 1
    assert "continuation comment failed" in (item.reason or "")
    return api, event


def test_a_run_that_stops_midway_gets_only_the_missing_parts_added_the_next_time(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api, event = _stopped_run(tmp_path, monkeypatch)
    body_before = api.issues[1].body
    first_comment = api.comments_of(1)[0].body
    posted = len(api.comments_of(1))

    report2, result2, _ = build(tmp_path / "2", event)  # the same text again
    again = publish_events(report2, result2, api=api, lang="en").results[0]
    assert (again.status, again.action, again.issue_number) == ("success", "already_exists", 1)
    assert len(again.comment_urls) == len(api.comments_of(1)) - posted > 0  # only the missing
    assert api.count("create_issue") == 1  # no second issue
    assert api.issues[1].body == body_before  # the body is untouched
    assert api.comments_of(1)[0].body == first_comment  # and so is the comment already there
    assert _live_issues(api) == [1]
    text, _ = _pieces_of(api, 1, "en")  # all of it is there, in order, once
    runbook = Path(result2.results[0].markdown_path or "").read_text(encoding="utf-8")
    assert text == neutralize(runbook)

    third = publish_events(report2, result2, api=api, lang="en").results[0]
    assert (third.action, third.comment_urls) == ("already_exists", ())
    assert api.count("create_issue") == 1


def test_missing_parts_of_a_text_that_came_out_different_are_not_mixed_in(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The skill answers differently the second time: the parts already posted are not the text of
    this run, so the incomplete issue is replaced by a whole one."""
    api, event = _stopped_run(tmp_path, monkeypatch)

    def other(handed: dict[str, Any], workdir: Path) -> dict[str, Any]:
        doc = dict(good_answer(handed, workdir))
        for entry in doc["cves"]:
            entry["conditions"][0]["summary"] = "A different summary this time."
        return doc

    report2, result2, _ = build(tmp_path / "2", event, answer=other)
    again = publish_events(report2, result2, api=api, lang="en").results[0]
    assert (again.status, again.action, again.issue_number) == ("success", "created", 2)
    old = api.issues[1]
    assert old.state == "closed"
    assert markers.read_marks(old.body) == markers.Marks()  # its marks are off
    assert words("en").superseded in old.body
    assert _live_issues(api) == [2]
    text, _ = _pieces_of(api, 2, "en")
    runbook = Path(result2.results[0].markdown_path or "").read_text(encoding="utf-8")
    assert text == neutralize(runbook)
    third = publish_events(report2, result2, api=api, lang="en").results[0]
    assert (third.action, third.issue_number) == ("already_exists", 2)


def test_an_incomplete_issue_with_no_runbook_to_add_to_it_is_a_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    api, event = _stopped_run(tmp_path, monkeypatch)
    report2, result2, _ = build(tmp_path / "2", event, answer=fails(RuntimeError("boom")))
    out = publish_events(report2, result2, api=api, lang="en").results[0]
    assert out.status == "failed" and out.stage == "issue"
    assert out.issue_number == 1
    assert "missing" in (out.reason or "") and "\n" not in (out.reason or "")
    assert api.count("create_issue") == 1 and api.count("update_issue") == 0
    # and a result that has no entry for the event at all is the same
    empty = RunbookResult(lang="en", exit_code=0, results=())
    out2 = publish_events(report2, empty, api=api, lang="en").results[0]
    assert out2.status == "failed" and out2.issue_number == 1


def test_an_issue_whose_comments_are_all_there_is_not_made_again(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(split, "LIMIT_BYTES", 6000)
    api = MemoryGitHub()
    event = _big_release(12)
    report, result, _ = build(tmp_path / "1", event)
    publish_events(report, result, api=api, lang="en")
    report2, result2, _ = build(tmp_path / "2", event)
    again = publish_events(report2, result2, api=api, lang="en")
    assert again.results[0].action == "already_exists"
    assert api.count("create_issue") == 1
    assert api.count("update_issue") == 0
    assert api.count("create_comment") == len(api.comments_of(1))  # none added


def test_a_part_mark_written_far_from_the_head_of_a_comment_is_not_a_mark(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setattr(split, "LIMIT_BYTES", 6000)
    api = MemoryGitHub()
    event = _big_release(12)
    report, result, _ = build(tmp_path / "1", event)
    publish_events(report, result, api=api, lang="en")
    key = "nginx:release:1.2.4"
    total = markers.part_state(markers.encode(key), [markers.read_marks(api.issues[1].body)])
    assert total is not None
    # replace the real comments by one that holds lookalike marks, but not at its head
    api.issues[1].comments.clear()
    fake = "\n\n".join(
        ["text", *(markers.part_mark(key, n, total[0]) for n in range(2, total[0] + 1))]
    )
    api.issues[1].comments.append(api._comment(1, fake))
    report2, result2, _ = build(tmp_path / "2", event)
    out = publish_events(report2, result2, api=api, lang="en").results[0]
    # the comments are seen as missing; the text posted so far is not the same, so it is replaced
    assert (out.status, out.action) == ("success", "already_exists")
    assert len(out.comment_urls) == total[0] - 1  # every real part was added; none was believed
    assert re.search(r"part", api.issues[1].body)
