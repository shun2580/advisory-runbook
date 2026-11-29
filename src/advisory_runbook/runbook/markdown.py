"""The whole runbook as Markdown, put together from the collected data, the rule files and the
skill's validated output.

The document has the three parts of the specification, in this order:

0. the overview (``header.build_header``: the fixed disclaimer comes first);
1. the preparation (the rule files: how to get in, where the configuration is, and the
   distribution-package branch);
2. the checks per CVE (the skill's output, shown as data; commands that the rule files do not
   hold are marked).

What the script adds and what it does not
-----------------------------------------
Only the skill's output is shown in section 2; severity and versions appear only in the table of
section 0 (from the collected data). No sentence here states an urgency or a priority.

The same input gives the same text. The only value that changes from run to run is
``generated_at``: one line at the very end, written by the caller as given.

How the skill's words are shown
-------------------------------
The skill's text is data (it was written after reading an external text) and must not change the
Markdown around it:

* a ``quote`` is shown in a fenced block (see ``mdtext.fenced``) **character for character**,
  except that some spaces are line breaks, so that the block can be read without scrolling
  sideways (``mdtext.fold``; the check of the quotation is made on the JSON ``quote``, not on
  this text);
* ``summary``, check items, purposes, criteria and reasons are plain text: Markdown specials are
  escaped, so a backtick or an asterisk is shown as itself and starts nothing;
* a command is shown in a ``sh`` fenced block, exactly as the skill wrote it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from advisory_runbook.events import EndingSeries, NewCve, NewRelease
from advisory_runbook.models import Advisory, Product
from advisory_runbook.runbook.header import PRODUCT_NAMES, Lang, build_header
from advisory_runbook.runbook.mdtext import code, fenced, fold, inline, link_or_code
from advisory_runbook.runbook.output import (
    Criterion,
    CveRunbook,
    RunbookOutput,
    Verdict,
    Where,
)
from advisory_runbook.runbook.rules import RuleSet
from advisory_runbook.runbook.validate import SkippedAdvisory, claude_input


@dataclass(frozen=True)
class _Words:
    """Every sentence this module writes, in one language."""

    h_prepare: str
    h_distro: str
    h_checks: str
    h_skipped: str
    h_conditions: str
    h_items: str
    h_commands: str
    h_criteria: str
    h_evidence: str
    review_suffix: str  # appended to the heading of a CVE that needs review
    review_callout: str  # {reason}
    advisory_label: str
    quote_label: str
    quote_note: str  # fixed line under the label of a quotation: its line breaks are for display
    summary_label: str
    conditions_none: str
    where_codebase: str
    where_runtime: str
    purpose: str
    unverified: str  # the mark for a command that the rule files do not hold
    unverified_note: str
    none_given: str
    commands_none: str
    criteria_none: str
    criterion_line: str  # {condition} {verdict}
    based_on_one: str  # {numbers}: appended to a criterion line that rests on one condition
    based_on_many: str  # {numbers}: ... on several conditions
    numbers_sep: str
    verdicts: dict[Verdict, str]
    no_cves: str
    skipped_line: str  # {advisory} {reasons}
    skip_no_text: str
    unreadable_callout: str  # the call-out of a CVE whose official text could not be obtained
    skip_no_cve: str
    skip_sep: str
    generated_at: str


_JA = _Words(
    h_prepare="## 1. 準備",
    h_distro="### ディストリのパッケージの場合",
    h_checks="## 2. CVE ごとの確認",
    h_skipped="### 確認の対象にできなかったアドバイザリ(要確認)",
    h_conditions="#### 成立条件",
    h_items="#### 確認項目",
    h_commands="#### 確認コマンド",
    h_criteria="#### 判定基準",
    h_evidence="#### 根拠 URL",
    review_suffix="(要確認)",
    review_callout="**要確認**: {reason}",
    advisory_label="アドバイザリ",
    quote_label="原文の引用:",
    quote_note="表示のため、文の切れ目と長い行の空白を改行に置き換えてある(改行の所は、原文では空白のことがある)。",
    summary_label="要約",
    conditions_none="読み取れなかった(要確認)",
    where_codebase="コードベース側",
    where_runtime="サーバー・タスク内側",
    purpose="目的",
    unverified="⚠ **未検証のコマンド**",
    unverified_note="ルール集に無いコマンドです。実行の前に、内容を公式のドキュメントで確かめてください。",
    none_given="なし(スキルの出力に無い)",
    commands_none="なし(スキルの出力に無い)",
    criteria_none="示されなかった(要確認)",
    criterion_line="- {condition} → **{verdict}**",
    based_on_one="(条件 {numbers} に依る)",
    based_on_many="(条件 {numbers} に依る)",
    numbers_sep="・",
    verdicts={"not_applicable": "対象外", "applicable": "該当", "needs_review": "要確認"},
    no_cves="確認できる CVE 番号が、このリリースの記録に無かった(要確認)",
    skipped_line="- {advisory}: {reasons}",
    skip_no_text="公式の本文が取れなかった",
    unreadable_callout=(
        "**要確認(公式の本文が取れなかった)**: "
        "成立条件・確認項目・確認コマンド・判定基準は作っていません。"
        "根拠のリンク先の原文を確認してください。"
    ),
    skip_no_cve="CVE 番号が無い",
    skip_sep="・",
    generated_at="生成日時",
)

_EN = _Words(
    h_prepare="## 1. Preparation",
    h_distro="### If it was installed from a distribution package",
    h_checks="## 2. Checks per CVE",
    h_skipped="### Advisories that could not be checked (to be verified)",
    h_conditions="#### Conditions",
    h_items="#### Items to check",
    h_commands="#### Commands",
    h_criteria="#### Criteria",
    h_evidence="#### Sources",
    review_suffix=" (needs review)",
    review_callout="**Needs review**: {reason}",
    advisory_label="Advisory",
    quote_label="Quotation from the source:",
    quote_note=(
        "For display, the spaces at sentence ends and in long lines were replaced with line breaks"
        " (a line break here may be a space in the source)."
    ),
    summary_label="Summary",
    conditions_none="could not be read (needs review)",
    where_codebase="Codebase",
    where_runtime="Server / task (inside)",
    purpose="Purpose",
    unverified="⚠ **Unverified command**",
    unverified_note=(
        "This command is not in the rule set. Before running it, check what it does"
        " in the official documentation."
    ),
    none_given="none (not in the skill's output)",
    commands_none="none (not in the skill's output)",
    criteria_none="none were given (needs review)",
    criterion_line="- {condition} → **{verdict}**",
    based_on_one="(based on condition {numbers})",
    based_on_many="(based on conditions {numbers})",
    numbers_sep=", ",
    verdicts={
        "not_applicable": "Not applicable",
        "applicable": "Applicable",
        "needs_review": "Needs review",
    },
    no_cves="No CVE id was recorded for this release, so there is nothing to check (needs review)",
    skipped_line="- {advisory}: {reasons}",
    skip_no_text="the official text could not be obtained",
    unreadable_callout=(
        "**Needs review (the official text could not be obtained)**: "
        "no conditions, items to check, commands or criteria were made. "
        "Check the original at the linked sources."
    ),
    skip_no_cve="no CVE id",
    skip_sep=", ",
    generated_at="Generated at",
)

_WORDS: Final[dict[str, _Words]] = {"ja": _JA, "en": _EN}


def _cve_order(event: NewRelease | NewCve) -> list[str]:
    """Every CVE of the event, in the order of the collected data.

    The order is the advisories' order, and within an advisory its ``cve_ids`` order; a CVE
    carried by several advisories comes where it first appears.
    """
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    seen: list[str] = []
    for adv in advisories:
        for cve in adv.cve_ids:
            if cve not in seen:
                seen.append(cve)
    return seen


def _advisories_of(event: NewRelease | NewCve, cve: str) -> list[Advisory]:
    advisories = event.advisories if isinstance(event, NewRelease) else (event.advisory,)
    return [a for a in advisories if cve in a.cve_ids]


# ---------------------------------------------------------------------------
# section 1
# ---------------------------------------------------------------------------


def _prepare_section(product: Product, rules: RuleSet, lang: Lang, w: _Words) -> list[str]:
    """Section 1: the rule files' text, copied as it is (it is the repository's own text)."""
    product_file = rules.products[product]
    return [
        w.h_prepare,
        rules.access.prepare[lang],
        product_file.prepare[lang],
        w.h_distro,
        product_file.distro[lang],
    ]


# ---------------------------------------------------------------------------
# section 2
# ---------------------------------------------------------------------------


def _conditions(cve: CveRunbook, w: _Words) -> list[str]:
    blocks = [w.h_conditions]
    if not cve.conditions:
        blocks.append(w.conditions_none)
        return blocks
    for i, cond in enumerate(cve.conditions, start=1):
        blocks.append(
            "\n\n".join(
                [
                    f"**{i}.** {w.quote_label}",
                    w.quote_note,
                    fenced(fold(cond.quote)),
                    f"{w.summary_label}: {inline(cond.summary)}",
                ]
            )
        )
    return blocks


def _items(cve: CveRunbook, w: _Words) -> list[str]:
    blocks = [w.h_items]
    for label, items in (
        (w.where_codebase, cve.check_items.codebase),
        (w.where_runtime, cve.check_items.runtime),
    ):
        shown = [f"- [ ] {inline(item)}" for item in items] or [w.none_given]
        blocks.append("\n".join([f"**{label}**", "", *shown]))
    return blocks


def _commands(cve: CveRunbook, product: Product, rules: RuleSet, w: _Words) -> list[str]:
    blocks = [w.h_commands]
    if not cve.commands:
        blocks.append(w.commands_none)
        return blocks
    where_labels: dict[Where, str] = {"codebase": w.where_codebase, "runtime": w.where_runtime}
    for where, label in where_labels.items():
        mine = [c for c in cve.commands if c.where == where]
        if not mine:
            continue
        blocks.append(f"**{label}**")
        for c in mine:
            # the mark sits right above the command it is about, after the purpose line
            lines = [f"{w.purpose}: {inline(c.purpose)}", ""]
            if not rules.is_verified(product, c.command):
                lines.extend([f"> {w.unverified}: {w.unverified_note}", ""])
            lines.append(fenced(c.command, "sh"))
            blocks.append("\n".join(lines))
    return blocks


def _criteria(cve: CveRunbook, w: _Words) -> list[str]:
    blocks = [w.h_criteria]
    if not cve.criteria:
        blocks.append(w.criteria_none)
        return blocks
    blocks.append("\n".join(_criterion_line(c, w) for c in cve.criteria))
    return blocks


def _criterion_line(criterion: Criterion, w: _Words) -> str:
    line = w.criterion_line.format(
        condition=inline(criterion.condition), verdict=w.verdicts[criterion.verdict]
    )
    numbers = sorted(set(criterion.condition_numbers))
    if not numbers:
        return line  # a needs_review row may rest on no condition: nothing is shown
    shown = w.numbers_sep.join(str(n) for n in numbers)
    template = w.based_on_one if len(numbers) == 1 else w.based_on_many
    return f"{line} {template.format(numbers=shown)}"


def _evidence(cve: CveRunbook, w: _Words) -> list[str]:
    urls = list(dict.fromkeys(cve.evidence_urls))
    return [w.h_evidence, "\n".join(f"- {link_or_code(u)}" for u in urls)]


def _cve_section(
    event: NewRelease | NewCve, cve: CveRunbook, rules: RuleSet, w: _Words
) -> list[str]:
    heading = f"### {cve.cve_id}"
    if cve.needs_review:
        heading += w.review_suffix
    ids = ", ".join(code(a.advisory_id) for a in _advisories_of(event, cve.cve_id))
    blocks = [heading, f"{w.advisory_label}: {ids}"]
    if cve.needs_review and cve.review_reason is not None:
        blocks.append(f"> {w.review_callout.format(reason=inline(cve.review_reason))}")
    blocks.extend(_conditions(cve, w))
    blocks.extend(_items(cve, w))
    blocks.extend(_commands(cve, event.product, rules, w))
    blocks.extend(_criteria(cve, w))
    blocks.extend(_evidence(cve, w))
    return blocks


def _unreadable_section(event: NewRelease | NewCve, cve_id: str, w: _Words) -> list[str]:
    """A CVE the skill was not given (no official text): said, not dropped.

    Nothing is made up for it: no condition, item, command or criterion. The reader gets the
    advisories that carry it and the source URLs the collection step recorded.
    """
    carriers = _advisories_of(event, cve_id)
    ids = ", ".join(code(a.advisory_id) for a in carriers)
    urls = list(dict.fromkeys(u for a in carriers for u in a.evidence_urls))
    return [
        f"### {cve_id}{w.review_suffix}",
        f"{w.advisory_label}: {ids}",
        f"> {w.unreadable_callout}",
        w.h_evidence,
        "\n".join(f"- {link_or_code(u)}" for u in urls),
    ]


def _skipped_lines(skipped: Sequence[SkippedAdvisory], w: _Words) -> list[str]:
    names = {"no_text": w.skip_no_text, "no_cve_id": w.skip_no_cve}
    return [
        w.skipped_line.format(
            advisory=code(s.advisory_id), reasons=w.skip_sep.join(names[r] for r in s.reasons)
        )
        for s in skipped
    ]


def _checks_section(
    event: NewRelease | NewCve, output: RunbookOutput, rules: RuleSet, w: _Words
) -> list[str]:
    handed = claude_input(event)
    by_id = {c.cve_id: c for c in output.cves}
    if set(by_id) != handed.cve_ids or len(by_id) != len(output.cves):
        raise ValueError(
            "the skill's output does not hold exactly the CVEs of the event "
            f"(expected {sorted(handed.cve_ids)}, got {sorted(c.cve_id for c in output.cves)}): "
            "validate it before building the runbook"
        )
    blocks = [w.h_checks]
    if handed.skipped:
        blocks.append(w.h_skipped)
        blocks.append("\n".join(_skipped_lines(handed.skipped, w)))
    order = _cve_order(event)
    if not order:
        blocks.append(w.no_cves)
    for cve_id in order:
        if cve_id in by_id:
            blocks.extend(_cve_section(event, by_id[cve_id], rules, w))
        else:  # every advisory that carries it lacks an official text (see ``claude_input``)
            blocks.extend(_unreadable_section(event, cve_id, w))
    return blocks


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------


def build_runbook(
    event: NewRelease | NewCve,
    ending_series: Sequence[EndingSeries],
    rules: RuleSet,
    output: RunbookOutput,
    *,
    lang: Lang = "ja",
    generated_at: str,
) -> str:
    """Return the whole runbook of ``event`` as Markdown (ends with one newline).

    ``output`` is the skill's output that **passed validation** (``validate.Valid.output``);
    ``generated_at`` is the one value that differs between runs, written as the last line.

    Raises ``ValueError`` for an unknown language, an empty ``generated_at``, or an ``output``
    that does not hold exactly the CVEs of the event (it was not validated against this event),
    or a ``rules`` without the event's product; ``TypeError`` for an event that is not a
    ``new_release`` / ``new_cve``.
    """
    if lang not in _WORDS:
        raise ValueError(f"unsupported language: {lang!r} (expected 'ja' or 'en')")
    stamp = " ".join(generated_at.split())
    if not stamp:
        raise ValueError("generated_at must not be empty")
    w = _WORDS[lang]
    header = build_header(event, ending_series, lang).rstrip("\n")  # TypeError for other events
    if event.product not in rules.products:
        raise ValueError(f"the rule set has no file for {PRODUCT_NAMES[event.product]}")
    blocks = [
        header,
        *_prepare_section(event.product, rules, lang, w),
        *_checks_section(event, output, rules, w),
        "---",
        f"{w.generated_at}: {code(stamp)}",
    ]
    return "\n\n".join(blocks) + "\n"
