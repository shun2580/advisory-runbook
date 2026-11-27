"""The marks that tie an issue to its event and its advisory."""

from __future__ import annotations

from advisory_runbook.issues import markers
from advisory_runbook.issues.markers import Marks, encode, read_marks


def test_a_mark_is_an_html_comment_on_one_line() -> None:
    assert markers.event_key_mark("nginx:release:1.30.3") == (
        "<!-- advisory-runbook:event_key=nginx:release:1.30.3 -->"
    )
    assert markers.advisory_mark("php", "GHSA-aaaa-bbbb-cccc") == (
        "<!-- advisory-runbook:advisory=php:GHSA-aaaa-bbbb-cccc -->"
    )


def test_nothing_in_a_value_can_end_the_comment_or_start_another_line() -> None:
    nasty = "a --> b\n<!-- x -->\r\n--- é"
    mark = markers.mark("advisory", nasty)
    assert "\n" not in mark and "\r" not in mark
    assert mark.count("-->") == 1 and mark.endswith(" -->")
    assert "--" not in mark[len("<!-- ") : -len(" -->")]
    assert encode(nasty) == encode(nasty)
    assert encode("a") != encode("b")


def test_distinct_values_stay_distinct_after_encoding() -> None:
    values = ["a-b", "a--b", "a---b", "a%2Db", "a b", "a%20b", "é", "%C3%A9"]
    assert len({encode(v) for v in values}) == len(values)


def test_marks_are_read_from_the_leading_block_only() -> None:
    body = (
        "<!-- advisory-runbook:event_key=nginx:release:1.2.4 -->\n"
        "<!-- advisory-runbook:advisory=nginx:CVE-1 -->\n"
        "<!-- advisory-runbook:advisory=nginx:CVE-2 -->\n"
        "\n"
        "text\n"
        "<!-- advisory-runbook:event_key=nginx:release:9.9.9 -->\n"
    )
    marks = read_marks(body)
    assert marks.event_key == "nginx:release:1.2.4"
    assert marks.advisories == frozenset({"nginx:CVE-1", "nginx:CVE-2"})


def test_a_text_without_marks_has_none() -> None:
    assert read_marks("hello") == Marks()
    assert read_marks("") == Marks()
    assert read_marks("\n<!-- advisory-runbook:event_key=x -->") == Marks()


def test_a_crlf_body_is_read_too() -> None:
    marks = read_marks("<!-- advisory-runbook:event_key=k -->\r\n\r\ntext")
    assert marks.event_key == "k"


def test_every_part_of_a_cut_text_carries_its_mark() -> None:
    body = read_marks(
        "<!-- advisory-runbook:event_key=k -->\n" + markers.part_mark("k", 1, 3) + "\n\ntext"
    )
    c2 = read_marks(markers.part_mark("k", 2, 3) + "\n\npart")
    c3 = read_marks(markers.part_mark("k", 3, 3) + "\n\npart")
    want = markers.encode("k")
    assert markers.part_state(want, [body]) == (3, frozenset({1}))
    assert markers.part_state(want, [body, c2]) == (3, frozenset({1, 2}))
    assert markers.part_state(want, [body, c2, c3]) == (3, frozenset({1, 2, 3}))
    assert markers.part_state(want, [read_marks("plain")]) is None  # a text that was not cut
    assert markers.part_state(markers.encode("other"), [body, c2, c3]) is None


def test_a_part_mark_of_another_text_is_not_counted() -> None:
    mine = read_marks(markers.part_mark("a", 1, 2) + "\n")
    other = read_marks(markers.part_mark("b", 2, 2) + "\n")
    assert markers.part_state(markers.encode("a"), [mine, other]) == (2, frozenset({1}))


def test_when_marks_disagree_on_the_total_the_larger_total_counts() -> None:
    a = read_marks(markers.part_mark("k", 1, 2) + "\n")
    b = read_marks(markers.part_mark("k", 2, 3) + "\n")
    assert markers.part_state(markers.encode("k"), [a, b]) == (3, frozenset({2}))


def test_a_value_with_a_colon_and_a_slash_still_reads_back() -> None:
    value = "nginx:update:CVE-1:abc/def"
    marks = read_marks(markers.part_mark(value, 2, 4) + "\n")
    assert markers.part_state(markers.encode(value), [marks]) == (4, frozenset({2}))


def test_a_malformed_part_mark_is_ignored() -> None:
    for raw in ("k:0/3", "k:4/3", "k:x/3", "k"):
        text = f"<!-- advisory-runbook:part={raw} -->\n"
        assert read_marks(text).parts == frozenset()


def test_strip_marks_removes_only_the_leading_block() -> None:
    body = (
        "<!-- advisory-runbook:event_key=k -->\n<!-- advisory-runbook:part=k:1/2 -->\n\n"
        "text\n<!-- advisory-runbook:x=y -->\n"
    )
    assert markers.strip_marks(body) == "text\n<!-- advisory-runbook:x=y -->\n"
    assert markers.strip_marks("plain") == "plain"
