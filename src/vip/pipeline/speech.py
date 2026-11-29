"""Student speech: fast transcription plus a structured analysis of how it was said."""

from __future__ import annotations

import base64
import json
import logging
import os
from pathlib import Path

from fastapi import HTTPException
from openai import APIError, AsyncOpenAI

from vip.pipeline.openai_client import function_parameters, parse_tool_output

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).with_name("prompts")
SPEECH_ANALYSIS_SCHEMA = json.loads(
    (PROMPTS_DIR / "speech_turn_analysis.schema.json").read_text(encoding="utf-8")
)
SPEECH_ANALYSIS_PROMPT = (PROMPTS_DIR / "speech_turn_analysis_prompt.txt").read_text(encoding="utf-8")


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
