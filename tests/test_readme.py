"""The two READMEs: English (``README.md``) and Japanese (``README.ja.md``) say the same thing.

The English one is the main file. These tests check what can be checked by machine: the shape is
the same (headings, tables, code blocks, link targets), every link points at something that is
there, the fixed disclaimer is the one in the code and in the specification, and the facts that
are also written in code or workflows (the pinned Claude Code version, the allowed built-in
plugins, the default schedule) match them. Nothing here touches the network.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from advisory_runbook.runbook.claude import BUILTIN_PLUGINS, FORBIDDEN_ENV_NAMES
from advisory_runbook.runbook.header import DISCLAIMER_EN, DISCLAIMER_JA
from advisory_runbook.scheduled import CLOUD_ROUTES, LOGIN_SECRETS

ROOT = Path(__file__).resolve().parent.parent
EN_PATH = ROOT / "README.md"
JA_PATH = ROOT / "README.ja.md"
EN = EN_PATH.read_text(encoding="utf-8")
JA = JA_PATH.read_text(encoding="utf-8")
BOTH = pytest.mark.parametrize("name,text", [("README.md", EN), ("README.ja.md", JA)])

#: Words that belong to the people who build this repository, not to its readers. They are written
#: in pieces (and two single characters as escapes) so that this file does not itself contain them:
#: a scan of the history for these words would otherwise find the list.
_INTERNAL_WORD_PIECES: tuple[tuple[str, ...], ...] = (
    ("\u8db3", "\u8efd"),
    ("\u8ecd", "\u5e2b"),
    ("\u5bb6", "\u8001"),
    ("\u6bbf",),
    ("\u5c06", "\u8ecd"),
    ("cmd", "_[0-9]"),
    ("\u4f3a",),
    ("sub", "task"),
    ("sho", "gun"),
    ("ashi", "garu"),
    ("gun", "shi"),
    ("ka", "ro"),
)
INTERNAL_WORDS = re.compile(
    "|".join("".join(pieces) for pieces in _INTERNAL_WORD_PIECES), re.IGNORECASE
)

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_HEADING = re.compile(r"^(#{1,6}) +(.+?)\s*$")
_FENCE = re.compile(r"^```")
_TABLE_ROW = re.compile(r"^\|")


def _outside_fences(text: str) -> list[str]:
    lines: list[str] = []
    inside = False
    for line in text.splitlines():
        if _FENCE.match(line):
            inside = not inside
            continue
        if not inside:
            lines.append(line)
    return lines


def _headings(text: str) -> list[tuple[int, str]]:
    found = []
    for line in _outside_fences(text):
        match = _HEADING.match(line)
        if match:
            found.append((len(match.group(1)), match.group(2)))
    return found


def _fenced_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if _FENCE.match(line):
            if current is None:
                current = []
            else:
                blocks.append("\n".join(current))
                current = None
        elif current is not None:
            current.append(line)
    assert current is None, "a code block is not closed"
    return blocks


def _tables(text: str) -> list[list[str]]:
    tables: list[list[str]] = []
    current: list[str] = []
    for line in _outside_fences(text):
        if _TABLE_ROW.match(line):
            current.append(line)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def _targets(text: str) -> list[str]:
    return _LINK.findall("\n".join(_outside_fences(text)))


def _code_spans(text: str) -> list[str]:
    """The inline code of ``text``, with what is written in ``<...>`` (a place to fill in) blanked.

    The words inside ``<...>`` are the one thing in inline code that is translated.
    """
    spans = re.findall(r"`[^`\n]+`", text)
    return [re.sub(r"<[^>]*>", "<>", span) for span in spans]


def _file_of(target: str) -> str:
    return target.split("#", 1)[0]


def _other_readme_normalised(target: str) -> str:
    return "README-other" if _file_of(target) in {"README.md", "README.ja.md"} else target


# ---- the two files say the same ----


def test_the_english_readme_is_the_main_file_and_the_japanese_one_is_next_to_it() -> None:
    assert EN_PATH.is_file()
    assert JA_PATH.is_file()


def test_each_readme_links_to_the_other_near_the_top() -> None:
    assert "[日本語](README.ja.md)" in "\n".join(EN.splitlines()[:5])
    assert "[English](README.md)" in "\n".join(JA.splitlines()[:5])


def test_the_headings_come_in_the_same_order_and_number() -> None:
    en = _headings(EN)
    ja = _headings(JA)
    assert [level for level, _ in en] == [level for level, _ in ja]
    assert len(en) == len(ja)
    # one top-level heading each, and it is the name of the tool
    assert [title for level, title in en if level == 1] == ["advisory-runbook"]
    assert [title for level, title in ja if level == 1] == ["advisory-runbook"]


def test_the_links_point_at_the_same_files_in_the_same_order() -> None:
    en = [_other_readme_normalised(t) for t in _targets(EN)]
    ja = [_other_readme_normalised(t) for t in _targets(JA)]
    assert en == ja
    assert len(en) > 20  # the documents table alone has more than ten


def test_the_code_blocks_are_the_same() -> None:
    assert _fenced_blocks(EN) == _fenced_blocks(JA)


def test_the_tables_have_the_same_shape() -> None:
    en = _tables(EN)
    ja = _tables(JA)
    assert [len(t) for t in en] == [len(t) for t in ja]
    assert [t[0].count("|") for t in en] == [t[0].count("|") for t in ja]
    # the inline code of a table (commands, names, file names) is not translated
    assert [_code_spans("\n".join(t)) for t in en] == [_code_spans("\n".join(t)) for t in ja]


def test_the_inline_code_of_the_prose_matches_apart_from_order_and_translated_examples() -> None:
    # word order differs between the languages, so the same spans are compared as a bag; the
    # examples of a mention and a number (``@name``, ``#number``) are written in each language
    def spans(text: str) -> list[str]:
        found = _code_spans("\n".join(_outside_fences(text)))
        return sorted(span for span in found if not re.match(r"`[@#]", span))

    assert spans(EN) == spans(JA)


# ---- every link is alive ----


@BOTH
def test_every_relative_link_points_at_a_file_that_exists(name: str, text: str) -> None:
    missing = []
    for target in _targets(text):
        assert not re.match(r"[a-z]+:", target), f"{name}: an outside link {target}"
        path = _file_of(target)
        if path and not (ROOT / path).exists():
            missing.append(target)
    assert missing == []


@BOTH
def test_every_file_named_in_inline_code_exists(name: str, text: str) -> None:
    named = {
        match
        for match in re.findall(r"`([^`\n]+)`", "\n".join(_outside_fences(text)))
        if re.match(r"(docs|tools|src|tests|\.github)/[\w./-]+$", match)
    }
    assert named, name
    assert sorted(path for path in named if not (ROOT / path).exists()) == []


@BOTH
def test_every_document_under_docs_that_exists_is_listed(name: str, text: str) -> None:
    listed = {_file_of(t) for t in _targets(text)}
    # these are the documents a reader is pointed at; a new one has to be added on purpose
    for path in sorted((ROOT / "docs").glob("*.md")):
        if path.name in {"plugin-layout.md", "runbook-output.md", "runbook-wiring.md"}:
            continue  # parts of how the code is built, not for people who run it
        assert f"docs/{path.name}" in listed, f"{name}: {path.name} is not listed"


# ---- the fixed wording ----


def test_the_japanese_readme_has_the_disclaimer_of_the_specification_word_for_word() -> None:
    spec = (ROOT / "docs" / "spec.md").read_text(encoding="utf-8")
    assert DISCLAIMER_JA in spec
    assert f"> {DISCLAIMER_JA}" in JA.splitlines()


def test_the_english_readme_has_the_english_disclaimer_of_the_code_word_for_word() -> None:
    assert f"> {DISCLAIMER_EN}" in EN.splitlines()
    runbook_markdown = (ROOT / "docs" / "runbook-markdown.md").read_text(encoding="utf-8")
    assert "DISCLAIMER_EN" in runbook_markdown


def test_the_disclaimer_comes_before_the_first_section() -> None:
    for text in (EN, JA):
        lines = text.splitlines()
        first_section = next(i for i, line in enumerate(lines) if line.startswith("## "))
        quoted = [i for i, line in enumerate(lines) if line.startswith("> ")]
        assert quoted == [min(quoted)]
        assert quoted[0] < first_section


def test_the_english_readme_ends_by_saying_the_english_wording_is_this_projects_translation() -> (
    None
):
    last = [line for line in EN.splitlines() if line.strip()][-1]
    assert "translation made by this project" in last
    assert "Japanese" in last
    last_ja = [line for line in JA.splitlines() if line.strip()][-1]
    assert "訳" in last_ja


def test_the_license_and_the_security_policy_are_linked() -> None:
    for text in (EN, JA):
        targets = _targets(text)
        assert "LICENSE" in targets
        assert "SECURITY.md" in targets
    assert (ROOT / "LICENSE").is_file()
    assert (ROOT / "SECURITY.md").is_file()


def test_the_visibility_note_gives_the_reason_for_a_private_repository() -> None:
    en = EN.split("## Notes for users (visibility)")[1].split("\n## ")[0]
    assert "private" in en.lower()
    assert "products" in en
    assert "vulnerabilities" in en
    ja = JA.split("## 利用者への注意(公開範囲)")[1].split("\n## ")[0]
    assert "非公開" in ja
    assert "製品" in ja
    assert "脆弱性" in ja
    # the promise of a reason "to be added later" is gone
    assert "#04" not in JA
    assert "#04" not in EN


def _section(text: str, heading: str) -> str:
    found = re.search(rf"^### {re.escape(heading)}\n(.*?)(?=^#{{1,3}} )", text, re.M | re.S)
    assert found is not None, heading
    return found.group(1)


def test_the_section_on_passing_cloud_variables_is_written_in_both_languages() -> None:
    en = _section(EN, "Using Bedrock, Vertex or Foundry")
    ja = _section(JA, "Bedrock・Vertex・Foundry を使う")
    for text in (en, ja):
        assert "--pass-env" in text
        assert "AWS_REGION" in text  # a name the official page gives for the region
        assert "CLOUD_ML_REGION" in text and "ANTHROPIC_VERTEX_PROJECT_ID" in text
        assert "https://code.claude.com/docs/en/amazon-bedrock" in text
        assert "https://code.claude.com/docs/en/google-vertex-ai" in text
        assert "DISABLE_UPDATES" in text  # a name that cannot be passed
    assert "(to be added)" not in EN and "(足す)" not in JA
    # the old sentence that said there was no way yet is gone
    assert "no way yet" not in EN and "まだ口がありません" not in JA


def test_the_readme_names_the_cloud_variables_that_the_code_counts_as_a_way_to_log_in() -> None:
    en = _section(EN, "Using Bedrock, Vertex or Foundry")
    ja = _section(JA, "Bedrock・Vertex・Foundry を使う")
    for name in (*CLOUD_ROUTES, *LOGIN_SECRETS):
        assert f"`{name}`" in en, name
        assert f"`{name}`" in ja, name


def test_a_name_the_readme_says_cannot_be_passed_is_refused_by_the_code() -> None:
    assert "DISABLE_UPDATES" in FORBIDDEN_ENV_NAMES


# ---- no internal words, no secrets, no judgment of urgency ----


@BOTH
def test_no_internal_words(name: str, text: str) -> None:
    assert INTERNAL_WORDS.findall(text) == [], name


@BOTH
def test_no_absolute_path_and_no_secret_shape(name: str, text: str) -> None:
    assert re.findall("/ho" + "me/|/Us" + r"ers/|C:\\", text) == [], name
    secret_shapes = [
        "sk" + "-ant",
        "ghp" + "_",
        "github_pat" + "_",
        "Bearer" + r" [A-Za-z0-9]{8}",
        "xox" + "b-",
    ]
    for shape in secret_shapes:
        assert re.findall(shape, text) == [], (name, shape)


@BOTH
def test_nothing_says_how_urgent_a_release_is(name: str, text: str) -> None:
    # the README may say that the tool does not rate urgency; it must not rate any
    patterns = [
        r"\b(critical|high|medium|low)[- ]?(severity|priority|urgency)\b",
        r"\bpatch (immediately|now|first)\b",
        r"\bmust be (fixed|patched|updated) (now|immediately|today)\b",
        r"緊急(度)?(は|が)?(高|低|最優先)",
        r"(至急|直ちに|ただちに)(対応|更新|適用)",
        r"優先度(は|が)(高|低|最)",
    ]
    for pattern in patterns:
        assert re.findall(pattern, text, re.IGNORECASE) == [], (name, pattern)


@BOTH
def test_no_count_of_tests_and_no_dates_of_checks_are_claimed(name: str, text: str) -> None:
    assert re.findall(r"\b\d+ (tests|passed)\b|\d+ 件の試験", text) == [], name


# ---- what is also written in the code and the workflows ----


@BOTH
def test_the_pinned_claude_code_version_is_the_one_in_both_workflows(name: str, text: str) -> None:
    versions = set()
    for path in (".github/workflows/scheduled.yml", ".github/workflows/manual.yml"):
        match = re.search(r'CLAUDE_CODE_VERSION: "([0-9.]+)"', (ROOT / path).read_text("utf-8"))
        assert match, path
        versions.add(match.group(1))
    assert len(versions) == 1
    (version,) = versions
    assert f"`{version}`" in text, name
    assert f"Claude Code {version}" in text or f"Claude Code {version} " in text, name


@BOTH
def test_the_allowed_built_in_plugins_are_the_ones_in_the_code(name: str, text: str) -> None:
    named = set(re.findall(r"`(cc-plugin-[a-z-]+)`", text))
    assert named == set(BUILTIN_PLUGINS), name


@BOTH
def test_the_default_schedule_is_the_one_in_the_workflow(name: str, text: str) -> None:
    workflow = (ROOT / ".github/workflows/scheduled.yml").read_text(encoding="utf-8")
    match = re.search(r'- cron: "([^"]+)"', workflow)
    assert match
    assert f"`{match.group(1)}`" in text, name


@BOTH
def test_the_secrets_and_variables_named_are_the_ones_the_scheduled_workflow_reads(
    name: str, text: str
) -> None:
    workflow = (ROOT / ".github/workflows/scheduled.yml").read_text(encoding="utf-8")
    in_workflow = set(re.findall(r"\$\{\{ (?:secrets|vars)\.([A-Z_]+) \}\}", workflow))
    in_workflow.discard("GITHUB_TOKEN")
    table = "\n".join(next(t for t in _tables(text) if "CLAUDE_CODE_OAUTH_TOKEN" in "\n".join(t)))
    in_readme = set(re.findall(r"^\| `([A-Z_]+)` \|", table, re.M))
    assert in_readme == in_workflow, name


@BOTH
def test_the_commands_shown_for_the_two_workflows_are_commands_of_the_package(
    name: str, text: str
) -> None:
    from advisory_runbook import cli

    source = Path(cli.__file__).read_text(encoding="utf-8")
    for command in re.findall(r"python -m advisory_runbook ([a-z-]+)", text):
        assert f'"{command}"' in source, (name, command)


@BOTH
def test_the_history_scan_command_names_options_the_tool_has(name: str, text: str) -> None:
    source = (ROOT / "tools" / "history_scan.py").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if "tools.history_scan" in line)
    for option in re.findall(r"--[a-z-]+", line):
        assert f'"{option}"' in source, (name, option)
    for option in re.findall(r"\s(-o)\s", line):
        assert f'"{option}"' in source, (name, option)


def test_the_workflow_files_named_in_the_readme_exist() -> None:
    for text in (EN, JA):
        for path in re.findall(r"`(\.github/workflows/[\w.-]+)`", text):
            assert (ROOT / path).is_file(), path
