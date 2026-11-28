from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import os
import time
import wave
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError, field_validator

from vip.backend import feedback, game
from vip.backend.game import daily
from vip.backend.game import showcase
from vip.backend.paths import PRACTICE_GAMES_FILE
from vip.backend.patient.prompt import build_patient_prompt
from vip.backend.patient.voice import turn_delivery

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
GRADING_DIR = Path(__file__).resolve().parents[1] / "grading"
MAX_AUDIO_BYTES = 4 * 1024 * 1024
MAX_AUDIO_SECONDS = 30
MAX_TEXT_CHARS = 4000
MAX_HISTORY_TURNS = 30  # messages the patient model sees; older ones are dropped (facts said stay via state)
MAX_HISTORY_ACCEPTED = 1000  # hard cap on what a request may carry; anything up to this is trimmed, not rejected
DEFAULT_ALLOWED_ORIGINS = "http://localhost:8000,http://127.0.0.1:8000"
SPEECH_ANALYSIS_SCHEMA = json.loads(
    (GRADING_DIR / "speech_turn_analysis.schema.json").read_text(encoding="utf-8")
)
SPEECH_ANALYSIS_PROMPT = (
    GRADING_DIR / "speech_turn_analysis_prompt.txt"
).read_text(encoding="utf-8")
PATIENT_RESPONSE_SCHEMA = json.loads(
    (GRADING_DIR / "patient_response.schema.json").read_text(encoding="utf-8")
)
PATIENT_RESPONSE_PROMPT = (
    GRADING_DIR / "patient_response_prompt.txt"
).read_text(encoding="utf-8")
# Used when the session is a game session with a real case + persona (vip/backend/game).
PATIENT_CASE_RESPONSE_PROMPT = (
    GRADING_DIR / "patient_case_response_prompt.txt"
).read_text(encoding="utf-8")
DEFAULT_PATIENT_INSTRUCTIONS = (
    "You are a standardized patient in a medical history interview. "
    "Speak naturally and briefly. Do not invent symptoms, medical history, "
    "or a diagnosis. Only disclose facts supplied in the patient case "
    "instructions. No patient case is configured yet; say so rather than "
    "pretending to have a medical history."
)
VOICE_STYLE_INSTRUCTIONS = {
    "calm": "Speak calmly and naturally, with an even pace.",
    "hesitant": "Speak naturally with mild hesitation and a few thoughtful pauses.",
    "worried": "Sound concerned and slightly worried, without becoming dramatic.",
    "frustrated": "Sound mildly frustrated, while remaining conversational.",
    "soft": "Speak softly and gently, with a measured pace.",
    "matter_of_fact": "Speak plainly and matter-of-factly at a natural pace.",
    "warm": "Sound warm and open, with a natural conversational pace.",
    "upbeat": "Sound lightly upbeat, without exaggerating the emotion.",
}
ELEVENLABS_STABILITY_BY_STYLE = {
    "calm": 0.7,
    "hesitant": 0.48,
    "worried": 0.32,
    "frustrated": 0.35,
    "soft": 0.72,
    "matter_of_fact": 0.78,
    "warm": 0.56,
    "upbeat": 0.42,
}
ELEVENLABS_STYLE_BY_ARCHETYPE = {
    "anxious": 0.3,
    "chatty": 0.38,
    "downplayer": 0.14,
    "stoic": 0.08,
    "irritable": 0.34,
    "embarrassed": 0.18,
    "researcher": 0.12,
}
ELEVENLABS_STYLE_BY_RESPONSE = {
    "calm": 0.08,
    "hesitant": 0.2,
    "worried": 0.3,
    "frustrated": 0.34,
    "soft": 0.08,
    "matter_of_fact": 0.05,
    "warm": 0.2,
    "upbeat": 0.28,
}

app = FastAPI(title="Virtual Interview Patient")
class FrontendFiles(StaticFiles):
    """Frontend assets that browsers must revalidate on every load (cheap 304 via ETag).

    Without this a browser keeps an old app.js or audio worklet after an update, and an old
    worklet paired with new page code breaks push-to-talk.
    """

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount(
    "/static",
    FrontendFiles(directory=FRONTEND_DIR),
    name="static",
)


class ConversationTurn(BaseModel):
    speaker: Literal["student", "patient"]
    text: str = Field(max_length=MAX_TEXT_CHARS)
    speech_analysis: dict | None = None
    response_metadata: dict | None = None


class TextTurnRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    turn: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    t_start_ms: int | None = Field(default=None, ge=0)
    t_end_ms: int | None = Field(default=None, ge=0)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=MAX_HISTORY_ACCEPTED)

    @field_validator("history")
    @classmethod
    def keep_recent_history(cls, history: list[ConversationTurn]) -> list[ConversationTurn]:
        return history[-MAX_HISTORY_TURNS:]


