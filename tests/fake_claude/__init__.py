"""A fake ``claude`` for tests that go through the whole tool (no real Claude Code is started).

``install(bin_dir, ...)`` writes an executable named ``claude`` into ``bin_dir`` (a copy of
``fake_claude_script.py`` that starts with the interpreter running the tests) and the scenario
it plays. The test puts ``bin_dir`` first on ``PATH`` of the process under test. Afterwards
``FakeClaude.calls()`` returns what every call of the fake saw (see the script's module doc).

A *case* says what the fake answers for one run (see ``fake_claude_script``). ``case(...)``
below only spells the common ones.
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).with_name("fake_claude_script.py")

Case = dict[str, Any]


def mutations(*ops: Mapping[str, Any]) -> Case:
    """An honest answer changed by ``ops`` (``{"op": "drop_cve", "index": 0}`` ...)."""
    return {"mutations": [dict(op) for op in ops]}


@dataclass(frozen=True)
class FakeClaude:
    bin_dir: Path

    @property
    def executable(self) -> Path:
        return self.bin_dir / "claude"

    @property
    def log(self) -> Path:
        return self.bin_dir / "calls.jsonl"

    def calls(self) -> list[dict[str, Any]]:
        """What each run saw, in order (the ``--version`` call is not a run)."""
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line]


def install(
    bin_dir: Path,
    *,
    default: Case | None = None,
    cases: Mapping[str, Case] | None = None,
) -> FakeClaude:
    """Write the fake as ``<bin_dir>/claude`` and its scenario; return a handle on it.

    ``cases`` is keyed by ``"<product> <version>"`` (as written in ``input.json``); a run that
    matches none plays ``default`` (an honest answer when ``default`` is not given).
    """
    bin_dir.mkdir(parents=True, exist_ok=True)
    body = SCRIPT.read_text(encoding="utf-8")
    executable = bin_dir / "claude"
    executable.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
    scenario = {"default": default or {}, "cases": dict(cases or {})}
    (bin_dir / "scenario.json").write_text(json.dumps(scenario), encoding="utf-8")
    log = bin_dir / "calls.jsonl"
    if log.exists():
        log.unlink()
    return FakeClaude(bin_dir)
