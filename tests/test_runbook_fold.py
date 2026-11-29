"""``mdtext.fold``: a quotation may get line breaks in place of some spaces, and nothing else.

The block that holds a quotation is not wrapped by GitHub, so a one-sentence-per-line quotation
needs scrolling sideways. ``fold`` turns the space after a sentence end, and then the last space
before a width, into a line break. These tests state what must stay true whatever the quotation:
only spaces change (and only into line breaks), the fence still holds, the guards that look at
the text outside and inside fences (``neutralize``, ``split_text``) still see the same thing, and
the check of the quotation (made on the JSON ``quote``) is untouched.
"""

from __future__ import annotations

import itertools
import random
import re

import pytest

from advisory_runbook.events import NewRelease, SeriesStatus
from advisory_runbook.issues import fences
from advisory_runbook.issues.sanitize import neutralize
from advisory_runbook.issues.split import split_text
from advisory_runbook.models import Product
from advisory_runbook.runbook.mdtext import FOLD_WIDTH, fenced, fold
from advisory_runbook.runbook.output import RunbookOutput
from advisory_runbook.runbook.validate import Valid, validate_output
from tests.factories import advisory, release
from tests.output_samples import cve_entry, document, dump

LONG_SENTENCE = (
    "If the server is configured with the directive named in this advisory and the module that "
    "reads it is loaded and a request carries a crafted header then the worker process may stop "
    "answering until it is restarted by hand"
)

QUOTES = [
    "",
    "One.",
    "One. Two? Three! Four.",
    'He said "stop." Then (really!) it stopped. Next.',
    "Two  spaces.  stay. one here. changes",
    "A line.\nAnother line. Third one here.\n\nAfter a blank. End",
    "Trailing space. \nnext line. ",
    "Mr. Smith, e.g. a user. See https://example.invalid/a/very/long/path/that/has/no/spaces/in/"
    "it/at/all/and/is/longer/than/the/width/we/fold/at?x=1. Then more words after the link here.",
    LONG_SENTENCE,
    LONG_SENTENCE + ". " + LONG_SENTENCE + "!",
    "x" * 200 + " y " + "z" * 200,
    "a" * 81,
    "あいうえお。 かきくけこ. 日本語の文. 次の文。",
]


def only_spaces_became_breaks(original: str, shown: str) -> bool:
    """Same length; each position is the same character, or a space turned into a line break."""
    norm = original.replace("\r\n", "\n").replace("\r", "\n")
    return len(shown) == len(norm) and all(
        s == o or (o == " " and s == "\n") for o, s in zip(norm, shown, strict=True)
    )


def _random_quote(rng: random.Random) -> str:
    words = ["alpha", "b.", "c?", "d!", '"e."', "(f!)", "g", "`h`", "```", "~~~", "@name", "#1"]
    seps = [" ", " ", " ", "  ", "\n", " \t "]
    out = rng.choice(words)
    for _ in range(rng.randint(0, 60)):
        out += rng.choice(seps) + rng.choice([*words, "w" * rng.randint(1, 120)])
    return out


# ---------------------------------------------------------------------------
# what changes: only spaces, only into line breaks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("quote", QUOTES)
def test_only_spaces_become_line_breaks(quote: str) -> None:
    assert only_spaces_became_breaks(quote, fold(quote))


def test_only_spaces_become_line_breaks_for_random_quotes() -> None:
    rng = random.Random(20261130)
    for _ in range(300):
        quote = _random_quote(rng)
        assert only_spaces_became_breaks(quote, fold(quote)), repr(quote)


def test_windows_line_endings_become_plain_ones_and_nothing_else_changes() -> None:
    folded = fold("First one.\r\nSecond one. Third\rfourth")
    assert "\r" not in folded
    assert folded == "First one.\nSecond one.\nThird\nfourth"


def test_a_sentence_end_followed_by_one_space_gets_a_line_break() -> None:
    assert fold("One. Two? Three! Four.") == "One.\nTwo?\nThree!\nFour."


def test_closing_quotes_and_brackets_may_follow_the_sentence_end() -> None:
    assert fold('He said "stop." Then (really!) it stopped. Next.') == (
        'He said "stop."\nThen (really!)\nit stopped.\nNext.'
    )
    curly = "It stopped.\u201d \u2018Yes.\u2019 Next"
    assert fold(curly) == "It stopped.\u201d\n\u2018Yes.\u2019\nNext"
    assert fold("\u300cWell.\u300d Next") == "\u300cWell.\u300d\nNext"


