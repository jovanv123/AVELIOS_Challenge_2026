import json

import pytest

from vip.backend import game
from vip.backend.cases import load_cases

CASES = load_cases()


@pytest.fixture(autouse=True)
def _clear_sessions():
    game.clear()


def test_start_payload_has_no_examiner_or_debug_data():
    for _ in range(40):
        session = game.start()
        public = game.public(session)
        blob = json.dumps(public).lower()
        assert set(public) == {"name", "age", "sex", "avatar", "complaint", "actions"}
        assert session.case["examiner_view"]["diagnosis"].lower() not in blob
        assert session.case_id not in blob
        for a in public["actions"]:
            assert set(a) == {"id", "group", "label", "cost"}, "results must only come from examine()"
            assert a["id"].startswith("x") and a["id"][1:].isdigit(), "action ids must not describe the test"


def test_examine_reveals_once_and_charges_once():
    session = game.start("stable_angina")
    action = next(iter(session.actions))
    first = game.examine(session, action)
    again = game.examine(session, action)
    assert first["result"] and again["spent"] == first["spent"] == session.actions[action]["cost"]
    assert game.examine(session, "nope") is None


def test_diagnosis_matching():
    angina = CASES["stable_angina_01"]
    assert game.diagnosis_correct(angina, "I think this is stable angina")
    assert game.diagnosis_correct(angina, "Angina pectoris")
    assert not game.diagnosis_correct(angina, "reflux")
    assert not game.diagnosis_correct(angina, "a")
    assert game.diagnosis_correct(CASES["cystitis"], "UTI")
