"""Shared fakes for the API tests: a TestClient, WAV/analysis builders and OpenAI mocks."""

import base64
import io
import json
import wave

from fastapi.testclient import TestClient

from vip.api.main import app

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
    monkeypatch.setattr("vip.pipeline.openai_client.AsyncOpenAI", FakeOpenAIClient)
    return calls, speech_calls
