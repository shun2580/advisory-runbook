"""The whole runbook (sections 0-2): built from saved real documents, the real rule files and a
validated output of the skill. No network, no real language model."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from advisory_runbook.events import EndingSeries, NewCve, NewRelease, SeriesStatus
from advisory_runbook.models import Product
from advisory_runbook.runbook.header import (
    DISCLAIMER_EN,
    DISCLAIMER_JA,
    ENDING_WARNING_JA,
    build_header,
)
from advisory_runbook.runbook.markdown import build_runbook
from advisory_runbook.runbook.mdtext import code, fenced, inline, link_or_code
from advisory_runbook.runbook.output import RunbookOutput
from advisory_runbook.runbook.rules import RuleSet, load_rules
from advisory_runbook.runbook.validate import Valid, claude_input, validate_output
from tests.factories import advisory, release
from tests.output_samples import cve_entry, document, dump
from tests.test_runbook_header import REAL, _real

RULES_DIR = Path(__file__).parents[1] / "plugin" / "skills" / "advisory-runbook" / "references"
STAMP = "2026-11-27T13:20:00+09:00"
URGENCY_WORDS = ("緊急", "優先", "urgent", "priority", "immediately", "至急")
FENCE_RE = re.compile(r"^(`{3,})[^\n`]*\n.*?\n\1$", re.DOTALL | re.MULTILINE)


@pytest.fixture(scope="module")
def rules() -> RuleSet:
    return load_rules(RULES_DIR)


def _valid(event: NewRelease | NewCve, entries: list[dict[str, Any]]) -> RunbookOutput:
    result = validate_output(event, dump(document(*entries)))
    assert isinstance(result, Valid), str(result)
    return result.output


def _entries_for(
    event: NewRelease | NewCve, rules: RuleSet, **overrides: Any
) -> list[dict[str, Any]]:
    """One entry per CVE handed to the skill: a quote cut from its official text, one verified
    command (the first of the product's rule file) and one the rule files do not hold."""
    entries = []
    for cve, texts in claude_input(event).texts.items():
        quote = " ".join(texts[0].split())[:50].strip()
        entry = cve_entry(cve, quote=quote)
        entry["evidence_urls"] = [claude_input(event).urls[cve][0]]
        entry["commands"] = [
            {
                "command": rules.products[event.product].commands[0],
                "purpose": "a verified one",
                "where": "runtime",
            },
            {
                "command": "echo not-in-the-rule-set",
                "purpose": "an unverified one",
                "where": "codebase",
            },
        ]
        entry.update(overrides)
        entries.append(entry)
    return entries


def _real_runbook(
    product: Product, version: str, lang: str, rules: RuleSet, stamp: str = STAMP
) -> tuple[str, NewRelease, tuple[EndingSeries, ...], RunbookOutput]:
    event, ending = _real(product, version)
    output = _valid(event, _entries_for(event, rules))
    text = build_runbook(event, ending, rules, output, lang=lang, generated_at=stamp)  # type: ignore[arg-type]
    return text, event, ending, output


def _outside_fences(text: str) -> str:
    return FENCE_RE.sub("", text)


# ---------------------------------------------------------------------------
# the whole document, 4 products x 2 languages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["ja", "en"])
@pytest.mark.parametrize(("product", "version", "name"), REAL)
def test_every_product_gets_all_three_sections_in_order(
    product: Product, version: str, name: str, lang: str, rules: RuleSet
) -> None:
    text, event, ending, _ = _real_runbook(product, version, lang, rules)
    headings = re.findall(r"^## .*$", text, flags=re.MULTILINE)
    expected = (
        ["## 0. 冒頭", "## 1. 準備", "## 2. CVE ごとの確認"]
        if lang == "ja"
        else ["## 0. Overview", "## 1. Preparation", "## 2. Checks per CVE"]
    )
    assert headings == expected
    assert text.endswith("\n") and not text.endswith("\n\n")

    # section 0 is exactly what header.py builds
    assert text.startswith(build_header(event, ending, lang))  # type: ignore[arg-type]

    # section 1: the access text, the product's text and the distribution branch, as in the files
    access, mine = rules.access, rules.products[product]
    for part in (access.prepare[lang], mine.prepare[lang], mine.distro[lang]):  # type: ignore[index]
        assert part in text
    assert text.index(access.prepare[lang]) < text.index(mine.prepare[lang])  # type: ignore[index]
    assert text.index(mine.prepare[lang]) < text.index(mine.distro[lang])  # type: ignore[index]

    # section 2: one section per CVE the skill was given, with the five parts
    handed = claude_input(event).cve_ids
    checks = text.split(headings[2])[1]
    cve_headings = re.findall(r"^### (CVE-\S+)", checks, flags=re.MULTILINE)
    assert set(cve_headings) == handed and len(cve_headings) == len(handed)
    parts = re.findall(r"^#### .*$", checks, flags=re.MULTILINE)
    assert len(parts) == 5 * len(handed)
    assert len(set(parts)) == 5

    lowered = text.lower()
    assert not any(w in lowered for w in URGENCY_WORDS)


def test_english_runbook_has_no_japanese_in_what_the_script_writes(rules: RuleSet) -> None:
    for product, version, _ in REAL:
        text, *_ = _real_runbook(product, version, "en", rules)
        assert not re.search(r"[぀-ヿ一-鿿]", text), product


def test_the_disclaimer_is_the_first_thing_after_the_first_heading_and_appears_once(
    rules: RuleSet,
) -> None:
    for lang, disclaimer in (("ja", DISCLAIMER_JA), ("en", DISCLAIMER_EN)):
        text, *_ = _real_runbook(Product.NGINX, "1.30.8", lang, rules)
        lines = text.splitlines()
        assert lines[0].startswith("## 0. ")
        assert lines[1] == ""
        assert lines[2] == f"> {disclaimer}"
        assert text.count(disclaimer) == 1


# ---------------------------------------------------------------------------
# the same input gives the same text; the only moving value is the date line
# ---------------------------------------------------------------------------


def test_the_same_input_gives_the_same_text(rules: RuleSet) -> None:
    a, *_ = _real_runbook(Product.PHP, "8.4.28", "ja", rules)
    b, *_ = _real_runbook(Product.PHP, "8.4.28", "ja", rules)
    assert a == b


def test_the_generation_time_is_written_once_and_is_the_only_thing_that_changes(
    rules: RuleSet,
) -> None:
    first, *_ = _real_runbook(Product.NODE, "22.23.4", "en", rules, stamp="2026-11-27T01:00:00Z")
    second, *_ = _real_runbook(Product.NODE, "22.23.4", "en", rules, stamp="2030-01-01T00:00:00Z")
    assert first != second
    assert first.count("2026-11-27T01:00:00Z") == 1
    assert first.replace("2026-11-27T01:00:00Z", "@") == second.replace("2030-01-01T00:00:00Z", "@")
    assert first.rstrip("\n").splitlines()[-1] == "Generated at: `2026-11-27T01:00:00Z`"


def test_the_generation_time_is_data_and_cannot_break_the_last_line(rules: RuleSet) -> None:
    text, *_ = _real_runbook(Product.NGINX, "1.30.8", "ja", rules, stamp="2026-11-27 `x`\n# h")
    assert text.endswith("生成日時: ``2026-11-27 `x` # h``\n")


# ---------------------------------------------------------------------------
# checkboxes, verdicts, the review and the unverified marks
# ---------------------------------------------------------------------------


def test_check_items_are_checkboxes_split_by_where(rules: RuleSet) -> None:
    event, ending = _real(Product.APACHE, "2.4.71")
    entries = _entries_for(
        event,
        rules,
        check_items={"codebase": ["one", "two *x*"], "runtime": ["three"]},
    )
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="ja", generated_at=STAMP
    )
    n = len(entries)
    assert text.count("- [ ] one\n") == n
    assert text.count("- [ ] two \\*x\\*\n") == n
    assert text.count("- [ ] three\n") == n
    assert len(re.findall(r"^- \[ \] ", text, flags=re.MULTILINE)) == 3 * n
    block = text.split("#### 確認項目")[1].split("#### 確認コマンド")[0]
    assert block.index("**コードベース側**") < block.index("- [ ] one")
    assert block.index("- [ ] one") < block.index("**サーバー・タスク内側**")
    assert block.index("**サーバー・タスク内側**") < block.index("- [ ] three")