class GameStartRequest(BaseModel):
    case_id: str | None = Field(default=None, max_length=128)
    practice: bool = False  # after today's game: play another one that doesn't count


class GameExamRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=32)


class GameInterruptRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    turn: int = Field(ge=0)
    spoken_chars: int = Field(ge=0, le=MAX_TEXT_CHARS)


class SessionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class GameFinishRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    diagnosis: str = Field(min_length=1, max_length=500)


class GameStatisticsRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


def device_identifier(request: Request) -> str:
    value = request.headers.get("x-device-id", "")
    try:
        return str(UUID(value))
    except ValueError as error:
        raise HTTPException(status_code=422, detail="A valid device identifier is required") from error


def practice_player(device_id: str, session: game.GameSession) -> str:
    """Each practice run counts as its own player, so several runs a day compare with each other."""
    return f"{device_id}:{session.token}"


def allowed_origins() -> set[str]:
    configured = os.getenv("APP_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    return {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}


def require_allowed_origin(request: Request) -> None:
    origin = request.headers.get("origin", "").rstrip("/")
    if origin not in allowed_origins():
        raise HTTPException(status_code=403, detail="Unexpected request origin")


def parse_tool_output(response: object, tool_name: str, error_detail: str) -> dict:
    choices = getattr(response, "choices", None)
    tool_calls = choices[0].message.tool_calls if choices else None
    if not tool_calls:
        logger.error("OpenAI did not return the required %s tool call", tool_name)
        raise HTTPException(status_code=502, detail=error_detail)

    tool_call = next(
        (
            call
            for call in tool_calls
            if call.function.name == tool_name
        ),
        None,
    )
    if tool_call is None:
        logger.error("OpenAI returned an unexpected tool call")
        raise HTTPException(status_code=502, detail=error_detail)

    try:
        result = json.loads(tool_call.function.arguments)
    except json.JSONDecodeError as error:
        logger.exception("OpenAI returned invalid JSON in %s", tool_name)
        raise HTTPException(status_code=502, detail=error_detail) from error
    if not isinstance(result, dict):
        logger.error("OpenAI returned a non-object from %s", tool_name)
        raise HTTPException(status_code=502, detail=error_detail)
    return result


def function_parameters(schema: dict) -> dict:
    return {
        key: value
        for key, value in schema.items()
        if key not in {"$schema", "title", "description"}
    }


def normalize_speech_analysis_rating(analysis: dict) -> dict:
    language = analysis.get("language_observations")
    directness = language.get("directness") if isinstance(language, dict) else None
    rating = directness.get("rating") if isinstance(directness, dict) else None
    if isinstance(rating, str) and rating in {"0", "1", "2", "3", "4", "5"}:
        directness["rating"] = int(rating)
    return analysis


def validate_speech_analysis(
    analysis: dict,
    session_id: str,
    turn: int,
    start_ms: int,
    end_ms: int,
) -> None:
    audio = analysis.get("audio_observations")
    language = analysis.get("language_observations")
    directness = language.get("directness") if isinstance(language, dict) else None
    rating = directness.get("rating") if isinstance(directness, dict) else None
    confidence = directness.get("confidence") if isinstance(directness, dict) else None
    audio_confidence = audio.get("confidence") if isinstance(audio, dict) else None
    if (
        analysis.get("schema_version") != "vip.speech-turn-analysis.v1"
        or analysis.get("session_id") != session_id
        or analysis.get("turn") != turn
        or analysis.get("start_ms") != start_ms
        or analysis.get("end_ms") != end_ms
        or not isinstance(analysis.get("text"), str)
        or not analysis["text"].strip()
        or not isinstance(audio, dict)
        or audio.get("available") is not True
        or not isinstance(language, dict)
        or not isinstance(directness, dict)
        or not isinstance(rating, int)
        or not 0 <= rating <= 5
        or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
        or not isinstance(audio_confidence, (int, float))
        or not 0 <= audio_confidence <= 1
    ):
        logger.error("OpenAI returned invalid speech analysis metadata")
        raise HTTPException(
            status_code=502,
            detail="OpenAI returned speech analysis with an invalid session contract",
        )


def validate_patient_response(response: dict) -> dict:
    if (
        not isinstance(response.get("text"), str)
        or not response["text"].strip()
        or response.get("emotion") not in PATIENT_RESPONSE_SCHEMA["properties"]["emotion"]["enum"]
        or response.get("voice_style")
        not in PATIENT_RESPONSE_SCHEMA["properties"]["voice_style"]["enum"]
    ):
        logger.error("OpenAI returned invalid patient response metadata")
        raise HTTPException(
            status_code=502,
            detail="OpenAI returned an invalid patient response",
        )
    return response


_openai_client: tuple[type, str, AsyncOpenAI] | None = None
# Background voice-analysis tasks, kept referenced until they finish.
_background: set[asyncio.Task] = set()
# How long a finished reply waits for the voice analysis before going out without it. None: a late
# analysis is applied in the background and still moves the mood for the next turn, and nothing on
# screen shows it, so waiting only delayed every reply (it cost 0.25 s a turn).
ANALYSIS_GRACE_SECONDS = 0.0


@asynccontextmanager
async def shared_openai(api_key: str) -> AsyncIterator[AsyncOpenAI]:
    """One long-lived client, so turns reuse its open HTTPS connections instead of a new handshake."""
    global _openai_client
    if _openai_client is None or _openai_client[0] is not AsyncOpenAI or _openai_client[1] != api_key:
        _openai_client = (AsyncOpenAI, api_key, AsyncOpenAI(api_key=api_key))
    yield _openai_client[2]


async def transcribe_student_audio(client: AsyncOpenAI, audio_bytes: bytes) -> str:
    """Plain speech-to-text: much faster than the full voice analysis, so the patient can start sooner."""
    try:
        transcription = await client.audio.transcriptions.create(
            model=os.getenv("OPENAI_TRANSCRIBE_MODEL", "gpt-4o-mini-transcribe"),
            file=("turn.wav", audio_bytes, "audio/wav"),
            language="en",
        )
    except APIError as error:
        logger.exception("OpenAI transcription failed")
        raise HTTPException(
            status_code=502,
            detail=f"OpenAI transcription failed (HTTP {error.status_code or 502})",
        ) from error
    return (transcription.text or "").strip()


async def analyze_student_audio(
    client: AsyncOpenAI,
    audio_bytes: bytes,
    session_id: str,
    turn: int,
    start_ms: int,
    end_ms: int,
) -> dict:
    analysis_input = {
        "session_id": session_id,
        "turn": turn,
        "start_ms": start_ms,
        "end_ms": end_ms,
    }
    try:
        completion = await client.chat.completions.create(
            model=os.getenv("OPENAI_AUDIO_ANALYSIS_MODEL", "gpt-audio-1.5"),
            modalities=["text"],
            store=False,
            messages=[
                {"role": "system", "content": SPEECH_ANALYSIS_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(analysis_input, ensure_ascii=False),
                        },
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": base64.b64encode(audio_bytes).decode("ascii"),
                                "format": "wav",
                            },
                        },
                    ],
                },
            ],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "speech_turn_analysis",
                        "description": "Transcribe one student turn and report grounded voice observations.",
                        "parameters": function_parameters(SPEECH_ANALYSIS_SCHEMA),
                        "strict": True,
                    },
                }
            ],
            tool_choice={
                "type": "function",
                "function": {"name": "speech_turn_analysis"},
            },
        )
    except APIError as error:
        logger.exception("OpenAI student speech analysis failed")
        raise HTTPException(
            status_code=502,
            detail=f"OpenAI speech analysis failed (HTTP {error.status_code or 502})",
        ) from error

    analysis = parse_tool_output(
        completion,
        "speech_turn_analysis",
        "OpenAI did not return structured speech analysis",
    )
    normalize_speech_analysis_rating(analysis)
    validate_speech_analysis(analysis, session_id, turn, start_ms, end_ms)
    return analysis


