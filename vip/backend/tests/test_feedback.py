import asyncio
import json

import pytest

from vip.backend import feedback, game
from vip.backend.game import daily
from vip.backend.tests.test_main import LOCAL_ORIGIN, client, install_openai_mocks

ORIGIN = {"origin": LOCAL_ORIGIN, "X-Device-ID": "e03abcc2-e8fa-4288-83c0-5725b36c3878"}
TRANSCRIPT = [
    {"turn": 1, "student": "Hello, I'm Anna, one of the medical students. What brings you in today?",
     "speech": None, "patient": "My chest feels tight.", "patient_emotion": "concerned", "patient_mood": "a little uneasy"},
    {"turn": 2, "student": "That sounds worrying. Does it spread anywhere?",
     "speech": None, "patient": "Into my arm.", "patient_emotion": "concerned", "patient_mood": "relaxed"},
]


@pytest.fixture(autouse=True)
def isolate_daily_game_database(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "DAILY_GAMES_FILE", tmp_path / "daily_games.json")


def raw(**overrides):
    dims = [
        {"id": "professionalism", "score": 5, "comment": "You introduced yourself.",
         "evidence": [{"turn": 1, "quote": "I'm Anna, one of the medical students"}]},
        {"id": "empathy", "score": 9, "comment": "Good acknowledgement.",
         "evidence": [{"turn": 2, "quote": "That sounds worrying"}, {"turn": 2, "quote": "I totally understand"}]},
        {"id": "questioning", "score": -2, "comment": "Open start.", "evidence": [{"turn": 7, "quote": "What brings you in"}]},
    ]
    return {"dimensions": dims, "strengths": ["a", "b", "c", "d"], "improvements": ["x"],
            "patient_perspective": "I felt listened to.", **overrides}


def test_validate_keeps_only_real_quotes_and_clamps_scores():
    result = feedback.validate(raw(), TRANSCRIPT)
    dims = {d["id"]: d for d in result["dimensions"]}
    assert list(dims) == list(feedback.DIMENSIONS)                          # all five, in order
    assert dims["empathy"]["score"] == 5 and dims["questioning"]["score"] == 0
    assert [e["quote"] for e in dims["empathy"]["evidence"]] == ["That sounds worrying"]  # invented quote dropped
    assert dims["questioning"]["evidence"] == []                           # wrong turn dropped
    assert dims["clarity"]["score"] == 0 and dims["structure"]["comment"] == ""  # missing areas filled
    assert len(result["strengths"]) == 2


def test_overall_is_computed_from_weighted_scores():
    result = feedback.validate(raw(), TRANSCRIPT)
    # professionalism 5/5*20 + empathy 5/5*25 = 45
    assert result["overall"] == 45


def test_input_carries_personality_needs_but_no_ground_truth():
    session = game.start("stable_angina_01", seed=3)
    session.transcript = TRANSCRIPT
    payload = json.dumps(feedback.build_input(session))
    assert feedback.NEEDS[session.persona["archetype"]] in payload
    assert session.case["examiner_view"]["diagnosis"] not in payload
    assert "angina" not in payload.lower()


def test_no_feedback_without_a_conversation():
    session = game.start("stable_angina_01", seed=3)
    assert asyncio.run(feedback.communication_feedback(object(), session)) is None


def test_finish_returns_communication_feedback(monkeypatch):
    install_openai_mocks(monkeypatch)

    async def fake_feedback(_client, session):
        return feedback.validate(raw(), TRANSCRIPT)

    monkeypatch.setattr("vip.backend.app.main.feedback.communication_feedback", fake_feedback)
    body = client.post("/api/game/start", json={"case_id": "stable_angina_01"}, headers=ORIGIN).json()
    turn = client.post("/api/text-turn", headers=ORIGIN, json={
        "session_id": body["session_id"], "turn": 1, "text": "Hello, what brings you in?", "history": []})
    assert turn.status_code == 200
    session = game.get(body["session_id"])
    assert session.transcript[0]["student"] == "Hello, what brings you in?"     # raw words, no hidden state
    assert "<patient_state>" not in json.dumps(session.transcript)
    result = client.post("/api/game/finish", headers=ORIGIN,
                         json={"session_id": body["session_id"], "diagnosis": "angina"}).json()
    assert result["communication"]["overall"] == 45
    assert len(result["communication"]["dimensions"]) == 5
