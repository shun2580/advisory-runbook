"""Two sets of runs side by side (``python -m tools.variance --compare-root``).

The folders are made-up ones written like the runner's (see ``test_tools_variance.py``). What is
fixed here: the counts of the side-by-side tables, how a product whose version changed is shown,
that a record without the field that names the conditions (every earlier record) and one with it
can both be read and put against each other, and that a figure that cannot be read is "無し".
Nothing here starts ``claude``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tools import variance
from tools.variance import ABSENT

from advisory_runbook.runbook.rules import RuleSet, load_rules
from tests.runbook_helpers import RULES_DIR
from tests.test_tools_variance import CVE_A, CVE_B, entry, write_run

CVE_C = "CVE-2026-100003"
KEY = "condition_numbers"


@pytest.fixture(scope="module")
def rules() -> RuleSet:
    return load_rules(RULES_DIR)


def with_refs(base: dict[str, Any], *refs: Any) -> dict[str, Any]:
    """The entry with the field of condition numbers set on its criteria, in order."""
    out = dict(base)
    out["criteria"] = [{**c, KEY: r} for c, r in zip(base["criteria"], refs, strict=True)]
    return out


def sets(tmp_path: Path) -> tuple[Path, Path]:
    a, b = tmp_path / "earlier", tmp_path / "later"
    a.mkdir()
    b.mkdir()
    return a, b


def compare(a: Path, b: Path, rules: RuleSet, **kwargs: Any) -> dict[str, Any]:
    return variance.build_compare(
        variance.read_runs(a, rules),
        variance.read_runs(b, rules),
        label_a="#04",
        label_b="#05",
        root_a=a.name,
        root_b=b.name,
        **kwargs,
    )


def product_of(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(p for p in report["products"] if p["product"] == name)


# ---------------------------------------------------------------------------
# the counts of the tables
# ---------------------------------------------------------------------------


def three_and_three(a: Path, b: Path) -> None:
    for run, quotes, commands in (
        (1, ("x", "y"), ("c1",)),
        (2, ("x",), ("c1",)),
        (3, ("x",), ("c2",)),
    ):
        write_run(
            a,
            run=run,
            entries=(
                entry(CVE_A, quotes=quotes, commands=commands),
                entry(CVE_B, quotes=("q",)),
            ),
        )
    for run in (1, 2, 3):
        write_run(
            b,
            run=run,
            entries=(
                entry(CVE_A, quotes=("x", "y"), commands=("c1",)),
                entry(CVE_B, quotes=("q",), codebase=run),
            ),
        )


def test_counts_of_the_cves_that_differ_are_given_for_each_set(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    three_and_three(a, b)
    report = compare(a, b, rules)
    nginx = product_of(report, "nginx")
    counts_a, counts_b = nginx["a"]["difference_counts"], nginx["b"]["difference_counts"]
    assert counts_a["conditions"] == {"same": 1, "different": 1, "not_comparable": 0}
    assert counts_a["commands"] == {"same": 1, "different": 1, "not_comparable": 0}
    assert counts_a["codebase_items"] == {"same": 2, "different": 0, "not_comparable": 0}
    assert counts_b["conditions"] == {"same": 2, "different": 0, "not_comparable": 0}
    assert counts_b["codebase_items"] == {"same": 1, "different": 1, "not_comparable": 0}
    assert nginx["versions_differ"] is False
    assert nginx["common_cves"] == [CVE_A, CVE_B]
    assert nginx["only_a_cves"] == [] and nginx["only_b_cves"] == []


def test_the_totals_of_a_run_add_up_the_cves(tmp_path: Path, rules: RuleSet) -> None:
    a, b = sets(tmp_path)
    three_and_three(a, b)
    nginx = product_of(compare(a, b, rules), "nginx")
    first = nginx["a"]["run_totals"]["1"]
    # run 1 of the earlier set: CVE_A has 2 quotes and 2 conditions, CVE_B has 1 of each
    assert first["conditions"] == 3 and first["quotes"] == 3
    assert first["commands"] == 2  # one command in each CVE
    assert first["codebase_items"] == 4 and first["runtime_items"] == 2
    assert first["needs_review"] == 0
    assert (
        first["verdict_not_applicable"],
        first["verdict_applicable"],
        first["verdict_needs_review"],
    ) == (2, 2, 2)
    assert nginx["b"]["run_totals"]["3"]["codebase_items"] == 2 + 3


def test_a_total_over_a_gap_is_absent_never_a_smaller_number(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    broken = entry(CVE_B)
    del broken["conditions"]
    write_run(a, entries=(entry(CVE_A), broken))
    write_run(b, entries=(entry(CVE_A), entry(CVE_B)))
    nginx = product_of(compare(a, b, rules), "nginx")
    totals = nginx["a"]["run_totals"]["1"]
    assert totals["conditions"] is None and totals["quotes"] is None
    assert totals["codebase_items"] == 4  # the figures that were read are still added
    assert nginx["b"]["run_totals"]["1"]["conditions"] == 2


def test_a_failed_run_has_status_and_no_totals_and_the_other_runs_still_compare(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, run=1, entries=(entry(CVE_A),))
    write_run(
        a, run=2, status="failed", stage="validate", reason="check 3: quote is not in the text"
    )
    write_run(b, run=1, entries=(entry(CVE_A),))
    nginx = product_of(compare(a, b, rules), "nginx")
    side = nginx["a"]
    assert side["summary"]["success"] == 1 and side["summary"]["failed"] == 1
    assert side["summary"]["failed_checks"] == {"3": 1}
    assert side["run_totals"]["2"]["status"] == "failed"
    assert side["run_totals"]["2"]["conditions"] is None
    assert side["run_totals"]["2"]["failed_checks"] == [3]
    assert side["difference_counts"]["conditions"]["not_comparable"] == 1  # only run 1 has a figure
    text = variance.render_compare_markdown(compare(a, b, rules))
    assert "検証 3: 1 回" in text


# ---------------------------------------------------------------------------
# a version that changed, a product on one side only, two versions in one set
# ---------------------------------------------------------------------------


def test_a_product_whose_version_changed_is_marked_and_its_cves_are_not_paired(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, "node", "20.15.1", 1, entries=(entry(CVE_A), entry(CVE_B)))
    write_run(b, "node", "22.5.1", 1, entries=(entry(CVE_C),))
    write_run(a, "nginx", "1.30.3", 1, entries=(entry(CVE_A),))
    write_run(b, "nginx", "1.30.3", 1, entries=(entry(CVE_A),))
    report = compare(a, b, rules)
    node = product_of(report, "node")
    assert node["versions_differ"] is True
    assert (node["version_a"], node["version_b"]) == ("20.15.1", "22.5.1")
    assert node["common_cves"] == []
    assert node["only_a_cves"] == [CVE_A, CVE_B] and node["only_b_cves"] == [CVE_C]
    assert product_of(report, "nginx")["versions_differ"] is False

    text = variance.render_compare_markdown(report)
    assert "| node | 20.15.1 | 22.5.1 | **版が違う** | 0 | 2 | 1 |" in text
    assert "| nginx | 1.30.3 | 1.30.3 | 同じ | 1 | 0 | 0 |" in text
    assert "## node (版が違う)" in text and "## nginx\n" in text
    assert "同じ CVE が両方に無いので、CVE ごとの並べは無い。" in text
    assert "同じ入力の前後の比べではない" in text


def test_the_note_about_versions_is_left_out_when_no_version_changed(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),))
    write_run(b, entries=(entry(CVE_A),))
    text = variance.render_compare_markdown(compare(a, b, rules))
    assert "版が違う" not in text
    assert "### nginx: 同じ CVE の並べ" in text


def test_a_cve_in_both_sets_is_paired_even_when_the_version_changed(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, "node", "20.15.1", 1, entries=(entry(CVE_A, codebase=1),))
    write_run(b, "node", "22.5.1", 1, entries=(entry(CVE_A, codebase=3),))
    text = variance.render_compare_markdown(compare(a, b, rules))
    assert "**版が違う**" in text
    assert (
        f"| {CVE_A} | check_items の codebase の数 | 回1=1 | 比べられぬ | 回1=3 | 比べられぬ |"
        in text
    )


def test_a_product_in_one_set_only_cannot_be_put_against_anything(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, "php", "8.3.12", 1, entries=(entry(CVE_A),))
    write_run(b, "nginx", "1.30.3", 1, entries=(entry(CVE_A),))
    report = compare(a, b, rules)
    php = product_of(report, "php")
    assert php["b"] is None and php["versions_differ"] is None
    text = variance.render_compare_markdown(report)
    assert "| php | 8.3.12 | 無し | 比べられぬ(片方に記録が無い) | 0 | 1 | 0 |" in text
    assert "#04 にだけ記録がある。並べられぬ。" in text
    assert "#05 にだけ記録がある。並べられぬ。" in text


def test_two_versions_of_one_product_in_one_set_are_refused(tmp_path: Path, rules: RuleSet) -> None:
    a, b = sets(tmp_path)
    write_run(a, "node", "20.15.1", 1, entries=(entry(CVE_A),))
    write_run(a, "node", "22.5.1", 1, entries=(entry(CVE_A),))
    write_run(b, "node", "22.5.1", 1, entries=(entry(CVE_A),))
    with pytest.raises(ValueError, match="node has 2 versions in the set A"):
        compare(a, b, rules)


# ---------------------------------------------------------------------------
# the field that names the conditions
# ---------------------------------------------------------------------------


def test_an_earlier_record_without_the_field_has_absent_figures_not_zeros(
    tmp_path: Path, rules: RuleSet
) -> None:
    write_run(tmp_path, entries=(entry(CVE_A),))
    (run,) = variance.read_runs(tmp_path, rules)
    (count,) = run.cves
    assert count.criteria_with_refs is None
    assert count.decisive_without_refs is None
    assert count.invalid_refs is None
    assert count.cited_conditions is None
    assert run.problems == ()
    assert variance.run_totals(run)["criteria_with_refs"] is None


def test_the_figures_of_the_condition_numbers_are_counted(tmp_path: Path, rules: RuleSet) -> None:
    base = entry(
        quotes=("one", "two"),
        verdicts=("not_applicable", "applicable", "applicable", "needs_review"),
    )
    write_run(
        tmp_path,
        entries=(with_refs(base, [1], [1, 2], [], []),),  # row 3 is a verdict that names nothing
    )
    (run,) = variance.read_runs(tmp_path, rules)
    (count,) = run.cves
    assert count.criteria_with_refs == 2
    assert count.decisive_without_refs == 1  # row 3: applicable without a number
    assert count.invalid_refs == 0
    assert count.cited_conditions == (1, 2)
    assert run.problems == ()


def test_a_number_that_names_no_condition_is_counted_as_invalid_and_not_as_cited(
    tmp_path: Path, rules: RuleSet
) -> None:
    base = entry(quotes=("one", "two"), verdicts=("applicable", "applicable", "needs_review"))
    write_run(tmp_path, entries=(with_refs(base, [3], [0, 2], [9]),))
    (run,) = variance.read_runs(tmp_path, rules)
    (count,) = run.cves
    assert count.invalid_refs == 3  # 3 and 0 and 9 (the conditions are 1 and 2)
    assert count.cited_conditions == (2,)
    assert count.criteria_with_refs == 1
    assert count.decisive_without_refs == 1  # row 1 names only a number that does not exist


def test_a_needs_review_row_may_name_nothing_and_is_not_counted_as_a_gap(
    tmp_path: Path, rules: RuleSet
) -> None:
    base = entry(verdicts=("needs_review",))
    write_run(tmp_path, entries=(with_refs(base, []),))
    (count,) = variance.read_runs(tmp_path, rules)[0].cves
    assert (count.criteria_with_refs, count.decisive_without_refs) == (0, 0)
    assert count.cited_conditions == ()


def test_a_field_of_the_wrong_type_counts_as_naming_nothing(tmp_path: Path, rules: RuleSet) -> None:
    base = entry(verdicts=("applicable", "applicable"))
    write_run(tmp_path, entries=(with_refs(base, "1", [1]),))
    (count,) = variance.read_runs(tmp_path, rules)[0].cves
    assert count.criteria_with_refs == 1
    assert count.decisive_without_refs == 1  # the text "1" is not a number
    assert count.cited_conditions == (1,)


def test_a_number_that_is_true_or_false_is_not_a_number(tmp_path: Path, rules: RuleSet) -> None:
    base = entry(verdicts=("applicable",))
    write_run(tmp_path, entries=(with_refs(base, [True]),))
    (count,) = variance.read_runs(tmp_path, rules)[0].cves
    assert count.cited_conditions == () and count.invalid_refs == 1
    assert count.decisive_without_refs == 1


def test_the_field_is_read_by_its_name_even_when_no_row_has_a_valid_list(
    tmp_path: Path, rules: RuleSet
) -> None:
    base = entry(verdicts=("applicable",))
    write_run(tmp_path, entries=(with_refs(base, "1"),))
    (count,) = variance.read_runs(tmp_path, rules)[0].cves
    assert count.decisive_without_refs == 1  # not "無し": the field is there, and it is wrong


def test_another_name_for_the_field_is_found_when_it_is_the_only_list_of_numbers(
    tmp_path: Path, rules: RuleSet
) -> None:
    base = entry(verdicts=("applicable", "needs_review"))
    base["criteria"] = [{**c, "based_on": [1], "note": "x"} for c in base["criteria"]]
    write_run(tmp_path, entries=(base,))
    (run,) = variance.read_runs(tmp_path, rules)
    assert run.cves[0].cited_conditions == (1,)


def test_two_fields_of_numbers_are_reported_and_not_guessed(tmp_path: Path, rules: RuleSet) -> None:
    base = entry(verdicts=("applicable",))
    base["criteria"] = [{**c, "based_on": [1], "also": [1]} for c in base["criteria"]]
    write_run(tmp_path, entries=(base,))
    (run,) = variance.read_runs(tmp_path, rules)
    assert run.cves[0].cited_conditions is None
    assert any("more than one field of numbers (also, based_on)" in p for p in run.problems)


def test_the_name_of_the_field_can_be_given(tmp_path: Path, rules: RuleSet) -> None:
    base = entry(verdicts=("applicable",))
    base["criteria"] = [{**c, "based_on": [1], "also": [1, 2]} for c in base["criteria"]]
    write_run(tmp_path, entries=(base,))
    (run,) = variance.read_runs(tmp_path, rules, "also")
    assert run.cves[0].cited_conditions == (1,) and run.cves[0].invalid_refs == 1


def test_a_condition_free_cve_makes_every_decisive_row_a_gap(
    tmp_path: Path, rules: RuleSet
) -> None:
    base = entry(quotes=(), verdicts=("applicable", "needs_review"))
    write_run(tmp_path, entries=(with_refs(base, [1], []),))
    (count,) = variance.read_runs(tmp_path, rules)[0].cves
    assert count.conditions == 0
    assert (count.criteria_with_refs, count.decisive_without_refs) == (0, 1)
    assert count.invalid_refs == 1


def test_an_earlier_and_a_later_record_are_put_side_by_side_with_absent_on_the_earlier(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A, verdicts=("applicable",)),))
    base = entry(CVE_A, quotes=("one", "two"), verdicts=("applicable", "needs_review"))
    write_run(b, run=1, entries=(with_refs(base, [1, 2], []),))
    write_run(b, run=2, entries=(with_refs(base, [1], []),))
    report = compare(a, b, rules)
    nginx = product_of(report, "nginx")
    assert nginx["a"]["run_totals"]["1"]["criteria_with_refs"] is None
    assert nginx["b"]["run_totals"]["1"]["criteria_with_refs"] == 1
    assert nginx["b"]["run_totals"]["1"]["decisive_without_refs"] == 0
    cited = nginx["b"]["cves"][CVE_A]["differences"]["cited_conditions"]
    assert cited["values"] == {"1": [1, 2], "2": [1]} and cited["same"] is False

    text = variance.render_compare_markdown(report)
    assert "番号で引かれた condition の集合" in text
    assert "| 条件の番号のある criteria の数 | 回1=無し | 回1=1 / 回2=1 |" in text
    assert "回1=1・2 / 回2=1" in text


def test_the_rows_of_the_condition_numbers_are_left_out_when_neither_set_has_them(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),))
    write_run(b, entries=(entry(CVE_A),))
    text = variance.render_compare_markdown(compare(a, b, rules))
    assert "条件の番号" not in text and "存在しない番号" not in text


def test_the_single_report_shows_the_numbers_only_for_a_record_that_has_them(
    tmp_path: Path, rules: RuleSet
) -> None:
    plain, numbered = tmp_path / "plain", tmp_path / "numbered"
    plain.mkdir()
    numbered.mkdir()
    write_run(plain, entries=(entry(CVE_A),))
    base = entry(CVE_A, verdicts=("applicable",))
    write_run(numbered, entries=(with_refs(base, [1]),))
    text_plain = variance.render_markdown(
        variance.build_report(variance.read_runs(plain, rules), root="p")
    )
    text_numbered = variance.render_markdown(
        variance.build_report(variance.read_runs(numbered, rules), root="n")
    )
    assert "条件の番号" not in text_plain
    assert "| 条件の番号のある criteria の数 | 比べられぬ | 回1=1 | 無し |" in text_numbered


# ---------------------------------------------------------------------------
# the command line
# ---------------------------------------------------------------------------


def run_main(*args: str) -> int:
    return variance.main(list(args))


def test_main_writes_the_two_forms_of_the_side_by_side_tables(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = sets(tmp_path)
    three_and_three(a, b)
    md, js = tmp_path / "out" / "cmp.md", tmp_path / "out" / "cmp.json"
    code = run_main(
        "--root",
        str(a),
        "--compare-root",
        str(b),
        "--label",
        "#04",
        "--compare-label",
        "#05",
        "--md-out",
        str(md),
        "--json-out",
        str(js),
    )
    assert code == 0
    document = json.loads(js.read_text(encoding="utf-8"))
    assert document["kind"] == "compare" and document["schema_version"] == 1
    assert document["labels"] == {"a": "#04", "b": "#05"}
    text = md.read_text(encoding="utf-8")
    assert text.startswith("# ぶれの並べ(#04 と #05)")
    assert capsys.readouterr().out == ""
    counts = document["products"][0]["a"]["difference_counts"]["conditions"]
    assert f"| conditions の数 | {counts['same']} | {counts['different']} |" in text


def test_main_names_the_sets_by_their_folders_and_prints_when_no_file_is_asked_for(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),))
    write_run(b, entries=(entry(CVE_A),))
    assert run_main("--root", str(a), "--compare-root", str(b)) == 0
    assert capsys.readouterr().out.startswith("# ぶれの並べ(earlier と later)")


def test_main_refuses_a_missing_second_folder_and_a_second_folder_without_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),))
    assert run_main("--root", str(a), "--compare-root", str(tmp_path / "nope")) == 2
    assert "not a folder" in capsys.readouterr().err
    assert run_main("--root", str(a), "--compare-root", str(b)) == 2
    assert "no run folder" in capsys.readouterr().err


def test_main_refuses_two_versions_of_a_product_in_one_set_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    a, b = sets(tmp_path)
    write_run(a, "node", "20.15.1", 1, entries=(entry(CVE_A),))
    write_run(a, "node", "22.5.1", 1, entries=(entry(CVE_A),))
    write_run(b, "node", "22.5.1", 1, entries=(entry(CVE_A),))
    out = tmp_path / "cmp.md"
    assert run_main("--root", str(a), "--compare-root", str(b), "--md-out", str(out)) == 2
    assert "node has 2 versions" in capsys.readouterr().err
    assert not out.exists()


def test_the_problems_of_each_set_are_listed_under_its_name(tmp_path: Path, rules: RuleSet) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),), with_record=False)
    write_run(b, entries=(entry(CVE_A),))
    text = variance.render_compare_markdown(compare(a, b, rules))
    section = text.split("## 読めなかった所・食い違い")[1]
    assert "- #04 `nginx-1.30.3-r1`:" in section
    assert "#05 `" not in section


def test_the_absent_mark_in_the_side_by_side_tables_is_the_one_the_docs_name(
    tmp_path: Path, rules: RuleSet
) -> None:
    a, b = sets(tmp_path)
    write_run(a, entries=(entry(CVE_A),), duration=None, wall=None)
    write_run(b, entries=(entry(CVE_A),))
    text = variance.render_compare_markdown(compare(a, b, rules))
    assert ABSENT in text
    assert f"| nginx | #04 | 1.30.3 | 1 | 1 | 0 | 0 | {ABSENT} | 0 | {ABSENT} | {ABSENT} |" in text
