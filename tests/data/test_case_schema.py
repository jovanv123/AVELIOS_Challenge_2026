"""Every case set must follow data/cases/case.schema.json.  Run: pytest tests/data"""
import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from vip.paths import CASE_SCHEMA_FILE, CASE_SETS_GLOB, CASES_DIR, HANDWRITTEN_CASES_DIR

SCHEMA = Draft202012Validator(json.loads(CASE_SCHEMA_FILE.read_text(encoding="utf-8")))
FILES = sorted(CASES_DIR.glob(CASE_SETS_GLOB))


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_schema(path):
    errors = [f'{c.get("case_id")}: {e.message}' for c in load(path) for e in SCHEMA.iter_errors(c)]
    assert not errors, "\n".join(errors)


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_unique_ids_and_ages(path):
    cases = load(path)
    ids = [c["case_id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case_id"
    for c in cases:
        lo, hi = c["age_range"]
        assert 0 <= lo <= hi <= 110, c["case_id"]


def test_ids_unique_across_files():
    ids = [c["case_id"] for p in FILES for c in load(p)]
    assert len(ids) == len(set(ids))


UNSURE = re.compile(r"\?|\bpossible\b|\bprobable\b|\blikely\b|\bsuspected\b|to be excluded|rule out|differential|"
                    r"unclear|under investigation|\+/-|\bvs\b|\bor\b| / ", re.I)


def test_diagnosis_is_concrete():
    """Every case must have one final answer, not a 'possible X / ?Y'."""
    bad = [f'{c["case_id"]}: {c["diagnosis"]}' for p in FILES for c in load(p) if UNSURE.search(c["diagnosis"])]
    assert not bad, "\n".join(bad)


def test_exam_and_tests_complete():
    """Full vitals, at least one exam finding and one test result in every case."""
    bad = []
    for p in FILES:
        for c in load(p):
            missing = [v for v in ("temp_c", "hr", "bp", "rr", "spo2") if v not in c["exam"]["vitals"]]
            if missing or not c["exam"]["findings"] or not c["tests"]:
                bad.append(f'{c["case_id"]}: missing vitals {missing}, findings {len(c["exam"]["findings"])}, tests {len(c["tests"])}')
    assert not bad, "\n".join(bad)


def test_hand_written_cases_complete():
    """data/cases/handwritten/*.json (old full format) also need vitals, findings and tests — the game picks cases at random."""
    bad = []
    for p in sorted(HANDWRITTEN_CASES_DIR.glob("*.json")):
        ev = json.loads(p.read_text(encoding="utf-8"))["examiner_view"]
        exam, tests = ev.get("exam") or {}, ev.get("tests") or {}
        missing = [v for v in ("temp_c", "hr", "bp", "rr", "spo2") if v not in exam.get("vitals", {})]
        if missing or not exam.get("findings") or not tests:
            bad.append(f"{p.name}: missing vitals {missing}, findings {len(exam.get('findings', []))}, tests {len(tests)}")
    assert not bad, "\n".join(bad)


def test_no_diagnosis_leak():
    """The diagnosis must not appear in the complaint or symptom description.
    (Family history / past history may legitimately mention it, e.g. 'mother has migraines'.)"""
    for p in FILES:
        for c in load(p):
            visible = json.dumps([c["patient"]["chief_complaint"], c["patient"].get("hpi", {})]).lower()
            assert c["diagnosis"].lower() not in visible, c["case_id"]
