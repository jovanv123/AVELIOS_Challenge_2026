import json
import re

import pytest

from vip.backend.cases import build_actions, load_cases
from vip.backend.patient import build_patient_prompt, sample_persona
from vip.backend.patient.epidemiology import match_condition, plausibility_warnings
from vip.backend.patient.distributions import load_distributions

CASES = load_cases()
SIMPLE = [cid for cid, c in CASES.items() if c.get("source") == "simple_cases.json"]
TOPICS = {"onset", "character", "location", "radiation", "severity", "timing", "triggers", "relief",
          "assoc_symptoms", "pmh", "meds", "allergies", "family", "social", "ros"}
DISCLOSURE = {"spontaneous", "on_question", "on_specific_probe"}


def test_all_simple_cases_load():
    assert len(SIMPLE) == 10


@pytest.mark.parametrize("cid", SIMPLE)
def test_converted_case_matches_case_format(cid):
    """Same rules as Nikola's eval/test_case_files.py."""
    pv = CASES[cid]["patient_view"]
    ids = [f["id"] for f in pv["facts"]] + [n["id"] for n in pv["pertinent_negatives"]]
    assert len(ids) == len(set(ids))
    for f in pv["facts"]:
        assert f["topic"] in TOPICS and f["disclosure"] in DISCLOSURE, f
        if f["disclosure"] == "on_specific_probe" or "first_answer" in f:
            assert f.get("probe_hint"), f["id"]
    assert any(f["disclosure"] == "spontaneous" for f in pv["facts"])


@pytest.mark.parametrize("cid", CASES)
def test_diagnosis_never_reaches_the_patient(cid):
    case = CASES[cid]
    diagnosis = case["examiner_view"]["diagnosis"].lower()
    assert diagnosis not in json.dumps(case["patient_view"]).lower()
    for seed in range(5):
        prompt = build_patient_prompt(sample_persona(case, seed), case["patient_view"]).lower()
        assert diagnosis not in prompt
        assert "exam" not in case["patient_view"] and "tests" not in case["patient_view"]


def _is_real_person(case):
    """PriMock-style cases describe one real patient: a single age (min == max)."""
    lo, hi = case["age_range"]
    return lo == hi


@pytest.mark.parametrize("cid", CASES)
def test_every_case_has_a_plausible_age_model(cid):
    case = CASES[cid]
    for seed in range(30):
        assert sample_persona(case, seed)["age"] >= 18
    if _is_real_person(case):
        return  # a real patient's age is a fact, not something the catalogue should second-guess
    d = load_distributions()
    assert match_condition(case, d), f"{cid}: template case whose diagnosis is not in the condition catalogue"
    bad = [w for w in plausibility_warnings(case, d) if "implausible" in w or "impossible" in w]
    assert not bad, bad


def test_primock_cases_load_with_real_identity():
    primock = [c for c in CASES.values() if c.get("source") == "primock_cases.json"]
    assert len(primock) == 57
    with_job = [c for c in primock if c["patient_view"].get("identity", {}).get("occupation")]
    case = with_job[0]
    persona = sample_persona(case, 1)
    assert persona["occupation"] == case["patient_view"]["identity"]["occupation"].lower()


@pytest.mark.parametrize("cid", SIMPLE)
def test_action_labels_never_give_away_the_result(cid):
    for a in build_actions(CASES[cid]["examiner_view"], "F"):
        assert a["label"] != "Other examination", (cid, a["result"])
        for result in a["result"]:
            assert result.lower() not in a["label"].lower(), a


def test_costs_scale_with_how_invasive_the_test_is():
    actions = {a["label"]: a["cost"] for a in build_actions(CASES["stable_angina"]["examiner_view"], "M")}
    assert actions["Listen to the heart"] < actions["Resting ECG"] < actions["Blood tests"] < actions["CT coronary angiography"]


def test_pregnancy_test_only_offered_to_women():
    ev = CASES["acute_appendicitis"]["examiner_view"]
    labels = lambda sex: {a["label"] for a in build_actions(ev, sex)}
    assert "Pregnancy test" in labels("F") and "Pregnancy test" not in labels("M")


def test_converted_disclosure_rules():
    facts = {f["id"]: f for f in CASES["stable_angina"]["patient_view"]["facts"]}
    assert facts["F_radiation"]["disclosure"] == "on_specific_probe"
    assert facts["F_med_1_detail"]["disclosure"] == "on_specific_probe"  # "misses doses"
    assert facts["F_triggers"]["first_answer"].startswith("Climbing stairs")
    assert facts["F_smoking"]["first_answer"] and re.search(r"\d", facts["F_smoking"]["lay_text"])
