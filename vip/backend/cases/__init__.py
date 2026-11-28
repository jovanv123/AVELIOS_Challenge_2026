"""Case loading for every consumer (patient engine, viewer, eval).

Two sources, one shape:
    data/cases/*.json      full hand-written cases (Nikola's §4.1 format)
    data/simple_cases.json simple medical-record cases, converted on load (simple.py)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vip.backend.paths import CASES_DIR, SIMPLE_CASES_FILE

from .actions import build_actions
from .simple import convert


def load_cases(cases_dir: Path = CASES_DIR, simple: Path = SIMPLE_CASES_FILE) -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {}
    for path in sorted(cases_dir.glob("*.json")):
        case = json.loads(path.read_text())
        cases[case["case_id"]] = case
    if simple.exists():
        for raw in json.loads(simple.read_text())["cases"]:
            case = convert(raw)
            if case["case_id"] in cases:
                raise ValueError(f"case_id {case['case_id']} exists in both data/cases and simple_cases.json")
            cases[case["case_id"]] = case
    return cases


__all__ = ["load_cases", "convert", "build_actions"]
