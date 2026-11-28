"""Every case file must follow data/case_schema.json.  Run: pytest eval/"""
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

DATA = Path(__file__).resolve().parent.parent / "data"
SCHEMA = Draft202012Validator(json.loads((DATA / "case_schema.json").read_text(encoding="utf-8")))
FILES = sorted(DATA.glob("*_cases.json"))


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


def test_no_diagnosis_leak():
    """The diagnosis must not appear in the complaint or symptom description.
    (Family history / past history may legitimately mention it, e.g. 'mother has migraines'.)"""
    for p in FILES:
        for c in load(p):
            visible = json.dumps([c["patient"]["chief_complaint"], c["patient"].get("hpi", {})]).lower()
            assert c["diagnosis"].lower() not in visible, c["case_id"]
