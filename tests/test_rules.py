"""The rule-file reader: the format is checked strictly, the 'verified' match is exact."""

from __future__ import annotations

from pathlib import Path

import pytest

from advisory_runbook.models import Product
from advisory_runbook.runbook.rules import (
    RulesError,
    RuleSet,
    load_rule_file,
    load_rules,
    normalize_command,
    parse_rule_file,
)

FIXTURES = Path(__file__).parent / "fixtures" / "rules_ok"
PATH = Path("rules/test.md")

PRODUCT_TEXT = """\
# test

Free text before the first section is ignored.

## commands

```sh
tool -v
tool --check <path>
```

## prepare.ja

準備です。

```sh
tool -v
```

## prepare.en

Preparation.

```sh
tool -v
```

## distro.ja

ディストリの分岐です。

## distro.en

The distribution step.

## sources

- `tool -v`: https://example.invalid/v
- `tool --check <path>`: https://example.invalid/check
"""

ACCESS_TEXT = """\
# access

## commands

```sh
ssh <user>@<host>
```

## prepare.ja

入り方。

## prepare.en

How to get in.

## sources

- `ssh <user>@<host>`: https://example.invalid/ssh
"""


def product(text: str = PRODUCT_TEXT) -> None:
    parse_rule_file(text, PATH, "product")


@pytest.fixture(scope="module")
def rules() -> RuleSet:
    return load_rules(FIXTURES)


# ---------------------------------------------------------------------------
# a good file
# ---------------------------------------------------------------------------


def test_good_product_file_is_read() -> None:
    f = parse_rule_file(PRODUCT_TEXT, PATH, "product")
    assert f.commands == ("tool -v", "tool --check <path>")
    assert f.prepare["ja"].startswith("準備です。")
    assert f.prepare["en"].endswith("```")
    assert f.distro["ja"] == "ディストリの分岐です。"
    assert f.distro["en"] == "The distribution step."
    assert f.sources == {
        "tool -v": "https://example.invalid/v",
        "tool --check <path>": "https://example.invalid/check",
    }


def test_good_access_file_has_no_distro() -> None:
    f = parse_rule_file(ACCESS_TEXT, PATH, "access")
    assert f.commands == ("ssh <user>@<host>",)
    assert f.distro == {}
    assert set(f.prepare) == {"ja", "en"}


def test_the_whole_fixture_set_loads(rules: RuleSet) -> None:
    assert set(rules.products) == set(Product)
    assert rules.access.commands == ("ssh <user>@<host>", "docker ps")


def test_the_real_rule_files_in_the_plugin_load_if_present() -> None:
    """Every real rule file that exists must follow the format (access.md always exists)."""
    real = Path(__file__).parent.parent / "plugin/skills/advisory-runbook/references"
    load_rule_file(real / "access.md", "access")
    for p in Product:
        path = real / f"{p.value}.md"
        if path.exists():
            load_rule_file(path, "product")


def test_headings_inside_code_blocks_are_not_sections() -> None:
    text = PRODUCT_TEXT.replace("準備です。\n", "準備です。\n\n```text\n## not a section\n```\n", 1)
    f = parse_rule_file(text, PATH, "product")
    assert "## not a section" in f.prepare["ja"]


def test_deeper_headings_inside_a_section_are_free() -> None:
    text = PRODUCT_TEXT.replace(
        "準備です。\n", "### 小見出し\n\n#### もっと小さい\n\n準備です。\n", 1
    )
    assert "### 小見出し" in parse_rule_file(text, PATH, "product").prepare["ja"]


def test_non_shell_blocks_may_show_anything() -> None:
    text = PRODUCT_TEXT.replace(
        "準備です。\n", "準備です。\n\n```nginx\nworker_processes 4;\n```\n", 1
    )
    parse_rule_file(text, PATH, "product")


# ---------------------------------------------------------------------------
# a broken file is refused
# ---------------------------------------------------------------------------


def broken(old: str, new: str, text: str = PRODUCT_TEXT) -> str:
    assert old in text
    return text.replace(old, new, 1)