def patient_reasoning(model: str) -> dict[str, str]:
    """GPT-5-family models think before answering, which costs latency; a patient reply needs no
    deliberation, so reasoning is off unless OPENAI_PATIENT_REASONING says otherwise."""
    if not model.startswith(("gpt-5", "o")):
        return {}
    return {"reasoning_effort": os.getenv("OPENAI_PATIENT_REASONING", "none")}


async def generate_patient_response(
    client: AsyncOpenAI,
    session_id: str,
    turn: int,
    student_text: str,
    speech_analysis: dict | None,
    history: list[ConversationTurn],
    session: game.GameSession | None = None,
) -> dict:
    response_schema = PATIENT_RESPONSE_SCHEMA
    if session is not None:
        # Real patient: persona + case facts; the turn carries the live mood/voice state.
        system_prompt = (
            build_patient_prompt(session.persona, session.case["patient_view"])
            + "\n\n" + PATIENT_CASE_RESPONSE_PROMPT
            + (showcase.RESPONSE_PROMPT if showcase.enabled() else "")
        )
        # The reply also tags which case facts it revealed, for the clue highlight and score.
        response_schema = {
            **PATIENT_RESPONSE_SCHEMA,
            "required": [*PATIENT_RESPONSE_SCHEMA["required"], "clues", "volunteered"],
            "properties": {
                **PATIENT_RESPONSE_SCHEMA["properties"],
                "clues": game.clues.schema(session.case["patient_view"]),
                # The model's veto on the offered afterthought: true only if it actually said it.
                "volunteered": {"type": "boolean"},
            },
        }
        if showcase.enabled():
            # Demo only: the patient's unspoken thought and what it played down this turn.
            held = showcase.RESPONSE_PROPERTIES["held_back"]
            fact_ids = response_schema["properties"]["clues"]["items"]["properties"]["fact_id"]
            response_schema["required"] = [*response_schema["required"], "inner_thought", "held_back"]
            response_schema["properties"] = {
                **response_schema["properties"],
                "inner_thought": showcase.RESPONSE_PROPERTIES["inner_thought"],
                "held_back": {**held, "items": {**held["items"], "properties": {
                    **held["items"]["properties"], "fact_id": fact_ids}}},
            }
        student_text = session.state.wrap_student_turn(student_text, speech_analysis)
        session.turns += 1
    else:
        system_prompt = f"{DEFAULT_PATIENT_INSTRUCTIONS}\n\n{PATIENT_RESPONSE_PROMPT}"
    patient_model = os.getenv("OPENAI_PATIENT_MODEL", "gpt-4.1")  # fastest model that got every test right
    patient_input = {
        "session_id": session_id,
        "turn": turn,
        "conversation_history": [entry.model_dump() for entry in history],
        "latest_student_turn": {
            "text": student_text,
            "speech_analysis": speech_analysis,
        },
    }
    try:
        completion = await client.chat.completions.create(
            model=patient_model,
            **patient_reasoning(patient_model),
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": json.dumps(patient_input, ensure_ascii=False),
                },
            ],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "patient_response",
                        "description": "Return patient dialogue and the delivery metadata for TTS.",
                        "parameters": function_parameters(response_schema),
                        "strict": True,
                    },
                }
            ],
            tool_choice={
                "type": "function",
                "function": {"name": "patient_response"},
            },
        )
    except APIError as error:
        logger.exception("OpenAI patient response generation failed")
        raise HTTPException(
            status_code=502,
            detail=f"OpenAI patient response failed (HTTP {error.status_code or 502})",
        ) from error

    response = parse_tool_output(
        completion,
        "patient_response",
        "OpenAI did not return a structured patient response",
    )
    return validate_patient_response(response)


