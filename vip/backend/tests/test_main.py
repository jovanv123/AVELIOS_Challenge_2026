import base64
import io
import json
import wave

from fastapi.testclient import TestClient

from vip.backend.app.main import (
    PATIENT_RESPONSE_SCHEMA,
    SPEECH_ANALYSIS_SCHEMA,
    app,
    function_parameters,
)

client = TestClient(app)
LOCAL_ORIGIN = "http://localhost:8000"
SESSION_ID = "session-1"
STUDENT_TEXT = "How are you feeling?"
PATIENT_TEXT = "I have been feeling a little worried."


def make_wav() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def make_analysis(start_ms: int = 1000, end_ms: int = 2000) -> dict:
    return {
        "schema_version": "vip.speech-turn-analysis.v1",
        "session_id": SESSION_ID,
        "turn": 1,
        "text": STUDENT_TEXT,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "language_observations": {
            "directness": {"rating": "4", "confidence": 0.9},
            "question_style": "open",
            "rapport_language": ["warm"],
            "clarity": "clear",
            "jargon": "none",
            "evidence": [{"quote": "How are you feeling?", "observation": "Open question."}],
        },
        "audio_observations": {
            "available": True,
            "intonation": "varied",
            "pace": "moderate",
            "pauses": "natural",
            "vocal_energy": "moderate",
            "perceived_warmth": "high",
            "confidence": 0.85,
            "evidence": [{"observation": "Warm vocal tone"}],
        },
    }


def make_patient_response() -> dict:
    return {
        "text": PATIENT_TEXT,
        "emotion": "concerned",
        "voice_style": "worried",
    }


def voice_turn_lines(response) -> list[dict]:
    """The NDJSON lines of a voice turn: transcript first, then the result (or an error)."""
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def assert_all_object_properties_required(schema: dict | list) -> None:
    if isinstance(schema, list):
        for item in schema:
            assert_all_object_properties_required(item)
    elif isinstance(schema, dict):
        if "type" in schema:
            assert isinstance(schema["type"], str)
        if schema.get("type") == "object":
            properties = schema.get("properties", {})
            assert set(schema.get("required", [])) == set(properties)
        for value in schema.values():
            assert_all_object_properties_required(value)


def install_openai_mocks(monkeypatch, *, analysis: dict | None = None):
    calls = []
    speech_calls = []
    analysis = analysis or make_analysis()

    class FakeFunction:
        def __init__(self, name: str, arguments: dict) -> None:
            self.name = name
            self.arguments = json.dumps(arguments)

    class FakeToolCall:
        def __init__(self, name: str, arguments: dict) -> None:
            self.function = FakeFunction(name, arguments)

    class FakeMessage:
        def __init__(self, name: str, arguments: dict) -> None:
            self.tool_calls = [FakeToolCall(name, arguments)]

    class FakeChoice:
        def __init__(self, name: str, arguments: dict) -> None:
            self.message = FakeMessage(name, arguments)

    class FakeCompletion:
        def __init__(self, name: str, arguments: dict) -> None:
            self.choices = [FakeChoice(name, arguments)]

    class FakeCompletions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            if kwargs["model"] == "gpt-audio-1.5":
                return FakeCompletion("speech_turn_analysis", analysis)
            return FakeCompletion("patient_response", make_patient_response())

    class FakeSpeech:
        async def create(self, **kwargs):
            speech_calls.append(kwargs)
            return type("SpeechResponse", (), {"content": b"fake-mp3"})()

    class FakeTranscriptions:
        async def create(self, **kwargs):
            speech_calls.append({"transcription": kwargs})
            return type("Transcription", (), {"text": analysis["text"]})()

    class FakeOpenAIClient:
        def __init__(self, *, api_key: str) -> None:
            assert api_key == "test-key"
            self.chat = type(
                "Chat",
                (),
                {"completions": FakeCompletions()},
            )()
            self.audio = type(
                "Audio",
                (),
                {"speech": FakeSpeech(), "transcriptions": FakeTranscriptions()},
            )()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            return None

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("vip.backend.app.main.AsyncOpenAI", FakeOpenAIClient)
    return calls, speech_calls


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
    assert sorted(call["model"] for call in calls) == ["gpt-4.1-mini", "gpt-audio-1.5"]
    analysis_call = next(call for call in calls if call["model"] == "gpt-audio-1.5")
    patient_call = next(call for call in calls if call["model"] == "gpt-4.1-mini")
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
    assert [call["model"] for call in calls] == ["gpt-4.1-mini"]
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
