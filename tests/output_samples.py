"""Builders for the skill's output (as a Python dict / JSON text) used by the output tests."""

from __future__ import annotations

import copy
import json
from typing import Any

URL = "https://example.invalid/advisory"


def cve_entry(
    cve_id: str = "CVE-2026-100001", *, quote: str = "Something bad happens."
) -> dict[str, Any]:
    return {
        "cve_id": cve_id,
        "conditions": [{"quote": quote, "summary": "A bad thing happens."}],
        "needs_review": False,
        "review_reason": None,
        "check_items": {
            "codebase": ["Look for the directive."],
            "runtime": ["Look at the live value."],
        },
        "commands": [{"command": "nginx -v", "purpose": "Show the version.", "where": "runtime"}],
        "criteria": [
            {
                "condition": "The directive is on.",
                "verdict": "applicable",
                "condition_numbers": [1],
            }
        ],
        "evidence_urls": [URL],
    }


def document(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"cves": [copy.deepcopy(e) for e in entries]}


def dump(doc: dict[str, Any]) -> str:
    return json.dumps(doc, ensure_ascii=False)