def test_an_empty_list_of_check_items_is_said_not_left_blank(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(event, rules, check_items={"codebase": [], "runtime": ["only this"]})
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="en", generated_at=STAMP
    )
    assert "**Codebase**\n\nnone (not in the skill's output)" in text


@pytest.mark.parametrize(
    ("lang", "words"),
    [
        ("ja", {"not_applicable": "対象外", "applicable": "該当", "needs_review": "要確認"}),
        (
            "en",
            {
                "not_applicable": "Not applicable",
                "applicable": "Applicable",
                "needs_review": "Needs review",
            },
        ),
    ],
)
def test_verdicts_are_shown_in_the_readers_language(
    lang: str, words: dict[str, str], rules: RuleSet
) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    criteria = [
        {"condition": f"cond {i}", "verdict": v, "condition_numbers": [1]}
        for i, v in enumerate(words)
    ]
    entries = _entries_for(event, rules, criteria=criteria)
    text = build_runbook(
        event,
        ending,
        rules,
        _valid(event, entries),
        lang=lang,  # type: ignore[arg-type]
        generated_at=STAMP,
    )
    basis = "(条件 1 に依る)" if lang == "ja" else "(based on condition 1)"
    for i, shown in enumerate(words.values()):
        assert f"- cond {i} → **{shown}** {basis}\n" in text
    assert "not_applicable" not in text and "needs_review" not in text


