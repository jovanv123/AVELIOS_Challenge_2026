"""Sanity checks for every case file in data/cases/ (run: pytest eval/)."""
import json
from pathlib import Path

import pytest

CASES = sorted((Path(__file__).parent.parent / "data" / "cases").glob("*.json"))
TOPICS = {"onset", "character", "location", "radiation", "severity", "timing", "triggers",
          "relief", "assoc_symptoms", "pmh", "meds", "allergies", "family", "social", "ros"}
DISCLOSURE = {"spontaneous", "on_question", "on_specific_probe"}


@pytest.fixture(params=CASES, ids=[p.stem for p in CASES])
def case(request):
    return json.loads(request.param.read_text(encoding="utf-8"))


def test_has_cases():
    assert CASES, "no case files found"


def test_structure(case):
    pv, ev = case["patient_view"], case["examiner_view"]
    ids = [f["id"] for f in pv["facts"]] + [n["id"] for n in pv["pertinent_negatives"]]
    assert len(ids) == len(set(ids)), "duplicate fact ids"
    for f in pv["facts"]:
        assert f["topic"] in TOPICS, f["id"]
        assert f["disclosure"] in DISCLOSURE, f["id"]
        if f["disclosure"] == "on_specific_probe" or "first_answer" in f:
            assert f.get("probe_hint"), f"{f['id']} needs a probe_hint"
    for n in pv["pertinent_negatives"]:
        assert n["topic"] in TOPICS, n["id"]
    check_ids = [c["id"] for c in ev["checklist"]]
    assert len(check_ids) == len(set(check_ids)), "duplicate checklist ids"
    for c in ev["checklist"]:
        assert c["weight"] > 0 and c["section"] == "history", c["id"]
        missing = set(c["facts"]) - set(ids)
        assert not missing, f"{c['id']} references unknown facts {missing}"


def test_no_ground_truth_leak(case):
    """The patient half must not contain the diagnosis or its synonyms."""
    patient_text = json.dumps(case["patient_view"]).lower()
    ev = case["examiner_view"]
    for term in [ev["diagnosis"], *ev.get("diagnosis_accept", [])]:
        assert term.lower() not in patient_text.replace("heart attack", ""), f"leaks '{term}'"