def test_only_exactly_one_space_is_a_break_and_no_new_blank_line_is_made() -> None:
    assert fold("two.  spaces stay") == "two.  spaces stay"
    assert fold("end. \nnext") == "end. \nnext"  # a space before a line break is left alone
    assert fold("end. ") == "end. "  # nothing follows
    assert fold("a.b c.d 1.5 times") == "a.b c.d 1.5 times"  # no space after the dot


def test_the_line_breaks_that_were_there_stay_where_they_are() -> None:
    quote = "A line.\nAnother line. Third one here.\n\nAfter a blank. End"
    assert fold(quote) == "A line.\nAnother line.\nThird one here.\n\nAfter a blank.\nEnd"


# ---------------------------------------------------------------------------
# long lines
# ---------------------------------------------------------------------------


def test_a_long_line_is_folded_at_spaces_so_that_it_fits_the_width() -> None:
    folded = fold(LONG_SENTENCE)
    assert len(LONG_SENTENCE) > FOLD_WIDTH
    assert folded != LONG_SENTENCE
    assert all(len(line) <= FOLD_WIDTH for line in folded.split("\n"))
    # each line break is the last space that fits: the next word would not have fitted
    lines = folded.split("\n")
    for line, nxt in itertools.pairwise(lines):
        first = nxt.split(" ")[0]
        assert len(line) + 1 + len(first) > FOLD_WIDTH


def test_a_word_longer_than_the_width_is_never_cut() -> None:
    url = "https://example.invalid/" + "a" * 120
    folded = fold(f"See {url} for the details of the change and what it means for you.")
    assert url in folded.split("\n")
    assert (
        folded.replace("\n", " ")
        == f"See {url} for the details of the change and what it means for you."
    )
    # a long word on its own, with no space at all, stays as it is
    assert fold("x" * 300) == "x" * 300
    # a long word after short ones: the line ends at the space before it, and after it
    assert fold("ab " + "x" * 100 + " cd") == "ab\n" + "x" * 100 + "\ncd"


def test_a_short_quotation_without_sentence_ends_is_left_alone() -> None:
    assert fold("a short one with no end") == "a short one with no end"
    assert fold("x" * FOLD_WIDTH) == "x" * FOLD_WIDTH


def test_a_run_of_spaces_is_not_broken() -> None:
    quote = "word " + " " * 100 + "word and more words"
    assert "\n" not in fold(quote).split("word")[1]


def test_the_width_can_be_given() -> None:
    assert fold("aa bb cc dd", width=5) == "aa bb\ncc dd"


def test_a_line_over_the_width_after_the_sentence_breaks_is_folded_too() -> None:
    quote = "Short. " + LONG_SENTENCE + ". Tail."
    lines = fold(quote).split("\n")
    assert lines[0] == "Short."
    assert lines[-1] == "Tail."
    assert all(len(line) <= FOLD_WIDTH for line in lines)


def test_the_same_input_gives_the_same_text() -> None:
    for quote in QUOTES:
        assert fold(quote) == fold(quote)


# ---------------------------------------------------------------------------
# the fence still holds
# ---------------------------------------------------------------------------

FENCE_LOOKALIKES = [
    "Done. ``` still inside",
    "Done. ```` still inside",
    "Done. ~~~ still inside",
    "Done. ~~~~~~~~ still inside",
    "Done. ```text still inside",
    "Done. ``` ",
    "A very long sentence that goes on and on until it passes the width we fold at, so that"
    " ```` is the first thing on the next line",
    "A very long sentence that goes on and on until it passes the width we fold at, so that"
    " ~~~ is the first thing on the next line",
    "```` Done. ``` Done. ````` Done. `````` end",
    "One? ```\nTwo! ```` x",
]


def _fence_lines(block: str) -> list[str]:
    return block.split("\n")


@pytest.mark.parametrize("quote", FENCE_LOOKALIKES)
def test_a_line_that_looks_like_a_fence_does_not_close_the_block(quote: str) -> None:
    block = fenced(fold(quote))
    lines = _fence_lines(block)
    opening = fences.opening(lines[0])
    assert opening is not None
    assert len(opening) >= 3
    inner, last = lines[1:-1], lines[-1]
    # a line that begins like a fence inside the block must not close it ...
    assert not any(fences.closes(line, opening) for line in inner)
    # ... and the last line does
    assert fences.closes(last, opening)
    # the longest run of backticks in the text is shorter than the fence
    runs = re.findall(r"`+", "\n".join(inner))
    assert all(len(run) < len(opening) for run in runs)


