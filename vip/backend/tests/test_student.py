import json

import pytest

from vip.backend.cases import load_cases
from vip.backend.apps.student import server as student

CASES = load_cases()


@pytest.fixture(autouse=True)
def _clear_sessions():
    student._sessions.clear()


def test_start_payload_has_no_examiner_or_debug_data():
    for _ in range(40):
        token, session = student._new_session()
        public = student._public(session)
        case = CASES[session["case_id"]]
        blob = json.dumps(public).lower()
        assert set(public) == {"name", "age", "sex", "complaint", "actions"}
        assert case["examiner_view"]["diagnosis"].lower() not in blob
        assert session["case_id"] not in blob and str(session["seed"]) not in blob.split('"age"')[0]
        for a in public["actions"]:
            assert set(a) == {"id", "group", "label", "cost"}, "results must only come from /api/exam"
            assert a["id"].startswith("x") and a["id"][1:].isdigit(), "action ids must not describe the test"


def test_diagnosis_matching():
    angina = CASES["stable_angina_01"]
    assert student._diagnosis_correct(angina, "I think this is stable angina")
    assert student._diagnosis_correct(angina, "Angina pectoris")
    assert not student._diagnosis_correct(angina, "reflux")
    assert not student._diagnosis_correct(angina, "a")
    assert student._diagnosis_correct(CASES["cystitis"], "UTI")
