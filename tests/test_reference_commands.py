"""The real rule files: every verified command has the shape the rules ask for.

``test_rules.py`` checks the *format* of a rule file with fixtures. This file reads the real
files in ``plugin/skills/advisory-runbook/references`` and shows, command by command, that

* a command is a single read-only command (no pipe, redirection, ``;``, ``&&``, substitution);
* its first word is one of the few programs the rules use, and ``cat`` reads only ``/proc``;
* its source is an official page (a short list of hosts), never a blog or a Q&A site;
* the ``grep`` commands are written one way (flags together in a fixed order, a plain word
  unquoted, anything else in single quotes, ``--`` before a pattern that starts with ``-``);
* every command that was added for the facts a criterion needs is shown in both languages;
* commands that could not be confirmed as read-only or documented are not listed.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from urllib.parse import urlparse

import pytest

from advisory_runbook.models import Product
from advisory_runbook.runbook.rules import RuleFile, RuleSet, load_rules, normalize_command

REAL = Path(__file__).resolve().parent.parent / "plugin/skills/advisory-runbook/references"

#: Hosts a product file may cite: the products' own sites and the Linux man-pages project.
OFFICIAL_HOSTS = frozenset(
    {"www.php.net", "nodejs.org", "httpd.apache.org", "nginx.org", "man7.org"}
)

#: The programs the product files use. ``cat`` is limited to ``/proc`` below.
PROGRAMS = frozenset({"nginx", "apachectl", "php", "node", "grep", "cat", "printenv"})

#: Placeholders a command may keep (the model must copy them as they are).
PLACEHOLDERS = ("<pid>", "<path>")

#: The order of the letters inside one combined ``grep`` flag.
FLAG_ORDER = "RrniEz"

#: Commands added to read the facts a criterion needs, per product.
ADDED: dict[Product, tuple[str, ...]] = {
    Product.PHP: (
        "cat -v /proc/<pid>/cmdline",
        "grep -RniE '^\\[|include|catch_workers_output' <path>",
    ),
    Product.NODE: (
        "node -p process.platform",
        "cat -v /proc/<pid>/cmdline",
        "grep -z '^NODE_OPTIONS=' /proc/<pid>/environ",
        "printenv NODE_OPTIONS",
    ),
    Product.APACHE: (
        "grep -Rni Include <path>",
        "grep -RniE '</?(Directory|Location|Files|VirtualHost)|Require|Alias|Protocols' <path>",
    ),
}

#: Commands looked at and left out (not documented, or not shown to be read-only). Their names
#: must never appear in a ``## commands`` block.
NOT_ADOPTED = ("php-fpm", "DUMP_INCLUDES", "DUMP_CONFIG", "DUMP_VHOSTS", "DUMP_MODULES")

_PLAIN_WORD = re.compile(r"[A-Za-z0-9_./-]+")


@pytest.fixture(scope="module")
def rules() -> RuleSet:
    return load_rules(REAL)


def _blank(command: str) -> str:
    for placeholder in PLACEHOLDERS:
        command = command.replace(placeholder, "PLACEHOLDER")
    return command


def _all_commands(rules: RuleSet) -> list[tuple[Product, str]]:
    return [(p, c) for p in Product for c in rules.products[p].commands]


def _grep_commands(rules: RuleSet) -> list[tuple[Product, str]]:
    return [(p, c) for p, c in _all_commands(rules) if c.split()[0] == "grep"]


# ---------------------------------------------------------------------------
# the added commands are listed, exact, and cite an official page
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("product", "command"),
    [(p, c) for p, commands in ADDED.items() for c in commands],
    ids=lambda v: v.value if isinstance(v, Product) else v[:40],
)
def test_an_added_command_is_listed_and_verified(
    rules: RuleSet, product: Product, command: str
) -> None:
    assert command in rules.products[product].commands
    assert rules.is_verified(product, command)
    # only the exact text matches: something added after it is not the listed command, and a
    # placeholder is part of the command (a filled-in value is not the listed command)
    assert not rules.is_verified(product, command + " --extra")
    filled = command.replace("<path>", "/etc/x").replace("<pid>", "1")
    if filled != command:
        assert not rules.is_verified(product, filled)


@pytest.mark.parametrize("product", list(Product))
def test_every_source_is_an_official_https_page(rules: RuleSet, product: Product) -> None:
    for command, url in rules.products[product].sources.items():
        parsed = urlparse(url)
        assert parsed.scheme == "https", command
        assert parsed.hostname in OFFICIAL_HOSTS, f"{command}: {url}"
        assert "<" not in url, command


@pytest.mark.parametrize(
    ("product", "command"),
    [(p, c) for p, commands in ADDED.items() for c in commands],
    ids=lambda v: v.value if isinstance(v, Product) else v[:40],
)
def test_an_added_command_is_shown_in_both_languages(
    rules: RuleSet, product: Product, command: str
) -> None:
    file: RuleFile = rules.products[product]
    for lang in ("ja", "en"):
        shown = [normalize_command(line) for line in file.prepare[lang].splitlines()]
        assert command in shown, f"{product.value} prepare.{lang} does not show {command!r}"


# ---------------------------------------------------------------------------
# one simple, read-only command
# ---------------------------------------------------------------------------


def test_every_command_is_one_simple_command(rules: RuleSet) -> None:
    for product, command in _all_commands(rules):
        lexer = shlex.shlex(_blank(command), posix=True, punctuation_chars=True)
        lexer.whitespace_split = False
        tokens = list(lexer)
        # An unquoted ``|``, ``;``, ``&``, ``<``, ``>``, ``(`` or ``)`` comes out as its own token;
        # the same characters inside quotes stay inside the quoted word.
        operators = [t for t in tokens if t and all(ch in "|;&<>()" for ch in t)]
        assert not operators, f"{product.value}: {command!r} has an unquoted {operators[0]!r}"
        assert "`" not in command and "$(" not in command, command
        assert "\n" not in command and "\\\n" not in command, command


def test_every_command_starts_with_a_program_the_rules_know(rules: RuleSet) -> None:
    for product, command in _all_commands(rules):
        assert command.split()[0] in PROGRAMS, f"{product.value}: {command!r}"
        assert "sudo" not in command.split(), command


def test_cat_only_reads_a_proc_file_with_dash_v(rules: RuleSet) -> None:
    cats = [(p, c) for p, c in _all_commands(rules) if c.split()[0] == "cat"]
    assert cats
    for product, command in cats:
        words = command.split()
        assert words[1] == "-v", f"{product.value}: {command!r}"
        assert len(words) == 3 and re.fullmatch(r"/proc/<pid>/[a-z]+", words[2]), command


def test_a_command_that_is_not_confirmed_is_not_listed(rules: RuleSet) -> None:
    for product, command in _all_commands(rules):
        for name in NOT_ADOPTED:
            assert name not in command, f"{product.value}: {command!r} contains {name!r}"


@pytest.mark.parametrize(
    ("file", "must_name"),
    [("php.md", "php-fpm -tt"), ("apache.md", "DUMP_INCLUDES"), ("apache.md", "DUMP_CONFIG")],
)
def test_a_command_left_out_is_named_with_its_reason(file: str, must_name: str) -> None:
    """The file says that the command was looked at, so nobody adds it again unchecked."""
    text = (REAL / file).read_text(encoding="utf-8")
    assert must_name in text
    head = text.split("\n## commands", 1)[0]
    assert must_name in head, "the note belongs before '## commands' (it is not printed)"
    assert "採らなかった物" in head


# ---------------------------------------------------------------------------
# one way to write a command (the decision on how the basic checks are written)
# ---------------------------------------------------------------------------


def test_the_uppercase_dash_v_is_the_basic_version_and_build_check(rules: RuleSet) -> None:
    assert "nginx -V" in rules.products[Product.NGINX].commands
    assert "apachectl -V" in rules.products[Product.APACHE].commands
    for file in ("nginx.md", "apache.md"):
        head = (REAL / file).read_text(encoding="utf-8").split("\n## commands", 1)[0]
        assert "大文字の" in head
        assert "代わりに使わない" in head


def test_every_grep_is_written_the_one_way(rules: RuleSet) -> None:
    greps = _grep_commands(rules)
    assert greps
    for product, command in greps:
        tokens = shlex.split(command, posix=False)  # keeps the quotes
        flags: list[str] = []
        i = 1
        while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "--":
            flags.append(tokens[i])
            i += 1
        assert flags, f"{product.value}: {command!r} has no flag"
        dashes = False
        if tokens[i] == "--":
            dashes = True
            i += 1
        pattern = tokens[i]
        for flag in flags:
            assert re.fullmatch(r"-[RrniEz]+", flag), f"{command!r}: flag {flag!r}"
            letters = flag[1:]
            assert letters == "".join(sorted(letters, key=FLAG_ORDER.index)), (
                f"{command!r}: the letters of {flag!r} are not in the order {FLAG_ORDER!r}"
            )
        assert '"' not in pattern, f"{command!r}: use single quotes, not double"
        if _PLAIN_WORD.fullmatch(pattern):
            # a plain word is not quoted; a word that starts with '-' follows '--'
            assert dashes == pattern.startswith("-"), command
        else:
            assert pattern.startswith("'") and pattern.endswith("'") and len(pattern) > 2, (
                f"{command!r}: a pattern with a special character is in single quotes"
            )
            assert not _PLAIN_WORD.fullmatch(pattern[1:-1]), (
                f"{command!r}: a plain word is not quoted"
            )
            assert not dashes or not pattern[1:-1].startswith("-"), command


@pytest.mark.parametrize("file", ["php.md", "node.md", "apache.md", "nginx.md"])
def test_the_file_states_the_way_to_write_a_grep(file: str) -> None:
    head = (REAL / file).read_text(encoding="utf-8").split("\n## commands", 1)[0]
    assert "コマンドの書き方" in head
    assert "単一引用符" in head
    assert "二重引用符は使わない" in head