def test_a_line_with_up_to_three_spaces_before_a_fence_look_alike_does_not_close_it() -> None:
    quote = "Done.   ``` x. ```   \nEnd.   ```"
    block = fenced(fold(quote))
    lines = _fence_lines(block)
    opening = fences.opening(lines[0])
    assert opening is not None
    assert not any(fences.closes(line, opening) for line in lines[1:-1])
    assert fences.closes(lines[-1], opening)


def test_random_quotes_never_close_their_block_early() -> None:
    rng = random.Random(20261201)
    for _ in range(300):
        quote = _random_quote(rng)
        lines = _fence_lines(fenced(fold(quote)))
        opening = fences.opening(lines[0])
        assert opening is not None
        assert not any(fences.closes(line, opening) for line in lines[1:-1]), repr(quote)
        assert fences.closes(lines[-1], opening)


# ---------------------------------------------------------------------------
# the guards that look at fences see the same thing
# ---------------------------------------------------------------------------

GUARDED_QUOTE = (
    "Ask @name about it. See #1 and GH-1 and owner/repo#12. The commit abcdef1234 fixed it. "
    "Mail a.b@example.com. ## Not a heading. Then it ends. - not a list. > not a quote. "
    "Run it again and again until the very long sentence passes the width @team/core #99 GH-7."
)


def _document(quote: str) -> str:
    return "## Before\n\ntext\n\n" + fenced(fold(quote)) + "\n\n## After\n\nmore text\n"


def test_neutralize_does_not_touch_a_single_character_inside_a_folded_block() -> None:
    doc = _document(GUARDED_QUOTE)
    assert "\n" in fold(GUARDED_QUOTE)
    assert neutralize(doc) == doc
    # the same for a quotation where every line holds a mention, a reference or a hash
    many = ". ".join(f"@u{n} #{n} GH-{n} abcdef{n}12" for n in range(1, 30)) + "."
    assert neutralize(_document(many)) == _document(many)


def test_neutralize_still_guards_the_text_outside_the_block() -> None:
    doc = _document(GUARDED_QUOTE) + "\nAsk @outside about #5.\n"
    out = neutralize(doc)
    assert "`@outside`" in out and "`#5`" in out
    assert out.startswith(_document(GUARDED_QUOTE))


def test_split_does_not_cut_inside_a_folded_block() -> None:
    quote = GUARDED_QUOTE + " " + LONG_SENTENCE + ". ## Fake heading. ### Another."
    block = fenced(fold(quote))
    assert "\n## Not a heading." in block  # a heading look-alike starts a line inside the block
    doc = "## Before\n\n" + "x" * 300 + "\n\n" + block + "\n\n## After\n\n" + "y" * 300 + "\n"
    parts = split_text(doc, 900, 900)
    assert len(parts) > 1
    assert "".join(parts) == doc
    block_start = doc.index(block)
    block_end = block_start + len(block)
    cuts = [len("".join(parts[:n])) for n in range(1, len(parts))]
    assert not any(block_start < cut < block_end for cut in cuts)


# ---------------------------------------------------------------------------
# the check of the quotation is made on the JSON quote
# ---------------------------------------------------------------------------


def _event(text: str) -> NewRelease:
    adv = advisory("CVE-2026-100001", text=text)
    return NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=(adv,)),
        advisories=(adv,),
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )


def test_the_check_of_the_quotation_passes_on_the_json_quote_not_the_folded_text() -> None:
    text = "The module reads the header. A crafted value stops the worker. Restart it by hand."
    quote = "The module reads the header. A crafted value stops the worker."
    event = _event(text)
    result = validate_output(event, dump(document(cve_entry(quote=quote))))
    assert isinstance(result, Valid), str(result)
    assert isinstance(result.output, RunbookOutput)
    # the output keeps the quote as it came; the folded form is made only when it is shown
    assert result.output.cves[0].conditions[0].quote == quote
    assert "\n" in fold(quote)
    # the folded text is not what the check looks at: it would not be found as it is
    assert fold(quote) not in text
