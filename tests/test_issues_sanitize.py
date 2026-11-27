"""Mentions and references are put in code spans before a text is posted."""

from __future__ import annotations

import re

import pytest

from advisory_runbook.issues.sanitize import neutralize


def live_refs(text: str) -> list[str]:
    """What GitHub would still turn into a mention or a link: looked for with a plain scan that
    drops fenced blocks and code spans first (so it does not share code with ``neutralize``)."""
    text = re.sub(r"^(`{3,}|~{3,}).*?^\1[ \t]*$", "", text, flags=re.S | re.M)
    text = re.sub(r"(`+)(?:(?!\1).)+\1", "", text)
    text = re.sub(r"https?://\S+", "", text)
    return re.findall(r"@[A-Za-z0-9]|#\d|GH-\d|\b[0-9a-f]{7,40}\b", text, flags=re.I)


def test_a_mention_is_put_in_a_code_span() -> None:
    assert neutralize("Ask @octocat about it.") == "Ask `@octocat` about it."
    assert neutralize("Ask @octocat.") == "Ask `@octocat`."
    assert neutralize("(@octocat)") == "(`@octocat`)"
    assert neutralize("Ask @org/team-1 now") == "Ask `@org/team-1` now"


def test_a_mention_in_japanese_text_is_cut_out_of_the_sentence() -> None:
    assert neutralize("詳細は@someoneに確認") == "詳細は`@someone`に確認"


def test_issue_and_pull_request_references() -> None:
    assert neutralize("see #123 and (#4)") == "see `#123` and (`#4`)"
    assert neutralize("see GH-45 and gh-6") == "see `GH-45` and `gh-6`"
    assert neutralize("see owner/repo#9.") == "see `owner/repo#9`."
    assert neutralize("see Org-1/re.po#12") == "see `Org-1/re.po#12`"


def test_a_commit_hash_needs_a_letter_and_a_digit() -> None:
    assert neutralize("fixed in abcdef1 and 0123456789abcdef0123456789abcdef01234567.") == (
        "fixed in `abcdef1` and `0123456789abcdef0123456789abcdef01234567`."
    )
    assert (
        neutralize("a number 1234567 and a word defaced") == "a number 1234567 and a word defaced"
    )
    assert neutralize("too short abc123") == "too short abc123"
    assert neutralize("CVE-2026-1234567 stays") == "CVE-2026-1234567 stays"


def test_an_address_is_kept_whole_in_one_span() -> None:
    assert neutralize("write to a.b@example.com today") == "write to `a.b@example.com` today"


def test_text_that_is_not_a_reference_is_left_alone() -> None:
    for text in (
        "100% sure",
        "C#5 and A#",
        "a @ b",
        "email@ nothing",
        "&#123; entity",
        "version 1.2.4",
    ):
        assert neutralize(text) == text


def test_code_spans_urls_and_fences_are_left_alone() -> None:
    text = (
        "`@kept` and ``#1`` stay, so do https://github.com/o/r/issues/12#issuecomment-5 and "
        "<https://x.example/#12> and [a](https://x.example/@name#3).\n"
        "```text\n@quoted #1 GH-2 deadbeef1\n```\n"
        "~~~\n@tilde\n~~~\n"
        "after @real"
    )
    out = neutralize(text)
    assert out == text.replace("after @real", "after `@real`")


def test_a_longer_fence_is_not_closed_by_a_shorter_one() -> None:
    text = "````text\n```\n@still-quoted\n```\n````\n@out"
    assert neutralize(text) == text.replace("@out", "`@out`")


def test_an_unclosed_fence_keeps_the_rest_as_it_is() -> None:
    text = "```text\n@a\n@b"
    assert neutralize(text) == text


def test_an_unmatched_backtick_run_is_a_plain_character() -> None:
    assert neutralize("a ` b @x") == "a ` b `@x`"


def test_backslash_escapes_are_removed_inside_the_span() -> None:
    assert neutralize(r"@foo\_bar") == "`@foo_bar`"


def test_code_next_to_references_is_kept() -> None:
    assert neutralize("#12 `ok` @a") == "`#12` `ok` `@a`"


def test_neutralizing_twice_changes_nothing() -> None:
    text = "Ask @octocat about #123, GH-4, owner/repo#5, abcdef1 and a.b@example.com.\n`@x`\n"
    once = neutralize(text)
    assert neutralize(once) == once


@pytest.mark.parametrize(
    "text",
    [
        "Ask @octocat about #123 and owner/repo#5 and GH-9 and abcdef12.",
        "Mail @org/team now, see (#7), [#8], and `x` @y.",
        "- [ ] check #1\n- [ ] ask @someone\n\n> **要確認**: @name の #99",
    ],
)
def test_nothing_live_is_left_outside_code(text: str) -> None:
    assert live_refs(neutralize(text)) == []


def test_a_long_run_of_letters_does_not_make_it_slow() -> None:
    text = "a" * 200_000 + " " + "0" * 200_000 + " " + "f0" * 100_000
    assert neutralize(text) == text
