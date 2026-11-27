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


def test_parts_and_continuations() -> None:
    body = "<!-- advisory-runbook:event_key=k -->\n<!-- advisory-runbook:parts=3 -->\n\ntext"
    assert read_marks(body).parts == 3
    assert read_marks("<!-- advisory-runbook:parts=1 -->").parts == 1
    c2 = read_marks(markers.continuation_mark("k", 2, 3) + "\n\npart")
    c3 = read_marks(markers.continuation_mark("k", 3, 3) + "\n\npart")
    merged = markers.merge([c2, c3])
    assert markers.has_all(merged, "k", 3)
    assert not markers.has_all(markers.merge([c2]), "k", 3)
    assert not markers.has_all(merged, "other", 3)


def test_strip_marks_removes_only_the_leading_block() -> None:
    body = (
        "<!-- advisory-runbook:event_key=k -->\n<!-- advisory-runbook:parts=2 -->\n\n"
        "text\n<!-- advisory-runbook:x=y -->\n"
    )
    assert markers.strip_marks(body) == "text\n<!-- advisory-runbook:x=y -->\n"
    assert markers.strip_marks("plain") == "plain"