def default_voice() -> str:
    return os.getenv("OPENAI_TTS_VOICE", "marin")


def speech_instructions(patient_response: dict, session: game.GameSession | None) -> str:
    instructions = (
        f"Convey a {patient_response['emotion']} emotion. "
        f"{VOICE_STYLE_INSTRUCTIONS[patient_response['voice_style']]}"
    )
    if session is not None:
        voice = session.persona.get("voice") or {}
        persona_delivery = " ".join([*voice.get("delivery", []), *voice.get("presentation", [])])
        instructions += (
            f" Voice of this patient: {persona_delivery}"
            f" Right now: {turn_delivery(session.state.mood_text())}."
        )
    return instructions


def elevenlabs_voice_id(session: game.GameSession | None) -> str:
    if session is not None:
        persona = session.persona
        sex = persona.get("sex")
        age = persona.get("age")
        if sex in {"M", "F"} and isinstance(age, int) and not isinstance(age, bool):
            age_band = "OLDER" if age >= 55 else "YOUNGER"
            voice_id = os.getenv(f"ELEVENLABS_VOICE_ID_{sex}_{age_band}", "").strip()
            if voice_id:
                return voice_id
    return os.getenv("ELEVENLABS_VOICE_ID", "").strip()


def elevenlabs_voice_settings(
    patient_response: dict,
    session: game.GameSession | None,
) -> dict[str, float | bool]:
    voice_style = patient_response["voice_style"]
    persona = session.persona if session is not None else {}
    archetype = persona.get("archetype")
    persona_voice = persona.get("voice") or {}
    rate = persona_voice.get("rate", 1.0)
    speed = (
        min(max(float(rate), 0.7), 1.2)
        if isinstance(rate, (int, float)) and not isinstance(rate, bool)
        else 1.0
    )
    return {
        "stability": ELEVENLABS_STABILITY_BY_STYLE[voice_style],
        "similarity_boost": 0.75,
        "style": max(
            ELEVENLABS_STYLE_BY_ARCHETYPE.get(archetype, 0.0),
            ELEVENLABS_STYLE_BY_RESPONSE[voice_style],
        ),
        "use_speaker_boost": True,
        "speed": speed,
    }


