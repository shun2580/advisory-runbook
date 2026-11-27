"""A text that is too long is cut at headings, outside fences, and loses nothing."""

from __future__ import annotations

import pytest

from advisory_runbook.issues import split
from advisory_runbook.issues.split import TooLong, size, split_text


def doc(sections: int, body: int = 100) -> str:
    return "".join(f"## s{n}\n\n" + ("x" * body) + "\n\n" for n in range(sections))


def test_a_short_text_is_one_part() -> None:
    assert split_text("hello\n", 100, 100) == ["hello\n"]


def test_the_limit_is_in_bytes_not_in_characters() -> None:
    text = "あ" * 40  # 40 characters, 120 bytes
    assert size(text) == 120
    with pytest.raises(TooLong):
        split_text(text, 100, 100)


def test_parts_fit_their_budgets_and_join_back_exactly() -> None:
    text = doc(40)
    parts = split_text(text, 1000, 700)
    assert len(parts) > 3
    assert "".join(parts) == text
    assert size(parts[0]) <= 1000
    assert all(size(p) <= 700 for p in parts[1:])


def test_cuts_are_made_before_a_heading() -> None:
    parts = split_text(doc(30), 900, 900)
    assert all(p.startswith("## ") for p in parts)


def test_the_highest_level_that_is_enough_is_used() -> None:
    text = "## a\n\n### a1\n\n" + "x" * 300 + "\n\n### a2\n\n" + "y" * 300 + "\n\n## b\n\nz\n"
    parts = split_text(text, 400, 400)
    assert "".join(parts) == text
    # the piece "## a" is too long, so it is cut at its "###" headings; "## b" fits with a2
    assert len(parts) == 2
    assert parts[0].startswith("## a\n\n### a1")
    assert parts[1].startswith("### a2") and parts[1].endswith("## b\n\nz\n")


def test_a_heading_inside_a_fenced_block_is_not_a_cut() -> None:
    fenced = "```text\n## not a heading\n" + "x" * 500 + "\n```\n"
    text = "## a\n\n" + fenced + "\n## b\n\ntail\n"
    parts = split_text(text, 540, 540)
    assert "".join(parts) == text
    assert len(parts) == 2
    assert parts[0].startswith("## a") and "## not a heading" in parts[0]
    assert parts[1] == "## b\n\ntail\n"
    for p in parts:
        assert p.count("```") % 2 == 0  # no fence is cut in two


def test_a_piece_that_cannot_be_cut_is_too_long() -> None:
    text = "## a\n\n```text\n" + "x" * 5000 + "\n```\n"
    with pytest.raises(TooLong):
        split_text(text, 1000, 1000)


def test_a_paragraph_with_no_heading_cannot_be_cut() -> None:
    with pytest.raises(TooLong):
        split_text("word " * 1000, 1000, 1000)


def test_no_room_left_is_too_long() -> None:
    with pytest.raises(TooLong):
        split_text("x" * 100, 10, 0)


def test_the_limit_is_on_the_safe_side_of_65536() -> None:
    assert split.LIMIT_BYTES < 65_536
