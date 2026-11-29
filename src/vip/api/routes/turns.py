"""Conversation endpoints: one spoken (WAV) or typed student turn in, one patient turn out."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import time
import wave
from collections.abc import AsyncIterator

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from openai import APIError
from pydantic import ValidationError

from vip import game
from vip.api.schemas import (
    MAX_AUDIO_BYTES,
    MAX_AUDIO_SECONDS,
    MAX_HISTORY_ACCEPTED,
    MAX_HISTORY_TURNS,
    ConversationTurn,
    TextTurnRequest,
)
from vip.api.security import require_allowed_origin
from vip.pipeline.openai_client import shared_openai
from vip.pipeline.speech import analyze_student_audio, transcribe_student_audio
from vip.pipeline.turn import build_turn_result

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")

# Background voice-analysis tasks, kept referenced until they finish.
_background: set[asyncio.Task] = set()
# How long a finished reply waits for the voice analysis before going out without it. None: a late
# analysis is applied in the background and still moves the mood for the next turn, and nothing on
# screen shows it, so waiting only delayed every reply (it cost 0.25 s a turn).
ANALYSIS_GRACE_SECONDS = 0.0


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


@router.post("/voice-turn")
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


@router.post("/text-turn")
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