@pytest.mark.parametrize(
    ("lang", "two", "none"),
    [
        ("ja", "- both → **該当** (条件 1・2 に依る)\n", "- unsure → **要確認**\n"),
        (
            "en",
            "- both → **Applicable** (based on conditions 1, 2)\n",
            "- unsure → **Needs review**\n",
        ),
    ],
)
def test_a_criterion_shows_the_condition_numbers_it_rests_on(
    lang: str, two: str, none: str, rules: RuleSet
) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(event, rules)
    for entry in entries:
        entry["conditions"].append({"quote": entry["conditions"][0]["quote"], "summary": "same"})
        # given out of order and twice: the reader sees them once, in order
        entry["criteria"] = [
            {"condition": "both", "verdict": "applicable", "condition_numbers": [2, 1, 2]},
            {"condition": "unsure", "verdict": "needs_review", "condition_numbers": []},
        ]
    text = build_runbook(
        event,
        ending,
        rules,
        _valid(event, entries),
        lang=lang,  # type: ignore[arg-type]
        generated_at=STAMP,
    )
    assert two in text
    assert none in text  # a row that rests on no condition shows no number


def test_the_condition_numbers_point_at_the_numbered_conditions_of_the_same_cve(
    rules: RuleSet,
) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(event, rules)
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="ja", generated_at=STAMP
    )
    assert "**1.** 原文の引用:" in text
    assert "(条件 1 に依る)" in text


