"""Mentions and references are put in code spans before a text is posted."""

from __future__ import annotations

import html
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


_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def outside_code_by_the_spec(text: str) -> str:
    """What is outside code spans for GitHub Flavored Markdown (spec 6.1 and 6.3), line by line.

    A backslash before ASCII punctuation makes that character plain (so ``\\``` is not a backtick
    string); a backtick string (a maximal run) opens a span that ends at the next backtick string
    of the same length, and inside a span a backslash is nothing special. A run with no such
    partner is plain text. Written apart from ``neutralize`` on purpose.
    """
    kept: list[str] = []
    for line in text.split("\n"):
        i, n = 0, len(line)
        while i < n:
            char = line[i]
            if char == "\\" and i + 1 < n and line[i + 1] in _PUNCTUATION:
                kept.append(line[i + 1] if line[i + 1] != "`" else "")
                i += 2
            elif char == "`":
                j = i
                while j < n and line[j] == "`":
                    j += 1
                k = j
                end = -1
                while k < n:
                    if line[k] != "`":
                        k += 1
                        continue
                    m = k
                    while m < n and line[m] == "`":
                        m += 1
                    if m - k == j - i:
                        end = m
                        break
                    k = m
                if end == -1:
                    i = j  # plain backticks
                else:
                    i = end
                    kept.append(" ")  # a span is gone from the text
            else:
                kept.append(char)
                i += 1
        kept.append("\n")
    return "".join(kept)


def live_by_the_spec(text: str) -> list[str]:
    # the page shows a character reference as the character, so it is decoded before the scan
    plain = html.unescape(re.sub(r"https?://\S+", "", outside_code_by_the_spec(text)))
    return re.findall(r"@[A-Za-z0-9]|#\d|GH-\d|\b[0-9a-f]{7,40}\b", plain, flags=re.I)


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


def test_an_unmatched_backtick_run_is_escaped() -> None:
    # Left bare, the backtick would pair with the first backtick of the span put round @x, and
    # @x would be outside code (the page would show `` b `` as code and @x as a mention).
    assert neutralize("a ` b @x") == "a \\` b `@x`"
    assert neutralize("``a` @x") == "\\`\\`a\\` `@x`"
    assert live_by_the_spec(neutralize("a ` b @x")) == []
    assert live_by_the_spec("a ` b `@x`") == ["@x"]  # the old output: the scan sees the hole


def test_an_escaped_backtick_does_not_open_a_code_span() -> None:
    """The text of a runbook has its backticks escaped (GFM example 310: ``\\`not code` ``); the
    names between them are outside code and must be put in a code span."""
    text = r"Ask \`@kept\` about \`#9\` and \`owner/repo#8\`."
    assert live_by_the_spec(text) == ["@k", "#9", "#8"]  # outside code, so live
    out = neutralize(text)
    assert out == r"Ask \``@kept`\` about \``#9`\` and \``owner/repo#8`\`."
    assert live_by_the_spec(out) == []
    assert neutralize(out) == out


def test_an_escaped_backtick_beside_a_name_is_not_taken_into_it() -> None:
    assert neutralize(r"\`a@b.com\`") == r"\``a@b.com`\`"
    assert neutralize(r"\`@kept`") == r"\``@kept`\`"  # an escaped opener and a bare closer


def test_an_escaped_backslash_leaves_the_backtick_a_real_one() -> None:
    text = r"a \\`@x` b"  # the backslash is escaped, so the backtick opens a span
    assert neutralize(text) == text
    assert live_by_the_spec(text) == []


def test_a_backslash_inside_a_span_does_not_hide_its_end() -> None:
    # GFM example 348: `foo\` is a span (its backslash is plain); @x after it is outside code.
    assert neutralize(r"`foo\` @x") == r"`foo\` `@x`"


def test_a_name_right_after_a_span_is_kept_apart_from_it() -> None:
    # ``code``@user: the span put round @user would join the closing backticks (three in a row)
    assert neutralize("``code``@user") == "``code`` `@user`"
    assert neutralize("@user``code``") == "`@user` ``code``"
    assert neutralize("`a`#9") == "`a` `#9`"
    for text in ("``code``@user", "@user``code``", "`a`#9", "`@k`@m`"):
        assert live_by_the_spec(neutralize(text)) == []
        assert neutralize(neutralize(text)) == neutralize(text)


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


def test_a_backslash_before_a_name_does_not_escape_the_backtick_of_its_span() -> None:
    # \@ and \# only show the character; the backslash before the span would escape its backtick
    assert neutralize(r"see \@kept now") == "see `@kept` now"
    assert neutralize(r"see \#12 now") == "see `#12` now"
    # before another character it is a plain backslash: it is kept, doubled
    assert neutralize(r"see \GH-12") == "see \\\\`GH-12`"
    assert neutralize(r"a \owner/repo#8") == "a \\\\`owner/repo#8`"
    # an even number of backslashes: the backslash is escaped, the name is not
    assert neutralize(r"\\@kept") == r"`\@kept`"
    # three: one backslash shown, then the one that escapes
    assert neutralize(r"\\\@kept") == "\\\\`\\@kept`"
    for text in (r"\@kept", r"\#12", r"\GH-12", r"\\@kept", r"\\\@kept", r"\abcdef1"):
        assert live_by_the_spec(neutralize(text)) == [], text
        assert neutralize(neutralize(text)) == neutralize(text), text


@pytest.mark.parametrize(
    ("text", "span"),
    [
        ("&#64;kept", "`@kept`"),
        ("&#x40;b", "`@b`"),
        ("&#X40;b", "`@b`"),
        ("&#0064;kept", "`@kept`"),
        ("&commat;kept", "`@kept`"),
        ("&#35;12", "`#12`"),
        ("&#x23;12", "`#12`"),
        ("&num;5", "`#5`"),
        ("owner/repo&#35;8", "`owner/repo#8`"),
        ("a&#64;b.com", "`a@b.com`"),
        (r"\&#64;kept", "`@kept`"),
    ],
)
def test_a_character_reference_that_shows_at_or_hash_counts_as_that_character(
    text: str, span: str
) -> None:
    """GitHub's pages do not say whether a mention or a link is made from what the page shows or
    from the Markdown text; on the safe side both are put in a span (it shows the character)."""
    assert neutralize(text) == span
    assert live_by_the_spec(text) != []  # the page would show @ or # outside code
    assert live_by_the_spec(neutralize(text)) == []
    assert neutralize(neutralize(text)) == neutralize(text)


def test_other_character_references_are_left_alone() -> None:
    for text in ("&#123; entity", "&#35; alone", "&#64 no semicolon", "a &lt; b"):
        assert neutralize(text) == text


@pytest.mark.parametrize(
    "text",
    [
        r"Ask \`@kept\` about \`#9\`.",
        r"see \@kept and \#12 and &#64;loose and &commat;x and &num;3",
        r"Plain @loose and \`#10\` and `@ok` and \\`@x`",
        "a ` b @x ` c #4 `` d @y",
        "``code``@user and `a`#9 and @m`b`",
        r"\`\`@a\`\` and \`a@b.com\`",
        "- [ ] \\`@name\\` の \\`#99\\`\n> \\`GH-4\\` と abcdef12",
    ],
)
def test_nothing_is_live_by_the_spec_whatever_the_backticks(text: str) -> None:
    out = neutralize(text)
    assert live_by_the_spec(out) == []
    assert neutralize(out) == out


def test_a_long_run_of_letters_does_not_make_it_slow() -> None:
    text = "a" * 200_000 + " " + "0" * 200_000 + " " + "f0" * 100_000
    assert neutralize(text) == text
