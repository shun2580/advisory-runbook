"""Tests of the history scan, run against small made-up git histories.

Everything here is invented: the words, the names, the paths, the e-mail addresses and the
token shapes.  The shapes are built from pieces, so this file holds no string that looks like
a real token.  No test touches the network.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
from tools import history_scan as hs

WORD = "zorblax"
FAKE_USER = "fakeperson"


def _fake(*parts: str) -> str:
    return "".join(parts)


FAKE_ANTHROPIC = _fake("s", "k-ant-", "A1b2C3d4E5f6G7h8")
FAKE_GITHUB = _fake("gh", "p_", "A1b2C3d4E5f6G7h8I9j0K1l2")
FAKE_GITHUB_PAT = _fake("github", "_pat_", "A1b2C3d4E5f6G7h8I9j0K1l2")
FAKE_BEARER = _fake("Bea", "rer ", "A1b2C3d4E5f6G7h8")
FAKE_AWS = _fake("AK", "IA", "ABCDEFGHIJKLMNOP")
FAKE_SLACK = _fake("xo", "xb-", "1234567890-abcdefghij")
FAKE_KEY_BLOCK = _fake("-----BEGIN ", "RSA ", "PRIVATE KEY", "-----")
FAKE_JWT = _fake("ey", "Jabcdefghijkl.", "ey", "Jabcdefghijkl.", "sig")

_AUTHOR_NAME = "Plain Person"
_AUTHOR_EMAIL = "plain@localhost"


def _env(
    *,
    name: str = _AUTHOR_NAME,
    email: str = _AUTHOR_EMAIL,
    cname: str | None = None,
    cemail: str | None = None,
) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": cname or name,
            "GIT_COMMITTER_EMAIL": cemail or email,
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0000",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+0000",
        }
    )
    return env


def _git(repo: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args],
        capture_output=True,
        check=True,
        env=env or _env(),
    )
    return proc.stdout.decode("utf-8")


def _init(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    return repo


def _commit(
    repo: Path,
    files: dict[str, str | None],
    message: str = "chore: add files",
    env: dict[str, str] | None = None,
) -> str:
    for rel, text in files.items():
        target = repo / rel
        if text is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
    _git(repo, "add", "-A", "--", ".", env=env)
    _git(repo, "commit", "-q", "-m", message, env=env)
    return _git(repo, "rev-parse", "HEAD", env=env).strip()


def _words(tmp_path: Path, *entries: str) -> Path:
    path = tmp_path / "words.txt"
    path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return path


def _rules(tmp_path: Path, *entries: str, names: Sequence[str] = ()) -> list[hs.Rule]:
    return [*hs.load_words(_words(tmp_path, *(entries or (WORD,)))), *hs.default_rules(names)]


def _find(
    result: hs.ScanResult, *, kind: str | None = None, where: str | None = None
) -> list[hs.Finding]:
    return [
        f
        for f in result.findings
        if (kind is None or f.kind == kind) and (where is None or f.where == where)
    ]


def test_a_history_with_nothing_to_find_gives_zero(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "hello\nworld\n"}, "feat: add a greeting")
    _commit(repo, {"b/c.txt": "nothing special here\n"}, "docs: add a note")
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert result.commits == 2
    assert result.findings == ()


def test_a_word_in_an_added_line_is_found_with_commit_file_and_line(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "one\n"})
    sha = _commit(repo, {"docs/notes.md": f"first\nsecond\nthe {WORD.upper()} said hi\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    [found] = _find(result, kind=hs.KIND_WORD)
    assert found.commit == sha
    assert found.where == hs.WHERE_ADDED
    assert found.path == "docs/notes.md"
    assert found.line == 3
    assert found.match == WORD.upper()


def test_a_word_in_a_removed_line_is_found_in_the_removing_commit(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    added = _commit(repo, {"a.txt": f"keep\n{WORD}\n"})
    removed = _commit(repo, {"a.txt": "keep\n"}, "fix: drop a line")
    result = hs.scan_repo(repo, _rules(tmp_path))
    by_commit = {f.commit: f for f in _find(result, kind=hs.KIND_WORD)}
    assert by_commit[added].where == hs.WHERE_ADDED
    assert by_commit[added].line == 2
    assert by_commit[removed].where == hs.WHERE_REMOVED
    assert by_commit[removed].line == 2
    assert by_commit[removed].path == "a.txt"
    assert len(by_commit) == 2


def test_a_word_in_the_message_is_found_with_its_line(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {"a.txt": "x\n"}, f"feat: add a thing\n\nbody mentions {WORD} here")
    result = hs.scan_repo(repo, _rules(tmp_path))
    [found] = _find(result, where=hs.WHERE_MESSAGE)
    assert (found.commit, found.line, found.kind) == (sha, 3, hs.KIND_WORD)


def test_a_word_in_a_file_path_is_found_even_when_the_content_is_clean(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {f".{WORD}/task.md": "clean content\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    [found] = _find(result, where=hs.WHERE_FILE_PATH)
    assert (found.commit, found.path) == (sha, f".{WORD}/task.md")


def test_regular_expression_entries_and_comments_in_the_words_file(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "see tag_314 and tag_7\nnoise tagx\n"})
    rules = _rules(tmp_path, "# a comment", "", r"re:tag_[0-9]+")
    result = hs.scan_repo(repo, rules)
    assert sorted(f.match for f in _find(result, kind=hs.KIND_WORD)) == ["tag_314", "tag_7"]


@pytest.mark.parametrize(
    "content",
    [
        "# only comments\n\n",
        "",
        "re:(\n",
        "re:\n",
        "re:a*\n",
    ],
)
def test_a_words_file_that_cannot_be_used_is_an_error(tmp_path: Path, content: str) -> None:
    path = tmp_path / "words.txt"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(hs.RulesError):
        hs.load_words(path)


def test_a_missing_words_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(hs.RulesError):
        hs.load_words(tmp_path / "missing.txt")


def test_absolute_paths_are_found(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    text = "\n".join(
        [
            f"cd /home/{FAKE_USER}/projects/x",
            "see /Users/someone/Desktop",
            "at /mnt/c/Users/x",
            r"C:\Users\someone\file.txt",
            "an ordinary /usr/bin/env line",
            "a url https://example.invalid/home/page",
        ]
    )
    _commit(repo, {"a.txt": text + "\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    paths = _find(result, kind=hs.KIND_PATH)
    assert sorted(f.line for f in paths if f.line is not None) == [1, 2, 3, 4]
    assert any(f.match == f"/home/{FAKE_USER}/projects/x" for f in paths)
    assert not any("/usr/bin" in f.match or "page" in f.match for f in paths)


def test_email_addresses_are_found_in_files_and_in_author_fields(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    env = _env(name="Some Body", email="somebody@example.org", cemail="committer@example.net")
    sha = _commit(repo, {"a.txt": "write to mail@example.com\n"}, env=env)
    result = hs.scan_repo(repo, _rules(tmp_path))
    emails = _find(result, kind=hs.KIND_EMAIL)
    where = {(f.where, f.match) for f in emails}
    assert (hs.WHERE_ADDED, "mail@example.com") in where
    assert ("author-email", "somebody@example.org") in where
    assert ("committer-email", "committer@example.net") in where
    assert {f.commit for f in emails} == {sha}


def test_the_author_and_committer_names_are_scanned_with_the_words(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    env = _env(name=f"{WORD.title()} Person", cname=f"Other {WORD}")
    sha = _commit(repo, {"a.txt": "x\n"}, env=env)
    result = hs.scan_repo(repo, _rules(tmp_path))
    names = {(f.where, f.commit) for f in _find(result, kind=hs.KIND_WORD)}
    assert names == {("author-name", sha), ("committer-name", sha)}


def test_user_and_host_names_are_found_as_whole_words_only(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": f"owner: {FAKE_USER}\nunrelated: {FAKE_USER}ish and x{FAKE_USER}\n"})
    result = hs.scan_repo(repo, _rules(tmp_path, names=[FAKE_USER, "ab"]))
    found = _find(result, kind=hs.KIND_IDENTITY)
    assert [(f.line, f.match) for f in found] == [(1, FAKE_USER)]


def test_runtime_identities_are_taken_from_the_machine_not_from_the_source() -> None:
    names = hs.runtime_identities()
    assert all(isinstance(n, str) and n for n in names)
    source = Path(hs.__file__).read_text(encoding="utf-8").lower()
    assert all(n.lower() not in source for n in names if len(n) >= 4)


@pytest.mark.parametrize(
    ("rule", "secret"),
    [
        ("anthropic-key", FAKE_ANTHROPIC),
        ("github-token", FAKE_GITHUB),
        ("github-fine-grained-token", FAKE_GITHUB_PAT),
        ("bearer-value", FAKE_BEARER),
        ("aws-access-key-id", FAKE_AWS),
        ("slack-token", FAKE_SLACK),
        ("private-key-block", FAKE_KEY_BLOCK),
        ("json-web-token", FAKE_JWT),
    ],
)
def test_secret_shapes_are_found_and_the_value_is_not_reported(
    tmp_path: Path, rule: str, secret: str
) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {"conf.txt": f"line one\nvalue = {secret}\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    hits = [f for f in _find(result, kind=hs.KIND_SECRET) if f.rule == rule]
    assert [(f.commit, f.path, f.line, f.where) for f in hits] == [
        (sha, "conf.txt", 2, hs.WHERE_ADDED)
    ]
    assert hits[0].match.startswith("<redacted:")
    rendered = hs.render_json(result) + hs.render_markdown(result, repo=repo, generated_at=_now())
    assert secret not in rendered
    assert secret[8:] not in rendered


def test_a_secret_in_a_message_or_a_removed_line_is_found(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    in_message = _commit(repo, {"a.txt": "x\n"}, f"feat: oops {FAKE_GITHUB}")
    _commit(repo, {"b.txt": f"{FAKE_ANTHROPIC}\n"})
    removed = _commit(repo, {"b.txt": "clean\n"}, "fix: remove it")
    result = hs.scan_repo(repo, _rules(tmp_path))
    secrets = _find(result, kind=hs.KIND_SECRET)
    assert any(f.commit == in_message and f.where == hs.WHERE_MESSAGE for f in secrets)
    assert any(f.commit == removed and f.where == hs.WHERE_REMOVED for f in secrets)


def test_text_that_only_looks_like_a_token_without_a_value_is_not_a_secret(
    tmp_path: Path,
) -> None:
    repo = _init(tmp_path)
    text = "\n".join(
        [
            _fake("Authorization: Bea", "rer ${TOKEN}"),
            _fake("send a Bea", "rer token"),
            _fake("the prefix ", "gh", "p_", " is a prefix"),
            _fake("the prefix ", "s", "k-ant-", " alone"),
        ]
    )
    _commit(repo, {"a.md": text + "\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert _find(result, kind=hs.KIND_SECRET) == []


def test_a_branch_that_is_not_merged_is_scanned(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "base\n"})
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"s.txt": f"{WORD}\n"})
    _git(repo, "checkout", "-q", "main")
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert result.commits == 2
    assert [f.commit for f in _find(result, kind=hs.KIND_WORD)] == [side]


def test_a_merge_does_not_repeat_a_finding_of_the_merged_branch(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "base\n"})
    _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"s.txt": f"{WORD}\n"})
    _git(repo, "checkout", "-q", "main")
    _commit(repo, {"m.txt": "main only\n"})
    _git(repo, "merge", "-q", "--no-ff", "-m", "chore: merge side", "side")
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert result.commits == 4
    assert [f.commit for f in _find(result, kind=hs.KIND_WORD)] == [side]


def test_a_binary_file_is_read_as_text(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    (repo / "blob.bin").write_bytes(b"\x00\x01" + WORD.encode() + b"\x00\xff")
    _git(repo, "add", "-A", "--", ".")
    _git(repo, "commit", "-q", "-m", "chore: add a blob")
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert [f.path for f in _find(result, kind=hs.KIND_WORD, where=hs.WHERE_ADDED)] == ["blob.bin"]


def test_the_scan_does_not_change_the_repository(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": f"{WORD}\n"})
    (repo / "untracked.txt").write_text("loose\n", encoding="utf-8")
    before = (
        _git(repo, "rev-parse", "--all"),
        _git(repo, "status", "--porcelain"),
        _git(repo, "reflog"),
    )
    hs.scan_repo(repo, _rules(tmp_path))
    after = (
        _git(repo, "rev-parse", "--all"),
        _git(repo, "status", "--porcelain"),
        _git(repo, "reflog"),
    )
    assert before == after
    assert (repo / "untracked.txt").read_text(encoding="utf-8") == "loose\n"


def test_a_directory_that_is_not_a_repository_is_a_scan_error(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(hs.ScanError):
        hs.scan_repo(plain, _rules(tmp_path))


def test_the_markdown_report_lists_hash_file_line_and_kind(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {"docs/n.md": f"a\n{WORD}\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    report = hs.render_markdown(result, repo=repo, generated_at=_now())
    assert sha[:12] in report
    assert "docs/n.md:2" in report
    assert hs.KIND_WORD in report
    assert "commits scanned: 1" in report


def test_the_markdown_report_groups_the_author_fields(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    env = _env(name="Some Body", email="somebody@example.org")
    shas = [_commit(repo, {f"f{i}.txt": "x\n"}, env=env) for i in range(3)]
    result = hs.scan_repo(repo, _rules(tmp_path))
    report = hs.render_markdown(result, repo=repo, generated_at=_now())
    section = report.split("## Author and committer fields")[1].split("\n## ")[0]
    rows = [ln for ln in section.splitlines() if "somebody@example.org" in ln]
    assert len(rows) == 2  # author-email and committer-email, one row each
    assert all("| 3 |" in row for row in rows)
    assert all(sha[:12] in row for row in rows for sha in shas)


def test_the_markdown_report_counts_each_matched_text(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": f"{WORD}\n{WORD}\nmail@example.com\n"})
    _commit(repo, {"b.txt": f"{WORD}\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    report = hs.render_markdown(result, repo=repo, generated_at=_now())
    assert f"| {hs.KIND_WORD} | `word:{WORD}` | `{WORD}` | 3 | 2 |" in report
    assert f"| {hs.KIND_EMAIL} | `email-address` | `mail@example.com` | 1 | 1 |" in report


def test_a_clean_report_says_so(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "x\n"})
    result = hs.scan_repo(repo, _rules(tmp_path))
    assert "No findings." in hs.render_markdown(result, repo=repo, generated_at=_now())
    assert json.loads(hs.render_json(result)) == {"commits": 1, "findings": []}


def test_the_json_report_has_one_object_per_finding(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {"a.txt": f"{WORD}\n"})
    data = json.loads(hs.render_json(hs.scan_repo(repo, _rules(tmp_path))))
    assert data["commits"] == 1
    assert data["findings"] == [
        {
            "commit": sha,
            "where": hs.WHERE_ADDED,
            "path": "a.txt",
            "line": 1,
            "kind": hs.KIND_WORD,
            "rule": f"word:{WORD}",
            "match": WORD,
        }
    ]


def _now() -> datetime:
    return datetime(2026, 1, 1, tzinfo=UTC)


def test_main_returns_one_and_writes_the_report_when_something_is_found(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _init(tmp_path)
    sha = _commit(repo, {"a.txt": f"{WORD}\n"})
    out = tmp_path / "report.md"
    code = hs.main(
        [
            "--repo",
            str(repo),
            "--words-file",
            str(_words(tmp_path, WORD)),
            "--no-runtime-identity",
            "--output",
            str(out),
        ]
    )
    assert code == hs.EXIT_FOUND
    assert sha[:12] in out.read_text(encoding="utf-8")
    assert "findings=" in capsys.readouterr().err


def test_main_returns_zero_for_a_clean_history_and_prints_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "clean\n"})
    code = hs.main(
        [
            "--repo",
            str(repo),
            "--words-file",
            str(_words(tmp_path, WORD)),
            "--no-runtime-identity",
            "--format",
            "json",
        ]
    )
    assert code == hs.EXIT_CLEAN
    assert json.loads(capsys.readouterr().out) == {"commits": 1, "findings": []}


def test_main_adds_the_names_given_on_the_command_line(tmp_path: Path) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": f"home of {FAKE_USER}\n"})
    base = ["--repo", str(repo), "--words-file", str(_words(tmp_path, WORD))]
    assert hs.main([*base, "--no-runtime-identity"]) == hs.EXIT_CLEAN
    assert hs.main([*base, "--no-runtime-identity", "--identity", FAKE_USER]) == hs.EXIT_FOUND


def test_main_returns_64_for_wrong_use(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _init(tmp_path)
    _commit(repo, {"a.txt": "x\n"})
    with pytest.raises(SystemExit) as no_words:
        hs.main(["--repo", str(repo)])
    assert no_words.value.code == hs.EXIT_USAGE
    bad_words = tmp_path / "bad.txt"
    bad_words.write_text("# nothing\n", encoding="utf-8")
    assert hs.main(["--repo", str(repo), "--words-file", str(bad_words)]) == hs.EXIT_USAGE
    assert (
        hs.main(["--repo", str(tmp_path / "nope"), "--words-file", str(_words(tmp_path, WORD))])
        == hs.EXIT_USAGE
    )
    assert capsys.readouterr().err


def test_main_returns_2_when_git_fails(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    code = hs.main(["--repo", str(plain), "--words-file", str(_words(tmp_path, WORD))])
    assert code == hs.EXIT_SCAN_ERROR


def test_the_tool_and_this_test_hold_no_string_that_looks_like_a_secret(tmp_path: Path) -> None:
    rules = hs.default_rules([])
    secret_rules = [r for r in rules if r.secret]
    for source in (Path(hs.__file__), Path(__file__)):
        text = source.read_text(encoding="utf-8")
        assert hs.scan_text(text, secret_rules) == [], source.name