def test_commands_the_rule_files_do_not_hold_are_marked_and_the_others_are_not(
    rules: RuleSet,
) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    verified = rules.products[Product.NGINX].commands[0]
    entries = _entries_for(event, rules)
    entries[0]["commands"] = [
        {"command": verified, "purpose": "verified", "where": "runtime"},
        {"command": f"  {verified.replace(' ', '   ')}  ", "purpose": "spaced", "where": "runtime"},
        {"command": "nginx -v; id", "purpose": "starts with a verified one", "where": "runtime"},
        {"command": "nginx -t", "purpose": "never verified", "where": "codebase"},
        {"command": rules.access.commands[0], "purpose": "from access.md", "where": "runtime"},
    ]
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="ja", generated_at=STAMP
    )
    section = text.split("## 2. CVE ごとの確認")[1].split("### CVE")[1]
    items = {
        m.group("purpose"): m.group("body")
        for m in re.finditer(
            r"目的: (?P<purpose>[^\n]+)\n\n(?P<body>.*?)```sh\n(?P<cmd>.*?)\n```",
            section,
            re.DOTALL,
        )
    }
    assert set(items) == {
        "verified",
        "spaced",
        "starts with a verified one",
        "never verified",
        "from access.md",
    }
    marked = {p for p, body in items.items() if "未検証のコマンド" in body}
    assert marked == {"starts with a verified one", "never verified"}
    # the mark is right above its command, not after it
    for purpose in marked:
        assert items[purpose].strip().startswith("> ⚠ **未検証のコマンド**")


def test_the_unverified_mark_in_english(rules: RuleSet) -> None:
    text, *_ = _real_runbook(Product.NGINX, "1.30.8", "en", rules)
    assert "> ⚠ **Unverified command**: " in text
    assert text.count("Unverified command") == 1  # one CVE, one unverified command


def test_commands_are_grouped_by_where_and_shown_as_the_skill_wrote_them(
    rules: RuleSet,
) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(event, rules)
    entries[0]["commands"] = [
        {"command": "echo `id`", "purpose": "r", "where": "runtime"},
        {"command": "grep -r '```' .", "purpose": "c", "where": "codebase"},
    ]
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="ja", generated_at=STAMP
    )
    block = text.split("#### 確認コマンド")[1].split("#### 判定基準")[0]
    assert block.index("**コードベース側**") < block.index("**サーバー・タスク内側**")
    assert "```sh\necho `id`\n```" in block
    assert "````sh\ngrep -r '```' .\n````" in block  # a longer fence: nothing can close it early


def test_needs_review_is_shown_loudly_with_its_reason(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(
        event,
        rules,
        needs_review=True,
        review_reason="The text names no condition.",
        conditions=[],
        criteria=[{"condition": "cannot tell", "verdict": "needs_review", "condition_numbers": []}],
    )
    for lang, flag, callout, none in (
        (
            "ja",
            "(要確認)",
            "> **要確認**: The text names no condition.",
            "読み取れなかった(要確認)",
        ),
        (
            "en",
            " (needs review)",
            "> **Needs review**: The text names no condition.",
            "could not be read (needs review)",
        ),
    ):
        text = build_runbook(
            event,
            ending,
            rules,
            _valid(event, entries),
            lang=lang,  # type: ignore[arg-type]
            generated_at=STAMP,
        )
        assert re.search(rf"^### CVE-2026-132779{re.escape(flag)}$", text, re.MULTILINE)
        assert callout in text
        assert none in text
        # the call-out comes before the conditions
        assert text.index(callout) < text.index(none)


def test_a_cve_that_needs_no_review_has_no_review_mark(rules: RuleSet) -> None:
    text, *_ = _real_runbook(Product.NGINX, "1.30.8", "ja", rules)
    assert "(要確認)" not in text.split("## 2.")[1]
    assert "> **要確認**" not in text


# ---------------------------------------------------------------------------
# the skill's words are data
# ---------------------------------------------------------------------------

NASTY_QUOTE = (
    "# not a heading\n- not a list <script>alert(1)</script> & &amp; | pipe\n"
    "```\nnot the end\n````\n*stars* _under_ [link](http://x.invalid) @user #12 $x$ Done. "
    "```not a fence``` ~~~ Then @team? ## not a heading either"
)
# What the block shows: only the spaces after "Done." and "@team?" are line breaks.
NASTY_SHOWN = NASTY_QUOTE.replace("Done. ", "Done.\n").replace("@team? ", "@team?\n")


_JA_QUOTE_NOTE = "表示のため、文の切れ目と長い行の空白を改行に置き換えてある"


def _nasty_event() -> NewRelease:
    adv = advisory("CVE-2026-100001", text=NASTY_QUOTE + "\nand more text.")
    return NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=(adv,)),
        advisories=(adv,),
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )


