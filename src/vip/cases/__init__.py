"""Case loading for every consumer (patient engine, apps, eval).

Two sources, one shape:
    data/cases/handwritten/*.json  full hand-written cases (§4.1 format)
    data/cases/*_cases.json        case sets in the shared record format (data/README.md), converted
                                   on load (simple.py): simple_cases.json, primock_cases.json, ...
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vip.paths import CASE_SETS_GLOB, CASES_DIR, HANDWRITTEN_CASES_DIR

from .actions import build_actions
from .simple import convert


def load_cases(
    handwritten_dir: Path = HANDWRITTEN_CASES_DIR, case_sets_dir: Path = CASES_DIR
) -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {}
    for path in sorted(handwritten_dir.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        cases[case["case_id"]] = case
    for case_set in sorted(case_sets_dir.glob(CASE_SETS_GLOB)):
        for raw in json.loads(case_set.read_text(encoding="utf-8"))["cases"]:
            case = convert(raw, source=case_set.name)
            if case["case_id"] in cases:
                raise ValueError(f"case_id {case['case_id']} exists twice (second in {case_set.name})")
            cases[case["case_id"]] = case
    return cases


__all__ = ["load_cases", "convert", "build_actions"]