@pytest.mark.parametrize(
    ("label", "text", "message"),
    [
        (
            "missing section",
            broken("## distro.en\n\nThe distribution step.\n\n", ""),
            "exactly",
        ),
        (
            "extra ## section",
            PRODUCT_TEXT + "\n## notes\n\nmore\n",
            "exactly",
        ),
        (
            "wrong order",
            broken("## prepare.ja", "## prepare.en", broken("## prepare.en", "## prepare.ja")),
            "exactly",
        ),
        (
            "section name differs in case",
            broken("## commands", "## Commands"),
            "exactly",
        ),
        (
            "two sh blocks in commands",
            broken("```\n\n## prepare.ja", "```\n\n```sh\ntool -x\n```\n\n## prepare.ja"),
            "exactly one",
        ),
        (
            "no block in commands",
            broken("```sh\ntool -v\ntool --check <path>\n```\n\n## prepare.ja", "\n## prepare.ja"),
            "exactly one",
        ),
        (
            "block is bash not sh",
            broken("```sh\ntool -v\ntool --check", "```bash\ntool -v\ntool --check"),
            "must be ```sh",
        ),
        (
            "blank line in commands",
            broken("tool -v\ntool --check", "tool -v\n\ntool --check"),
            "blank line",
        ),
        (
            "comment in commands",
            broken("tool -v\ntool --check", "# note\ntool -v\ntool --check"),
            "comment",
        ),
        (
            "duplicate command",
            broken("tool -v\ntool --check <path>", "tool -v\ntool  -v"),
            "twice",
        ),
        (
            "backslash continuation",
            broken("tool -v\ntool --check", "tool -v \\\ntool --check"),
            "one line",
        ),
        (
            "empty commands block",
            broken("tool -v\ntool --check <path>\n```\n\n## prepare.ja", "```\n\n## prepare.ja"),
            "empty",
        ),
        (
            "empty section",
            broken("The distribution step.\n", ""),
            "'## distro.en' is empty",
        ),
        (
            "sources lacks a command",
            broken("- `tool --check <path>`: https://example.invalid/check\n", ""),
            "no URL for",
        ),
        (
            "sources has an extra command",
            PRODUCT_TEXT + "- `tool --other`: https://example.invalid/o\n",
            "not in '## commands'",
        ),
        (
            "sources names a command twice",
            PRODUCT_TEXT + "- `tool -v`: https://example.invalid/v2\n",
            "twice",
        ),
        (
            "sources line without a URL",
            broken("https://example.invalid/v\n", "see the docs\n"),
            "not '- `<command>`: <URL>'",
        ),
        (
            "sources line with a non-http URL",
            broken("https://example.invalid/v\n", "ftp://example.invalid/v\n"),
            "not '- `<command>`: <URL>'",
        ),
        (
            "prepare shows a command that is not listed",
            broken(
                "準備です。\n\n```sh\ntool -v\n```", "準備です。\n\n```sh\ntool -v\ntool -x\n```"
            ),
            "not in '## commands'",
        ),
        (
            "distro shows a command that is not listed",
            broken(
                "ディストリの分岐です。\n", "ディストリの分岐です。\n\n```sh\nrpm -q tool\n```\n"
            ),
            "not in '## commands'",
        ),
        (
            "a command that only starts like a listed one is not listed",
            broken(
                "準備です。\n\n```sh\ntool -v\n```", "準備です。\n\n```sh\ntool -v --extra\n```"
            ),
            "not in '## commands'",
        ),
        (
            "block without a language is a shell block",
            broken("準備です。\n", "準備です。\n\n```\ntool -x\n```\n"),
            "not in '## commands'",
        ),
        (
            "a command in an indented block is still checked",
            broken("準備です。\n", "準備です。\n\n    ```sh\n    tool -x\n    ```\n"),
            "not in '## commands'",
        ),
        (
            "japanese and english show different commands",
            broken(
                "Preparation.\n\n```sh\ntool -v\n```",
                "Preparation.\n\n```sh\ntool -v\ntool --check <path>\n```",
            ),
            "different commands",
        ),
        (
            "code block never closed",
            PRODUCT_TEXT + "\n```sh\ntool -v\n",
            "never closed",
        ),
    ],
)
def test_broken_product_file_is_refused(label: str, text: str, message: str) -> None:
    with pytest.raises(RulesError, match=message) as info:
        product(text)
    assert str(PATH) in str(info.value), label


def test_access_file_with_a_distro_section_is_refused() -> None:
    text = ACCESS_TEXT.replace("## sources", "## distro.ja\n\nx\n\n## distro.en\n\ny\n\n## sources")
    with pytest.raises(RulesError, match="exactly"):
        parse_rule_file(text, PATH, "access")


def test_product_file_read_as_access_is_refused() -> None:
    with pytest.raises(RulesError, match="exactly"):
        parse_rule_file(PRODUCT_TEXT, PATH, "access")


def test_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RulesError, match="cannot be read"):
        load_rule_file(tmp_path / "nope.md", "product")


def test_missing_product_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "access.md").write_text(ACCESS_TEXT, encoding="utf-8")
    (tmp_path / "nginx.md").write_text(PRODUCT_TEXT, encoding="utf-8")
    load_rules(tmp_path, [Product.NGINX])
    with pytest.raises(RulesError, match=r"apache\.md"):
        load_rules(tmp_path, [Product.NGINX, Product.APACHE])


def test_missing_access_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "nginx.md").write_text(PRODUCT_TEXT, encoding="utf-8")
    with pytest.raises(RulesError, match=r"access\.md"):
        load_rules(tmp_path, [Product.NGINX])


# ---------------------------------------------------------------------------
# the mark: exact match only
# ---------------------------------------------------------------------------


def test_known_commands_are_the_product_file_united_with_access(rules: RuleSet) -> None:
    assert rules.known_commands(Product.NGINX) == {
        "nginx -v",
        "nginx --check <path>",
        "ssh <user>@<host>",
        "docker ps",
    }
    assert "nginx -v" not in rules.known_commands(Product.APACHE)


def test_a_listed_command_is_verified(rules: RuleSet) -> None:
    assert rules.is_verified(Product.NGINX, "nginx -v")
    assert rules.is_verified(Product.NGINX, "docker ps")  # from access.md


def test_extra_and_repeated_whitespace_does_not_matter(rules: RuleSet) -> None:
    assert rules.is_verified(Product.NGINX, "  nginx   -v  ")
    assert rules.is_verified(Product.NGINX, "nginx\t-v")
    assert normalize_command("a \t b") == "a b"


@pytest.mark.parametrize(
    "command",
    [
        "nginx -v --extra",  # starts like a listed command
        "nginx",  # a prefix of a listed command
        "nginx -V",  # case differs
        "nginx -v; rm x",  # a listed command with something after it
        "nginx --check /etc/nginx/nginx.conf",  # the placeholder was filled in
        "apache -v",  # a command of another product
        "",
    ],
)
def test_anything_but_an_exact_match_is_not_verified(rules: RuleSet, command: str) -> None:
    assert not rules.is_verified(Product.NGINX, command)


def test_unverified_keeps_the_order_and_the_original_text(rules: RuleSet) -> None:
    given = ["nginx -v", "nginx -T", "docker ps", " cat  /etc/x "]
    assert rules.unverified(Product.NGINX, given) == ("nginx -T", " cat  /etc/x ")