def test_a_quote_with_markdown_specials_changes_only_spaces_into_line_breaks(
    rules: RuleSet,
) -> None:
    # The quote used to be shown character for character. It still is, except that a space may
    # be a line break (the block is read without scrolling sideways), so the test states that
    # form: same length, and each position is the same character or a space turned into "\n".
    event = _nasty_event()
    entries = _entries_for(event, rules)
    entries[0]["conditions"] = [{"quote": NASTY_QUOTE, "summary": "the summary"}]
    text = build_runbook(event, (), rules, _valid(event, entries), lang="ja", generated_at=STAMP)
    blocks = [m.group(0) for m in FENCE_RE.finditer(text) if "not a heading" in m.group(0)]
    assert len(blocks) == 1
    block = blocks[0]
    assert block.splitlines()[0] == "`````text"  # longer than the ```` inside the quote
    assert block == f"`````text\n{NASTY_SHOWN}\n`````"
    shown = block[len("`````text\n") : -len("\n`````")]
    assert len(shown) == len(NASTY_QUOTE)
    for original, now in zip(NASTY_QUOTE, shown, strict=True):
        assert now == original or (original == " " and now == "\n")
    # the fixed line under the label says so, and sits outside the block
    assert _JA_QUOTE_NOTE in text and _JA_QUOTE_NOTE not in block
    # nothing of it leaks out of the block
    outside = _outside_fences(text)
    for leak in ("<script>", "not a heading", "&amp;", "@user", "$x$"):
        assert leak not in outside


def test_a_quote_with_windows_line_endings_is_shown_with_plain_ones(rules: RuleSet) -> None:
    event = _nasty_event()
    entries = _entries_for(event, rules)
    quote = "# not a heading\r\n- not a list"
    entries[0]["conditions"] = [{"quote": quote, "summary": "s"}]
    text = build_runbook(event, (), rules, _valid(event, entries), lang="ja", generated_at=STAMP)
    assert "```text\n# not a heading\n- not a list\n```" in text
    assert "\r" not in text


def test_the_summary_and_the_other_texts_are_plain_text_not_markdown(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    nasty = "# H <b>x</b> `code` *s* _u_ [a](b) | ~~s~~ $m$ &amp;\nsecond line"
    entries = _entries_for(event, rules)
    entries[0]["conditions"] = [{"quote": entries[0]["conditions"][0]["quote"], "summary": nasty}]
    entries[0]["check_items"] = {"codebase": [nasty], "runtime": []}
    entries[0]["commands"][0]["purpose"] = nasty
    entries[0]["criteria"] = [
        {"condition": nasty, "verdict": "applicable", "condition_numbers": [1]}
    ]
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="ja", generated_at=STAMP
    )
    escaped = inline(nasty)
    assert "\n" not in escaped
    assert escaped.startswith("# H \\<b\\>x\\</b\\> \\`code\\` \\*s\\* \\_u\\_ \\[a\\]")
    for line in (
        f"要約: {escaped}",
        f"- [ ] {escaped}",
        f"目的: {escaped}",
        f"- {escaped} → **該当**",
    ):
        assert line in text
    outside = _outside_fences(text)
    assert "<b>" not in outside and "`code`" not in outside


