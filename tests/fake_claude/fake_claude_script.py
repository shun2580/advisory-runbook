"""The body of the fake ``claude``: a program that stands where Claude Code stands.

``tests/fake_claude/__init__.py`` copies this file to ``<bin>/claude`` (with a ``#!`` line for
the interpreter that runs the tests) and writes ``scenario.json`` next to it. Put ``<bin>`` first
on ``PATH`` and anything that starts ``claude`` starts this program. It uses the standard library
only and knows nothing of ``advisory_runbook``.

What it does, like the real one as far as the tool can see:

* ``claude --version`` prints a version line.
* Any other call is "a run". It looks at what it was handed -- its arguments, the **names** of its
  environment variables, its working directory and what is in it, ``input.json`` and the evidence
  files, the rule files it was allowed to read through ``--add-dir`` -- and appends one JSON line
  of it to ``calls.jsonl`` next to itself (so a test can check what the caller really did).
* It then plays the case ``scenario.json`` names for this call: the case of
  ``"<product> <version>"`` from ``input.json``, or the ``default`` case. A case answers like an
  honest skill (a valid document for every CVE it was handed, quoted from the evidence files) and
  then applies the
  ``mutations`` the case lists (a CVE dropped, a quote changed by one character, ...), or breaks
  the stream (``init`` / ``extra_events`` / ``result`` overrides, ``raw_stdout``, ``exit_code``,
  ``sleep``).

A case is a dict; every key is optional::

    {"mutations": [{"op": "drop_cve", "index": 0}],   # see ``_mutate``
     "literal": {...},            # the structured output as it is (no honest document)
     "init": {...},               # merged into the system/init message
     "extra_events": [{...}],     # stream messages added before the result
     "result": {...},             # merged into the result message
     "result_drop": ["structured_output"],   # keys removed from the result message
     "no_result": False,          # leave the result message out
     "raw_stdout": "text",        # print this instead of any stream
     "stderr": "text", "exit_code": 0, "sleep": 0.0}
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PLUGIN_NAME = "advisory-runbook"
#: What ``inputs.py`` puts between two texts of one CVE in its evidence file.
TEXT_SEPARATOR = "\n\n----\n\n"
VERSION_LINE = "9.9.9 (Claude Code, fake)"

Entry = dict[str, Any]


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _listing(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


def _option(argv: list[str], name: str) -> str | None:
    prefix = f"{name}="
    for arg in argv:
        if arg.startswith(prefix):
            return arg[len(prefix) :]
    return None


def _first_command(references: Path | None, product: str) -> str | None:
    """The first line of the ``sh`` block under ``## commands`` of ``<product>.md``."""
    if references is None:
        return None
    try:
        text = (references / f"{product}.md").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"^## commands\s*\n+```sh\n(.+?)\n", text, re.MULTILINE)
    return found.group(1).strip() if found else None


# ---------------------------------------------------------------------------
# the honest document
# ---------------------------------------------------------------------------


def _honest_entry(cve: Entry, workdir: Path, product: str, verified: str | None) -> Entry:
    text = (workdir / cve["evidence_file"]).read_text(encoding="utf-8")
    first_text = text.split(TEXT_SEPARATOR)[0]
    quote = " ".join(first_text.split()[:8])
    commands: list[Entry] = []
    if verified is not None:
        commands.append({"command": verified, "purpose": "A verified command.", "where": "runtime"})
    commands.append(
        {
            "command": "echo not-in-the-rule-set",
            "purpose": "An unverified one.",
            "where": "codebase",
        }
    )
    return {
        "cve_id": cve["cve_id"],
        "conditions": [{"quote": quote, "summary": f"Fake summary for {cve['cve_id']}."}],
        "needs_review": False,
        "review_reason": None,
        "check_items": {
            "codebase": [f"Look in the repository ({product})."],
            "runtime": [f"Look at the running {product}."],
        },
        "commands": commands,
        "criteria": [
            {"condition": "The setting is absent.", "verdict": "not_applicable"},
            {"condition": "The setting is on.", "verdict": "applicable"},
        ],
        "evidence_urls": list(cve["urls"][:1]),
    }


def _mutate_quote_one_char(entry: Entry, text: str) -> None:
    """Change one character of the quote so that it is no longer in the text."""
    quote = entry["conditions"][0]["quote"]
    haystack = " ".join(text.split())
    for position in range(len(quote) - 1, -1, -1):
        if quote[position].isalpha():
            changed = (
                quote[:position] + ("z" if quote[position] != "z" else "y") + quote[position + 1 :]
            )
            if changed not in haystack:
                entry["conditions"][0]["quote"] = changed
                return
    raise SystemExit("fake claude: could not change the quote")


def _mutate_quote_whitespace_only(entry: Entry, text: str) -> None:
    """Same words, other whitespace: two spaces, a tab and a line break instead of one space."""
    words = " ".join(text.split()).split(" ")[:8]
    separators = ["  ", "\t", "\n", " \n  ", "\r\n", "  ", "\t "]
    quote = words[0]
    for word, sep in zip(words[1:], separators, strict=False):
        quote += sep + word
    entry["conditions"][0]["quote"] = quote


def _evidence(handed: Entry, workdir: Path, index: int) -> str:
    text: str = (workdir / handed["cves"][index]["evidence_file"]).read_text(encoding="utf-8")
    return text