# Eleven v3/v4 act out a leading [tag] instead of reading it. The tag comes from the reply's emotion
# (which follows the mood engine, see SessionState.tune_delivery); a neutral reply uses its voice
# style, and a plain calm one gets no tag. Only the voice gets it: the transcript stays clean.
ELEVENLABS_TAG_MODELS = ("eleven_v3", "eleven_v4")
ELEVENLABS_EMOTION_TAGS = {
    "anxious": "nervously", "concerned": "worried", "irritated": "annoyed", "sad": "sadly",
    "relieved": "relieved", "curious": "curious", "reassured": "reassured",
}
ELEVENLABS_STYLE_TAGS = {
    "hesitant": "hesitantly", "worried": "worried", "frustrated": "frustrated", "soft": "softly",
    "warm": "warmly", "upbeat": "cheerfully",
}


def elevenlabs_text(patient_response: dict, model_id: str) -> str:
    text = patient_response["text"]
    if not model_id.startswith(ELEVENLABS_TAG_MODELS):
        return text
    tag = (ELEVENLABS_EMOTION_TAGS.get(patient_response.get("emotion"))
           or ELEVENLABS_STYLE_TAGS.get(patient_response.get("voice_style")))
    return f"[{tag}] {text}" if tag else text


async def synthesize_with_elevenlabs(
    patient_response: dict,
    session: game.GameSession | None,
) -> tuple[bytes, str]:
    api_key = os.getenv("ELEVENLABS_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set ELEVENLABS_API_KEY in the server environment",
        )
    voice_id = elevenlabs_voice_id(session)
    if not voice_id:
        raise HTTPException(
            status_code=503,
            detail="Set an ElevenLabs voice ID for this patient or ELEVENLABS_VOICE_ID",
        )

    url = f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}"
    model_id = os.getenv("ELEVENLABS_TTS_MODEL", "eleven_v4_turbo")
    payload = {
        "text": elevenlabs_text(patient_response, model_id),
        "model_id": model_id,
        "voice_settings": elevenlabs_voice_settings(patient_response, session),
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as http_client:
            response = await http_client.post(
                url,
                params={"output_format": "mp3_44100_128"},
                headers={"xi-api-key": api_key},
                json=payload,
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as error:
        status_code = error.response.status_code
        logger.warning("ElevenLabs speech synthesis failed with HTTP %s", status_code)
        raise HTTPException(
            status_code=502,
            detail=f"ElevenLabs patient speech failed (HTTP {status_code})",
        ) from error
    except httpx.RequestError as error:
        logger.exception("Could not reach ElevenLabs for patient speech")
        raise HTTPException(
            status_code=502,
            detail="Unable to reach ElevenLabs for patient speech",
        ) from error

    if not response.content:
        logger.error("ElevenLabs returned an empty patient speech response")
        raise HTTPException(status_code=502, detail="ElevenLabs returned empty patient audio")
    return response.content, voice_id


async def synthesize_patient_response(
    client: AsyncOpenAI,
    patient_response: dict,
    session: game.GameSession | None = None,
) -> tuple[bytes, str]:
    """Returns (mp3 bytes, voice used). Game patients use their own voice, falling back to the default."""
    provider = os.getenv("TTS_PROVIDER", "openai").strip().lower()
    if provider == "elevenlabs":
        return await synthesize_with_elevenlabs(patient_response, session)
    if provider != "openai":
        raise HTTPException(status_code=500, detail="TTS_PROVIDER must be 'openai' or 'elevenlabs'")

    persona_voice = ((session.persona.get("voice") or {}).get("tts_voice") if session else None)
    voices = [v for v in (persona_voice, default_voice()) if v]
    voices = list(dict.fromkeys(voices))
    last_error: APIError | None = None
    for voice in voices:
        try:
            audio_response = await client.audio.speech.create(
                model=os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
                voice=voice,
                input=patient_response["text"],
                instructions=speech_instructions(patient_response, session),
                response_format="mp3",
            )
            return audio_response.content, voice
        except APIError as error:
            last_error = error
            logger.warning("OpenAI speech synthesis failed with voice %s", voice)
    logger.error("OpenAI patient speech synthesis failed")
    raise HTTPException(
        status_code=502,
        detail=f"OpenAI patient speech failed (HTTP {getattr(last_error, 'status_code', None) or 502})",
    ) from last_error


async def read_and_validate_wav(audio: UploadFile) -> bytes:
    audio_bytes = await audio.read(MAX_AUDIO_BYTES + 1)
    await audio.close()
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Speech audio is too large")
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as wav_file:
            if (
                wav_file.getnchannels() != 1
                or wav_file.getsampwidth() != 2
                or not 8000 <= wav_file.getframerate() <= 96000
                or not 0 < wav_file.getnframes() <= wav_file.getframerate() * MAX_AUDIO_SECONDS
            ):
                raise HTTPException(
                    status_code=415,
                    detail="Expected mono PCM WAV audio under 30 seconds",
                )
    except (wave.Error, EOFError) as error:
        raise HTTPException(status_code=415, detail="Expected a valid PCM WAV recording") from error
    return audio_bytes


def parse_history(history_json: str) -> list[ConversationTurn]:
    try:
        values = json.loads(history_json)
        if not isinstance(values, list) or len(values) > MAX_HISTORY_ACCEPTED:
            raise ValueError(f"Conversation history must be a list of at most {MAX_HISTORY_ACCEPTED} turns")
        return [ConversationTurn.model_validate(value) for value in values[-MAX_HISTORY_TURNS:]]
    except (json.JSONDecodeError, ValidationError, ValueError) as error:
        raise HTTPException(status_code=422, detail="Invalid conversation history") from error


async def build_turn_result(
    client: AsyncOpenAI,
    session_id: str,
    turn: int,
    student_text: str,
    speech_analysis: dict | None,
    history: list[ConversationTurn],
) -> dict:
    session = game.get(session_id)  # None for plain sessions without a case
    patient_started = time.perf_counter()
    patient_response = await generate_patient_response(
        client,
        session_id,
        turn,
        student_text,
        speech_analysis,
        history,
        session,
    )
    patient_llm_ms = round((time.perf_counter() - patient_started) * 1000)
    if session:
        patient_response = session.state.tune_delivery(patient_response)  # emotion follows the mood
    tts_started = time.perf_counter()
    audio_bytes, voice_used = await synthesize_patient_response(client, patient_response, session)
    tts_ms = round((time.perf_counter() - tts_started) * 1000)
    offered = session.state.offered if session else None
    new_clues = (
        game.record_clues(session, patient_response["text"], patient_response.get("clues", []),
                          bool(patient_response.get("volunteered", False)), turn,
                          patient_response.get("held_back"))
        if session else []
    )
    if session and os.getenv("VIP_DEBUG_PATIENT") == "1":
        # Local testing only: what the hidden note offered and what the model did with it.
        print(f"\n--- turn {turn} | student: {student_text!r}\n"
              f"    patient: {patient_response['text']!r}\n"
              f"    clues: {[c.get('fact_id') for c in patient_response.get('clues', [])]}\n"
              f"    afterthought offered: {offered or '-'} | volunteered: {patient_response.get('volunteered')}"
              f" | next topic groups: {sorted(session.state.last_groups) or '-'}", flush=True)
    if session:
        game.record_turn(session, turn, student_text, speech_analysis,
                         patient_response["text"], patient_response["emotion"])
    under_the_hood = (showcase.turn(session, turn, patient_response, offered)
                      if session and showcase.enabled() else None)
    return {
        "schema_version": "vip.voice-turn.v1",
        "session_id": session_id,
        "turn": turn,
        "student": {
            "text": student_text,
            "speech_analysis": speech_analysis,
        },
        "patient": {
            "text": patient_response["text"],
            "emotion": patient_response["emotion"],
            "voice_style": patient_response["voice_style"],
            "voice": voice_used,
            "face": session.state.face() if session else None,
            "clues": new_clues,
            "audio_format": "audio/mpeg",
            "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
        },
        "latency_ms": {
            "patient_llm": patient_llm_ms,
            "tts": tts_ms,
        },
        **({"showcase": under_the_hood} if under_the_hood else {}),
    }


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/game/start")
async def game_start(request: Request, payload: GameStartRequest) -> JSONResponse:
    """Start a consultation with a hidden case and patient. Use the returned session_id for turns."""
    require_allowed_origin(request)
    device_id = device_identifier(request)
    try:
        daily_status = daily.status(device_id)
    except RuntimeError as error:
        logger.exception("Could not read local daily game status")
        raise HTTPException(status_code=500, detail="Daily game status is unavailable.") from error
    # One daily game per device; after it, practice games (and every showcase run) don't count.
    practice = showcase.enabled() or (daily_status["played_today"] and payload.practice)
    if daily_status["played_today"] and not practice:
        raise HTTPException(status_code=409, detail="Today's game is already complete. Come back tomorrow.")
    if showcase.enabled() and not payload.case_id:
        # first patient of the run: the scripted demo one; after that, normal random patients
        scenario, scripted = showcase.next_scenario()
        session = game.start(**scenario)
        session.showcase_scripted = scripted
    else:
        session = game.start(payload.case_id)
    session.device_id = device_id
    session.challenge_date = daily_status["challenge_date"]
    session.practice = practice
    content = {"session_id": session.token, **game.public(session)}
    if showcase.enabled():
        content["showcase"] = showcase.intro(session)
    return JSONResponse(content=content)


@app.post("/api/game/status")
async def game_status(request: Request) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    try:
        status = daily.status(device_id)
    except RuntimeError as error:
        logger.exception("Could not read local daily game status")
        raise HTTPException(status_code=500, detail="Daily game status is unavailable.") from error
    if showcase.enabled():
        status["played_today"] = False  # demo runs: play as many patients as needed
    return JSONResponse(content=status)


@app.post("/api/game/exam")
async def game_exam(request: Request, payload: GameExamRequest) -> JSONResponse:
    require_allowed_origin(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    result = game.examine(session, payload.action)
    if result is None:
        raise HTTPException(status_code=422, detail="Unknown examination")
    return JSONResponse(content=result)


@app.post("/api/game/interrupt")
async def game_interrupt(request: Request, payload: GameInterruptRequest) -> JSONResponse:
    """The student talked over the patient: keep only what was heard of the latest reply."""
    require_allowed_origin(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    removed = game.interrupt(session, payload.turn, payload.spoken_chars)
    if removed is None:
        raise HTTPException(status_code=409, detail="Only the patient's latest reply can be interrupted")
    return JSONResponse(content={"removed": removed})


@app.post("/api/showcase/diagnostics")
async def showcase_diagnostics(request: Request, payload: SessionRequest) -> JSONResponse:
    """Showcase mode only: behaviour checks for the current consultation (latency comes from the browser)."""
    require_allowed_origin(request)
    if not showcase.enabled():
        raise HTTPException(status_code=404, detail="Not found")
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    return JSONResponse(content=showcase.diagnostics(session))


@app.post("/api/game/finish")
async def game_finish(request: Request, payload: GameFinishRequest) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    if session.device_id != device_id or session.challenge_date is None:
        raise HTTPException(status_code=403, detail="This consultation belongs to another device.")
    if session.finished and "streak" in session.finished:
        return JSONResponse(content=session.finished)
    result = dict(game.finish(session, payload.diagnosis))
    # How the student talked: scored from the transcript, judged against this patient's personality.
    result["communication"] = None
    api_key = os.getenv("OPENAI_API_KEY")
    if session.transcript and api_key:
        try:
            async with shared_openai(api_key) as client:
                result["communication"] = await feedback.communication_feedback(client, session)
                game.add_communication(result, result["communication"]["overall"])
        except (APIError, ValueError, json.JSONDecodeError):
            logger.exception("Communication feedback failed")
            result["communication_error"] = "Feedback on your communication couldn't be generated this time."
    if session.practice:
        # Practice and showcase runs: saved in their own store (one entry per run), so results,
        # statistics and the share text all work, but the daily game and streak are untouched.
        try:
            daily.record_result(practice_player(device_id, session), session.challenge_date, session.token,
                                result, case_id=session.case_id, patient_mood=session.state.face(),
                                store=PRACTICE_GAMES_FILE)
        except (RuntimeError, ValueError):
            logger.exception("Could not save practice result")
        result["streak"] = daily.status(device_id)["streak"]
        result["practice"] = True
        session.finished = result
        return JSONResponse(content=result)
    try:
        saved_result = daily.record_result(
            device_id,
            session.challenge_date,
            session.token,
            result,
            case_id=session.case_id,
            patient_mood=session.state.face(),
        )
    except daily.DailyGameAlreadyPlayed as error:
        raise HTTPException(status_code=409, detail="Today's game is already complete. Come back tomorrow.") from error
    except (RuntimeError, ValueError) as error:
        logger.exception("Could not save local daily game result")
        raise HTTPException(status_code=500, detail="Your result could not be saved. Please try again.") from error
    result["streak"] = saved_result["streak"]
    session.finished = result
    return JSONResponse(content=result)


@app.post("/api/game/statistics")
async def game_statistics(request: Request, payload: GameStatisticsRequest) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired.")
    if session.device_id != device_id:
        raise HTTPException(status_code=403, detail="This consultation belongs to another device.")
    if not session.finished or "streak" not in session.finished:
        raise HTTPException(status_code=409, detail="Finish the game before viewing statistics.")
    try:
        if showcase.enabled() and session.showcase_scripted:
            if session.challenge_date is None:
                raise HTTPException(status_code=409, detail="The showcase challenge date is unavailable.")
            current_result = {
                "case_id": session.case_id,
                "challenge_date": session.challenge_date,
                "patient_mood": session.state.face(),
                "score_report": session.finished,
            }
            peers = showcase.statistics_peers(session.case_id, session.challenge_date)
            return JSONResponse(content=daily.statistics_for_results(current_result, peers))
        if session.finished.get("practice"):  # compared with the other practice runs
            return JSONResponse(content=daily.statistics(practice_player(device_id, session), session.token,
                                                         store=PRACTICE_GAMES_FILE))
        return JSONResponse(content=daily.statistics(device_id, session.token))
    except daily.DailyResultNotFound as error:
        raise HTTPException(status_code=404, detail="Statistics are not available for this game.") from error
    except RuntimeError as error:
        logger.exception("Could not read local daily game statistics")
        raise HTTPException(status_code=500, detail="Daily game statistics are unavailable.") from error


def apply_speech_analysis(task: asyncio.Task, session_id: str, turn: int) -> dict | None:
    """Let a finished voice analysis move the patient's mood and fill in the turn log."""
    if task.cancelled() or task.exception() is not None:
        if not task.cancelled():
            logger.warning("Voice analysis for turn %s failed: %s", turn, task.exception())
        return None
    analysis = task.result()
    session = game.get(session_id)
    if session is not None:
        session.state.update_from_speech(analysis)
        game.record_speech(session, turn, analysis)
    return analysis


@app.post("/api/voice-turn")
async def voice_turn(
    request: Request,
    session_id: str = Form(min_length=1, max_length=128),
    turn: int = Form(ge=0),
    t_start_ms: int = Form(ge=0),
    t_end_ms: int = Form(ge=0),
    history_json: str = Form(default="[]"),
    audio: UploadFile = File(),
) -> JSONResponse:
    require_allowed_origin(request)
    if t_end_ms < t_start_ms:
        raise HTTPException(status_code=422, detail="Speech timestamps are out of order")
    audio_bytes = await read_and_validate_wav(audio)
    history = parse_history(history_json)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set OPENAI_API_KEY in the server environment",
        )

    # The transcript is all the patient needs to answer, so it goes first; the voice analysis
    # (tone, pace, warmth) runs alongside and shapes the patient's mood from the next turn on.
    # The response is NDJSON: a "transcript" line as soon as the words are known, so the student
    # sees them at once, then a "result" line (or an "error" line) once the patient has answered.
    async with shared_openai(api_key) as client:
        turn_started = time.perf_counter()
        analysis_task = asyncio.create_task(analyze_student_audio(
            client, audio_bytes, session_id, turn, t_start_ms, t_end_ms,
        ))
        try:
            text = await transcribe_student_audio(client, audio_bytes)
        except HTTPException:
            text = ""
        if not text:  # transcription failed or heard nothing: fall back to the analysis' transcript
            text = (await analysis_task)["text"]
        transcription_ms = round((time.perf_counter() - turn_started) * 1000)

    async def turn_stream() -> AsyncIterator[str]:
        yield json.dumps({"type": "transcript", "text": text,
                          "latency_ms": {"transcription": transcription_ms}}) + "\n"
        try:
            result = await build_turn_result(client, session_id, turn, text, None, history)
            done, _ = await asyncio.wait({analysis_task}, timeout=ANALYSIS_GRACE_SECONDS)
            if done:
                result["student"]["speech_analysis"] = apply_speech_analysis(analysis_task, session_id, turn)
                result["latency_ms"]["speech_analysis"] = round((time.perf_counter() - turn_started) * 1000)
            result["latency_ms"]["transcription"] = transcription_ms
            result["latency_ms"]["server_total"] = round((time.perf_counter() - turn_started) * 1000)
            yield json.dumps({"type": "result", "result": result}) + "\n"
        except HTTPException as error:
            yield json.dumps({"type": "error", "detail": error.detail}) + "\n"
        except APIError as error:
            logger.exception("OpenAI voice turn failed")
            yield json.dumps({"type": "error",
                              "detail": f"OpenAI voice turn failed (HTTP {error.status_code or 502})"}) + "\n"
        finally:
            if not analysis_task.done():  # let it finish in the background; it still moves the mood
                _background.add(analysis_task)
                analysis_task.add_done_callback(_background.discard)
                analysis_task.add_done_callback(lambda task: apply_speech_analysis(task, session_id, turn))

    return StreamingResponse(turn_stream(), media_type="application/x-ndjson")


@app.post("/api/text-turn")
async def text_turn(request: Request, payload: TextTurnRequest) -> JSONResponse:
    require_allowed_origin(request)
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set OPENAI_API_KEY in the server environment",
        )
    try:
        async with shared_openai(api_key) as client:
            result = await build_turn_result(
                client,
                payload.session_id,
                payload.turn,
                payload.text,
                None,
                payload.history,
            )
    except APIError as error:
        logger.exception("OpenAI text turn failed")
        raise HTTPException(
            status_code=502,
            detail=f"OpenAI text turn failed (HTTP {error.status_code or 502})",
        ) from error
    return JSONResponse(content=result)
