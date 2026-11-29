"""The patient's reply: one strict function call that returns dialogue plus delivery metadata."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException
from openai import APIError, AsyncOpenAI

from vip import game
from vip.game import showcase
from vip.patient.prompt import build_patient_prompt
from vip.pipeline.openai_client import function_parameters, parse_tool_output

if TYPE_CHECKING:
    from vip.api.schemas import ConversationTurn

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).with_name("prompts")
PATIENT_RESPONSE_SCHEMA = json.loads(
    (PROMPTS_DIR / "patient_response.schema.json").read_text(encoding="utf-8")
)
PATIENT_RESPONSE_PROMPT = (PROMPTS_DIR / "patient_response_prompt.txt").read_text(encoding="utf-8")
# Used when the session is a game session with a real case + persona (vip/game).
PATIENT_CASE_RESPONSE_PROMPT = (
    PROMPTS_DIR / "patient_case_response_prompt.txt"
).read_text(encoding="utf-8")
DEFAULT_PATIENT_INSTRUCTIONS = (
    "You are a standardized patient in a medical history interview. "
    "Speak naturally and briefly. Do not invent symptoms, medical history, "
    "or a diagnosis. Only disclose facts supplied in the patient case "
    "instructions. No patient case is configured yet; say so rather than "
    "pretending to have a medical history."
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