def test_the_reason_a_cve_needs_review_is_escaped(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    entries = _entries_for(
        event,
        rules,
        needs_review=True,
        review_reason="<img src=x> *why*",
        conditions=[],
        criteria=[{"condition": "unclear", "verdict": "needs_review", "condition_numbers": []}],
    )
    text = build_runbook(
        event, ending, rules, _valid(event, entries), lang="en", generated_at=STAMP
    )
    assert "> **Needs review**: \\<img src=x\\> \\*why\\*" in text
    assert re.search(r"(?<!\\)<img", text) is None


def test_evidence_urls_are_links_without_repeats_and_odd_ones_become_code(rules: RuleSet) -> None:
    odd = "https://example.invalid/a>b"
    plain = "https://example.invalid/advisory"
    # both pages are the advisory's own: only the URLs handed in for a CVE may be cited for it
    adv = advisory("CVE-2026-100001", text="Something bad happens.").model_copy(
        update={"evidence_urls": (plain, odd)}
    )
    event = NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=(adv,)),
        advisories=(adv,),
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    entry = cve_entry("CVE-2026-100001")
    entry["evidence_urls"] = [plain, plain, odd]
    result = validate_output(event, dump(document(entry)))
    assert isinstance(result, Valid)
    text = build_runbook(event, (), rules, result.output, lang="en", generated_at=STAMP)
    block = text.split("#### Sources")[1].split("---")[0]
    assert block.strip().splitlines() == [f"- <{plain}>", f"- `{odd}`"]


# ---------------------------------------------------------------------------
# what happens with advisories the skill was not given, and with other event kinds
# ---------------------------------------------------------------------------


def _event_with_unhandled_advisories() -> NewRelease:
    good = advisory("CVE-2026-100001", text="Something bad happens.")
    no_text = advisory("CVE-2026-100002", text=None, reasons=("the source gives no text",))
    no_cve = advisory("core-1", cve_ids=(), text="Another text.", reasons=("no CVE yet",))
    advs = (good, no_text, no_cve)
    return NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=advs),
        advisories=advs,
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_advisories_that_could_not_be_handed_over_are_listed_as_needing_review(
    lang: str, rules: RuleSet
) -> None:
    event = _event_with_unhandled_advisories()
    output = _valid(event, [cve_entry("CVE-2026-100001")])
    text = build_runbook(
        event,
        (),
        rules,
        output,
        lang=lang,  # type: ignore[arg-type]
        generated_at=STAMP,
    )
    if lang == "ja":
        heading = "### 確認の対象にできなかったアドバイザリ(要確認)"
        lines = ["- `CVE-2026-100002`: 公式の本文が取れなかった", "- `core-1`: CVE 番号が無い"]
    else:
        heading = "### Advisories that could not be checked (to be verified)"
        lines = [
            "- `CVE-2026-100002`: the official text could not be obtained",
            "- `core-1`: no CVE id",
        ]
    assert heading in text
    block = text.split(heading)[1].split("\n### ")[0]
    for line in lines:
        assert line in block
    assert text.index(heading) < text.index("### CVE-2026-100001")


@pytest.mark.parametrize("lang", ["ja", "en"])
def test_a_cve_without_an_official_text_gets_its_own_review_section_and_nothing_made_up(
    lang: str, rules: RuleSet
) -> None:
    advs = (
        advisory("CVE-2026-100001", text="First text here."),
        advisory("CVE-2026-100002", text=None, reasons=("the source gives no text",)),
        advisory("CVE-2026-100003", text="Third text here."),
    )
    event = NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=advs),
        advisories=advs,
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    entries = [
        cve_entry("CVE-2026-100001", quote="First text here."),
        cve_entry("CVE-2026-100003", quote="Third text here."),
    ]
    text = build_runbook(
        event,
        (),
        rules,
        _valid(event, entries),
        lang=lang,  # type: ignore[arg-type]
        generated_at=STAMP,
    )
    flag, callout, parts = (
        (
            "(要確認)",
            "**要確認(公式の本文が取れなかった)**",
            ("成立条件", "確認項目", "確認コマンド"),
        )
        if lang == "ja"
        else (
            " (needs review)",
            "**Needs review (the official text could not be obtained)**",
            ("Conditions", "Items to check", "Commands"),
        )
    )
    # in the order of the collected data: the middle CVE keeps its place
    assert re.findall(r"^### (CVE-\d+-\d+)", text, flags=re.MULTILINE) == [
        "CVE-2026-100001",
        "CVE-2026-100002",
        "CVE-2026-100003",
    ]
    section = text.split(f"### CVE-2026-100002{flag}\n")[1].split("\n### CVE-")[0]
    assert f"> {callout}: " in section
    assert "`CVE-2026-100002`" in section
    assert "- <https://example.invalid/advisory>" in section
    for part in parts:  # no condition, item or command is made up for it
        assert f"#### {part}" not in section
    assert "- [ ]" not in section and "```sh" not in section
    # the two CVEs that were handed over are untouched
    for ok in ("CVE-2026-100001", "CVE-2026-100003"):
        assert re.search(rf"^### {ok}$", text, flags=re.MULTILINE)


