import base64
import io
import json
import wave

from tests.api.fakes import (
    client,
    LOCAL_ORIGIN,
    SESSION_ID,
    STUDENT_TEXT,
    PATIENT_TEXT,
    make_wav,
    voice_turn_lines,
    assert_all_object_properties_required,
    install_openai_mocks,
)
from vip.pipeline.openai_client import function_parameters
from vip.pipeline.patient_reply import PATIENT_RESPONSE_SCHEMA
from vip.pipeline.speech import SPEECH_ANALYSIS_SCHEMA


def test_health_check() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openai_function_schemas_require_every_object_property() -> None:
    for schema in (SPEECH_ANALYSIS_SCHEMA, PATIENT_RESPONSE_SCHEMA):
        assert_all_object_properties_required(function_parameters(schema))


def test_voice_turn_rejects_untrusted_origin(monkeypatch) -> None:
    monkeypatch.delenv("APP_ALLOWED_ORIGINS", raising=False)
    response = client.post(
        "/api/voice-turn",
        data={
            "session_id": SESSION_ID,
            "turn": "1",
            "t_start_ms": "1000",
            "t_end_ms": "2000",
        },
        files={"audio": ("turn.wav", make_wav(), "audio/wav")},
        headers={"origin": "https://untrusted.example"},
    )

    assert response.status_code == 403


def test_voice_turn_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = client.post(
        "/api/voice-turn",
        data={
            "session_id": SESSION_ID,
            "turn": "1",
            "t_start_ms": "1000",
            "t_end_ms": "2000",
        },
        files={"audio": ("turn.wav", make_wav(), "audio/wav")},
        headers={"origin": LOCAL_ORIGIN},
    )

    assert response.status_code == 503
    assert "OPENAI_API_KEY" in response.json()["detail"]


def test_voice_turn_rejects_malformed_audio() -> None:
    response = client.post(
        "/api/voice-turn",
        data={
            "session_id": SESSION_ID,
            "turn": "1",
            "t_start_ms": "1000",
            "t_end_ms": "2000",
        },
        files={"audio": ("turn.wav", b"not a wav file", "audio/wav")},
        headers={"origin": LOCAL_ORIGIN},
    )

    assert response.status_code == 415


def test_voice_turn_analyzes_patient_and_speaks_with_returned_style(monkeypatch) -> None:
    wav_data = make_wav()
    calls, speech_calls = install_openai_mocks(monkeypatch)
    response = client.post(
        "/api/voice-turn",
        data={
            "session_id": SESSION_ID,
            "turn": "1",
            "t_start_ms": "1000",
            "t_end_ms": "2000",
            "history_json": "[]",
        },
        files={"audio": ("turn.wav", wav_data, "audio/wav")},
        headers={"origin": LOCAL_ORIGIN},
    )

    assert response.status_code == 200
    transcript, final = voice_turn_lines(response)
    assert transcript == {"type": "transcript", "text": STUDENT_TEXT,
                          "latency_ms": {"transcription": transcript["latency_ms"]["transcription"]}}
    assert final["type"] == "result"
    result = final["result"]
    assert result["student"]["text"] == STUDENT_TEXT
    assert result["student"]["speech_analysis"]["audio_observations"]["pace"] == "moderate"
    assert result["student"]["speech_analysis"]["language_observations"]["directness"]["rating"] == 4
    assert result["patient"]["text"] == PATIENT_TEXT
    assert result["patient"]["emotion"] == "concerned"
    assert result["patient"]["voice_style"] == "worried"
    assert result["patient"]["voice"] == "marin"
    assert result["patient"]["audio_base64"] == base64.b64encode(b"fake-mp3").decode()
    # transcription and voice analysis run side by side, so the call order is not fixed
    assert sorted(call["model"] for call in calls) == ["gpt-4.1", "gpt-audio-1.5"]
    analysis_call = next(call for call in calls if call["model"] == "gpt-audio-1.5")
    patient_call = next(call for call in calls if call["model"] == "gpt-4.1")
    transcription = next(call["transcription"] for call in speech_calls if "transcription" in call)
    assert transcription["model"] == "gpt-4o-mini-transcribe"
    assert transcription["file"][1] == wav_data
    speech_calls = [call for call in speech_calls if "transcription" not in call]

    audio_message = analysis_call["messages"][1]["content"][1]["input_audio"]
    assert audio_message == {
        "data": base64.b64encode(wav_data).decode("ascii"),
        "format": "wav",
    }
    patient_context = json.loads(patient_call["messages"][1]["content"])
    assert patient_context["latest_student_turn"]["text"] == STUDENT_TEXT
    # the voice analysis no longer holds up the reply: it shapes the patient from the next turn
    assert patient_context["latest_student_turn"]["speech_analysis"] is None
    assert speech_calls[0]["model"] == "gpt-4o-mini-tts"
    assert speech_calls[0]["voice"] == "marin"
    assert speech_calls[0]["instructions"] == (
        "Convey a concerned emotion. "
        "Sound concerned and slightly worried, without becoming dramatic."
    )


def test_text_turn_still_uses_patient_and_tts_models(monkeypatch) -> None:
    calls, speech_calls = install_openai_mocks(monkeypatch)
    response = client.post(
        "/api/text-turn",
        json={
            "session_id": SESSION_ID,
            "turn": 1,
            "text": STUDENT_TEXT,
            "history": [],
        },
        headers={"origin": LOCAL_ORIGIN},
    )

    assert response.status_code == 200
    assert response.json()["student"]["speech_analysis"] is None
    assert response.json()["patient"]["text"] == PATIENT_TEXT
    assert [call["model"] for call in calls] == ["gpt-4.1"]
    assert speech_calls[0]["input"] == PATIENT_TEXT


def test_elevenlabs_tts_requires_its_server_api_key(monkeypatch) -> None:
    install_openai_mocks(monkeypatch)
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "configured-voice")

    response = client.post(
        "/api/text-turn",
        json={
            "session_id": SESSION_ID,
            "turn": 1,
            "text": STUDENT_TEXT,
            "history": [],
        },
        headers={"origin": LOCAL_ORIGIN},
    )

    assert response.status_code == 503
    assert "ELEVENLABS_API_KEY" in response.json()["detail"]