def _mutate(document: Entry, handed: Entry, workdir: Path, op: Entry) -> None:
    cves: list[Entry] = document["cves"]
    index = int(op.get("index", 0))
    kind = op["op"]
    if kind == "drop_cve":
        del cves[index]
    elif kind == "add_cve":
        extra = copy.deepcopy(cves[0])
        extra["cve_id"] = op["cve_id"]
        cves.append(extra)
    elif kind == "duplicate_cve":
        cves.append(copy.deepcopy(cves[index]))
    elif kind == "quote_one_char":
        _mutate_quote_one_char(cves[index], _evidence(handed, workdir, index))
    elif kind == "quote_whitespace_only":
        _mutate_quote_whitespace_only(
            cves[index], _evidence(handed, workdir, index).split(TEXT_SEPARATOR)[0]
        )
    elif kind == "url":
        cves[index]["evidence_urls"] = [op["url"]]
    elif kind == "url_of_other_cve":
        own = set(handed["cves"][index]["urls"])
        other = [u for u in handed["cves"][int(op["from"])]["urls"] if u not in own]
        if not other:
            raise SystemExit("fake claude: the other CVE has no URL of its own")
        cves[index]["evidence_urls"] = other[:1]
    elif kind == "set":
        cves[index][op["key"]] = op["value"]
    else:
        raise SystemExit(f"fake claude: unknown mutation {kind!r}")


def _document(case: Entry, handed: Entry, workdir: Path, references: Path | None) -> Entry:
    if "literal" in case:
        literal: Entry = case["literal"]
        return literal
    product = str(handed.get("product"))
    verified = _first_command(references, product)
    document: Entry = {
        "cves": [_honest_entry(c, workdir, product, verified) for c in handed.get("cves", [])]
    }
    for op in case.get("mutations", []):
        _mutate(document, handed, workdir, op)
    return document


# ---------------------------------------------------------------------------
# the stream
# ---------------------------------------------------------------------------


def _assistant(*blocks: Entry) -> Entry:
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def _user(*blocks: Entry) -> Entry:
    return {"type": "user", "message": {"role": "user", "content": list(blocks)}}


def _tool_use(number: int, name: str, payload: Entry) -> Entry:
    return {"type": "tool_use", "id": f"toolu_{number}", "name": name, "input": payload}


def _tool_result(number: int, text: str) -> Entry:
    return {"type": "tool_result", "tool_use_id": f"toolu_{number}", "content": text}


def _stream(case: Entry, document: Entry, plugin_dir: str, references: str | None) -> str:
    init: Entry = {
        "type": "system",
        "subtype": "init",
        "session_id": "fake-session",
        "tools": ["Read", "StructuredOutput"],
        "mcp_servers": [],
        "plugins": [{"name": PLUGIN_NAME, "path": plugin_dir}],
        "plugin_errors": [],
    }
    init.update(case.get("init", {}))
    events: list[Entry] = [
        init,
        _assistant(_tool_use(1, "Read", {"file_path": "input.json"})),
        _user(_tool_result(1, "{...}")),
    ]
    if references is not None:
        events.append(_assistant(_tool_use(2, "Read", {"file_path": f"{references}/access.md"})))
        events.append(_user(_tool_result(2, "...")))
    events.append(_assistant(_tool_use(3, "StructuredOutput", document)))
    events.append(_user(_tool_result(3, "Structured output provided successfully")))
    events.extend(case.get("extra_events", []))
    if not case.get("no_result", False):
        result: Entry = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "done",
            "structured_output": document,
            "permission_denials": [],
        }
        result.update(case.get("result", {}))
        for key in case.get("result_drop", []):
            result.pop(key, None)
        events.append(result)
    return "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)


# ---------------------------------------------------------------------------
# a run
# ---------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        print(VERSION_LINE)
        return 0
    workdir = Path.cwd()
    handed = _read_json(workdir / "input.json")
    if not isinstance(handed, dict):
        handed = {}
    scenario = _read_json(HERE / "scenario.json") or {}
    key = f"{handed.get('product')} {handed.get('version')}"
    case: Entry = scenario.get("cases", {}).get(key) or scenario.get("default") or {}

    add_dir = _option(argv, "--add-dir")
    references = Path(add_dir) if add_dir else None
    plugin_dir = _option(argv, "--plugin-dir") or ""
    evidence = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((workdir / "evidence").glob("*.txt"))
    }
    document = _document(case, handed, workdir, references)
    record: Entry = {
        "argv": argv,
        "env_names": sorted(os.environ),
        "cwd": str(workdir),
        "listing": _listing(workdir),
        "input": handed,
        "evidence": evidence,
        "references_dir": add_dir,
        "references_files": (
            sorted(p.name for p in references.iterdir())
            if references is not None and references.is_dir()
            else None
        ),
        "case_key": key,
        "output_sent": document,
    }
    with (HERE / "calls.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps(record, ensure_ascii=False) + "\n")

    sleep = float(case.get("sleep", 0))
    if sleep:
        time.sleep(sleep)
    if "raw_stdout" in case:
        sys.stdout.write(str(case["raw_stdout"]))
    else:
        sys.stdout.write(_stream(case, document, plugin_dir, add_dir))
    sys.stdout.flush()
    sys.stderr.write(str(case.get("stderr", "")))
    return int(case.get("exit_code", 0))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