def test_a_cve_that_another_advisory_carries_with_a_text_is_checked_normally(
    rules: RuleSet,
) -> None:
    no_text = advisory("node-vuln-1", cve_ids=("CVE-2026-100001",), text=None, reasons=("no text",))
    with_text = advisory("node-vuln-2", cve_ids=("CVE-2026-100001",), text="Something bad happens.")
    event = NewRelease(
        product=Product.NODE,
        release=release("22.1.2", product=Product.NODE, advisories=(no_text, with_text)),
        advisories=(no_text, with_text),
        series=SeriesStatus(
            series="22", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    text = build_runbook(
        event,
        (),
        rules,
        _valid(event, [cve_entry("CVE-2026-100001")]),
        lang="en",
        generated_at=STAMP,
    )
    assert re.search(r"^### CVE-2026-100001$", text, flags=re.MULTILINE)
    assert "could not be obtained)**" not in text  # the CVE has a text: no review call-out
    assert "- `node-vuln-1`: the official text could not be obtained" in text  # still listed


def test_an_event_with_no_cve_id_at_all_says_so(rules: RuleSet) -> None:
    adv = advisory("core-1", cve_ids=(), text="Some text.", reasons=("no CVE yet",))
    event = NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=(adv,)),
        advisories=(adv,),
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    text = build_runbook(event, (), rules, _valid(event, []), lang="en", generated_at=STAMP)
    assert "No CVE id was recorded for this release, so there is nothing to check" in text
    assert "### CVE-" not in text
    assert "- `core-1`: no CVE id" in text


def test_cves_come_in_the_order_of_the_collected_data_not_of_the_output(rules: RuleSet) -> None:
    advs = (
        advisory("CVE-2026-100003", text="Third text here."),
        advisory("CVE-2026-100001", text="First text here."),
        advisory("CVE-2026-100002", text="Second text here."),
    )
    event = NewRelease(
        product=Product.NGINX,
        release=release("1.2.4", advisories=advs),
        advisories=advs,
        series=SeriesStatus(
            series="1.2", support="supported", ends_on=None, days_until_end=None, ending_soon=False
        ),
    )
    entries = [
        cve_entry("CVE-2026-100001", quote="First text here."),
        cve_entry("CVE-2026-100002", quote="Second text here."),
        cve_entry("CVE-2026-100003", quote="Third text here."),
    ]
    text = build_runbook(event, (), rules, _valid(event, entries), lang="en", generated_at=STAMP)
    assert re.findall(r"^### (CVE-\S+)", text, flags=re.MULTILINE) == [
        "CVE-2026-100003",
        "CVE-2026-100001",
        "CVE-2026-100002",
    ]
    reversed_out = _valid(event, entries[::-1])
    assert build_runbook(event, (), rules, reversed_out, lang="en", generated_at=STAMP) == text


def test_a_cve_attached_later_gets_a_runbook_too(rules: RuleSet) -> None:
    adv = advisory("CVE-2026-100001", text="Something bad happens.")
    event = NewCve(
        product=Product.NGINX,
        advisory=adv,
        release_versions=("1.2.4",),
        series=(
            SeriesStatus(
                series="1.2",
                support="supported",
                ends_on=None,
                days_until_end=None,
                ending_soon=False,
            ),
        ),
    )
    text = build_runbook(
        event, (), rules, _valid(event, _entries_for(event, rules)), lang="ja", generated_at=STAMP
    )
    assert text.startswith(build_header(event, (), "ja"))
    assert "### CVE-2026-100001\n\nアドバイザリ: `CVE-2026-100001`" in text


def test_the_ending_warning_of_the_overview_is_kept(rules: RuleSet) -> None:
    event, ending = _real(Product.PHP, "8.2.36")
    text = build_runbook(
        event, ending, rules, _valid(event, _entries_for(event, rules)), generated_at=STAMP
    )
    assert ENDING_WARNING_JA.format(days=34) in text


# ---------------------------------------------------------------------------
# refusals
# ---------------------------------------------------------------------------


def test_an_output_that_is_not_the_events_cves_is_refused(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    other = _nasty_event()
    foreign = _valid(other, _entries_for(other, rules))
    with pytest.raises(ValueError, match="validate it before building"):
        build_runbook(event, ending, rules, foreign, generated_at=STAMP)
    with pytest.raises(ValueError, match="validate it before building"):
        build_runbook(event, ending, rules, RunbookOutput(cves=()), generated_at=STAMP)


def test_an_unknown_language_or_an_empty_time_is_refused(rules: RuleSet) -> None:
    event, ending = _real(Product.NGINX, "1.30.8")
    output = _valid(event, _entries_for(event, rules))
    with pytest.raises(ValueError, match="unsupported language"):
        build_runbook(event, ending, rules, output, lang="fr", generated_at=STAMP)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="generated_at"):
        build_runbook(event, ending, rules, output, generated_at="  \n ")


def test_a_rule_set_without_the_products_file_is_refused() -> None:
    php_only = load_rules(RULES_DIR, products=[Product.PHP])
    event, ending = _real(Product.NGINX, "1.30.8")
    output = RunbookOutput(cves=())
    with pytest.raises(ValueError, match="no file for nginx"):
        build_runbook(event, ending, php_only, output, generated_at=STAMP)


def test_an_advisory_update_is_not_a_runbook(rules: RuleSet) -> None:
    from advisory_runbook.events import AdvisoryUpdate

    adv = advisory("CVE-2026-100001")
    update = AdvisoryUpdate(
        product=Product.NGINX, advisory=adv, changes=(), release_versions=(), series=()
    )
    with pytest.raises(TypeError):
        build_runbook(update, (), rules, RunbookOutput(cves=()), generated_at=STAMP)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# the Markdown helpers
# ---------------------------------------------------------------------------


def test_inline_escapes_and_collapses() -> None:
    assert inline("a  b\n c") == "a b c"
    assert inline(r"\ ` * _ [ ] < > | & ~ $") == r"\\ \` \* \_ \[ \] \< \> \| \& \~ \$"
    assert inline("日本語 text") == "日本語 text"


def test_code_span_survives_backticks() -> None:
    assert code("a") == "`a`"
    assert code("a`b") == "``a`b``"
    assert code("`a`") == "`` `a` ``"
    assert code("a ``b`` c") == "```a ``b`` c```"


def test_fenced_grows_with_the_backticks_in_the_text() -> None:
    assert fenced("x") == "```text\nx\n```"
    assert fenced("```") == "````text\n```\n````"
    assert fenced("a\n`````\nb", "sh") == "``````sh\na\n`````\nb\n``````"
    assert fenced("a\r\nb\rc") == "```text\na\nb\nc\n```"


def test_link_or_code() -> None:
    assert link_or_code("https://example.invalid/a?b=c") == "<https://example.invalid/a?b=c>"
    assert link_or_code("https://example.invalid/a>b") == "`https://example.invalid/a>b`"
    assert link_or_code("https://example.invalid/a b") == "`https://example.invalid/a b`"
    assert link_or_code("javascript:alert(1)") == "`javascript:alert(1)`"
