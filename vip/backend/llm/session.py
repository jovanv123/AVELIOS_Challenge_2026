"""The Realtime session for one patient: the single hand-off point for the voice pipeline.

    session = session_config(persona, case["patient_view"])
    conn.session.update(session=session)                     # voice: Realtime voice + speed set
    conn.conversation.item.create(... SessionState.wrap_student_turn(text) ...)  # each student turn

text_only=True gives the same patient answering in text (Patient Lab chat, eval harness).
"""

from __future__ import annotations

from typing import Any

from vip.backend.patient.prompt import build_patient_prompt


def session_config(persona: dict[str, Any], patient_view: dict[str, Any], *, text_only: bool = False) -> dict[str, Any]:
    session: dict[str, Any] = {"type": "realtime", "instructions": build_patient_prompt(persona, patient_view)}
    if text_only:
        session["output_modalities"] = ["text"]
    else:
        voice = persona.get("voice") or {}
        output: dict[str, Any] = {}
        if voice.get("tts_voice"):
            output["voice"] = voice["tts_voice"]
        if voice.get("rate"):
            output["speed"] = voice["rate"]
        if output:
            session["audio"] = {"output": output}
    return session
