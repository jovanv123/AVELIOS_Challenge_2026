"""The voice app with a real case + persona (game sessions), using Luka's OpenAI mocks."""

import json

from vip.backend import game
from vip.backend.tests.test_main import LOCAL_ORIGIN, client, install_openai_mocks, make_analysis, make_wav

ORIGIN = {"origin": LOCAL_ORIGIN}


def start(case_id="stable_angina_01"):
    response = client.post("/api/game/start", json={"case_id": case_id}, headers=ORIGIN)
    assert response.status_code == 200
    return response.json()


def test_start_returns_only_what_a_student_sees():
    body = start()
    assert set(body) == {"session_id", "name", "age", "sex", "complaint", "actions"}
    session = game.get(body["session_id"])
    assert session.case["examiner_view"]["diagnosis"].lower() not in json.dumps(body).lower()


def test_game_endpoints_check_origin_and_session():
    assert client.post("/api/game/start", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    missing = client.post("/api/game/exam", json={"session_id": "nope", "action": "x0"}, headers=ORIGIN)
    assert missing.status_code == 404


def test_exam_and_finish():
    body = start("stable_angina")
    action = body["actions"][0]
    exam = client.post("/api/game/exam", json={"session_id": body["session_id"], "action": action["id"]}, headers=ORIGIN)
    assert exam.status_code == 200 and exam.json()["spent"] == action["cost"] and exam.json()["result"]
    finish = client.post("/api/game/finish", json={"session_id": body["session_id"], "diagnosis": "stable angina"}, headers=ORIGIN)
    assert finish.json()["correct"] is True and finish.json()["spent"] == action["cost"]


def test_text_turn_in_a_game_uses_persona_prompt_and_voice(monkeypatch):
    calls, speech_calls = install_openai_mocks(monkeypatch)
    body = start()
    session = game.get(body["session_id"])
    response = client.post("/api/text-turn", headers=ORIGIN, json={
        "session_id": body["session_id"], "turn": 1, "text": "What brings you in today?", "history": []})
    assert response.status_code == 200

    system = calls[0]["messages"][0]["content"]
    assert session.persona["name"] in system                       # persona prompt, not the placeholder
    assert "No patient case is configured" not in system
    assert session.case["examiner_view"]["diagnosis"] not in system  # ground truth never sent
    user = json.loads(calls[0]["messages"][1]["content"])
    assert "<patient_state>" in user["latest_student_turn"]["text"]

    assert speech_calls[0]["voice"] == session.persona["voice"]["tts_voice"]
    assert "Voice of this patient" in speech_calls[0]["instructions"]
    patient = response.json()["patient"]
    assert patient["voice"] == session.persona["voice"]["tts_voice"]
    assert patient["face"] in {"calm", "uneasy", "worried", "annoyed", "angry"}
    assert session.turns == 1


def test_voice_turn_in_a_game_feeds_speech_analysis_into_mood(monkeypatch):
    body = start()
    analysis = {**make_analysis(1000, 1800), "session_id": body["session_id"]}  # warm, open question
    calls, _ = install_openai_mocks(monkeypatch, analysis=analysis)
    session = game.get(body["session_id"])
    before = session.state.anxiety
    response = client.post("/api/voice-turn", headers=ORIGIN, data={
        "session_id": body["session_id"], "turn": 1, "t_start_ms": 1000, "t_end_ms": 1800, "history_json": "[]",
    }, files={"audio": ("turn.wav", make_wav(), "audio/wav")})
    assert response.status_code == 200
    assert calls[0]["model"] == "gpt-audio-1.5"
    assert session.persona["name"] in calls[1]["messages"][0]["content"]
    assert session.state.turn == 1
    assert session.state.anxiety < before  # a warm voice calms the patient


def test_elevenlabs_tts_uses_patient_demographics_and_style(monkeypatch):
    install_openai_mocks(monkeypatch)
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-elevenlabs-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "fallback-voice")
    body = start("stable_angina_01")
    session = game.get(body["session_id"])
    session.persona["archetype"] = "chatty"
    age_band = "OLDER" if session.persona["age"] >= 55 else "YOUNGER"
    voice_key = f"ELEVENLABS_VOICE_ID_{session.persona['sex']}_{age_band}"
    monkeypatch.setenv(voice_key, "demographic-voice")
    calls = []

    class FakeResponse:
        content = b"elevenlabs-mp3"

        def raise_for_status(self):
            return None

    class FakeHttpClient:
        def __init__(self, *, timeout):
            assert timeout == 30.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            calls.append({"url": url, **kwargs})
            return FakeResponse()

    monkeypatch.setattr("vip.backend.app.main.httpx.AsyncClient", FakeHttpClient)
    response = client.post(
        "/api/text-turn",
        headers=ORIGIN,
        json={
            "session_id": body["session_id"],
            "turn": 1,
            "text": "What brings you in today?",
            "history": [],
        },
    )

    assert response.status_code == 200
    assert response.json()["patient"]["voice"] == "demographic-voice"
    assert response.json()["patient"]["audio_base64"] == "ZWxldmVubGFicy1tcDM="
    assert calls[0]["url"].endswith("/demographic-voice")
    assert calls[0]["headers"] == {"xi-api-key": "test-elevenlabs-key"}
    assert calls[0]["params"] == {"output_format": "mp3_44100_128"}
    assert calls[0]["json"]["text"] == response.json()["patient"]["text"]
    settings = calls[0]["json"]["voice_settings"]
    assert settings["speed"] == session.persona["voice"]["rate"]
    assert settings["stability"] == 0.32
    assert settings["style"] == 0.38
