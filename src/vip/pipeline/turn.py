"""One conversation turn: patient reply, then speech, then the game bookkeeping and response payload."""

from __future__ import annotations

import base64
import os
import time
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

from vip import game
from vip.game import showcase
from vip.pipeline.patient_reply import generate_patient_response
from vip.pipeline.tts import synthesize_patient_response

if TYPE_CHECKING:
    from vip.api.schemas import ConversationTurn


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
