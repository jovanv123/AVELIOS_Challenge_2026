"""Communication feedback: how the student talked, scored after the consultation.

    feedback = await communication_feedback(client, session)   # None if nothing was said

One structured LLM call (temperature 0) over the game session's transcript scores five areas,
0-5 each, judged against THIS patient's personality (an anxious patient needs reassurance, an
irritable one patience, a downplayer gentle probing):

    professionalism 20 · empathy 25 · questioning 25 · clarity 15 · structure 15   -> overall /100

The overall is computed here from the five scores, not by the model. Every evidence quote must
appear in the student's own words in that turn, otherwise it is dropped: no score without a quote.
The model never sees examiner_view or the diagnosis; this is communication only.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from vip.backend.patient.traits_text import band

logger = logging.getLogger(__name__)

PROMPT = (Path(__file__).with_name("prompt.txt")).read_text(encoding="utf-8")
DIMENSIONS = {  # id -> (label, weight out of 100)
    "professionalism": ("Professionalism & respect", 20),
    "empathy": ("Empathy & reassurance", 25),
    "questioning": ("Questioning", 25),
    "clarity": ("Clarity & language", 15),
    "structure": ("Structure", 15),
}
NEEDS = {
    "anxious": "Calm reassurance and clear, gentle explanations; acknowledge the fear; avoid alarming words.",
    "downplayer": "Gentle, persistent probing; take symptoms seriously even when they are played down.",
    "stoic": "Open invitations to share; time and silence; don't rush; check how they really feel.",
    "chatty": "Warm but polite steering back to the topic; summarising to keep focus.",
    "irritable": "Patience and respect; acknowledge the frustration (e.g. the wait); stay calm, never defensive.",
    "embarrassed": "A calm, matter-of-fact and non-judgemental manner; normalise the topic; give permission to share.",
    "researcher": "Take their reading seriously; explain your reasoning plainly; correct misconceptions without condescension.",
}

MAX_POINTS = 2  # strengths / improvements shown: the result screen stays one glance

_DIM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "score", "comment", "evidence"],
    "properties": {
        "id": {"enum": list(DIMENSIONS)},
        "score": {"type": "integer"},
        "comment": {"type": "string"},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["turn", "quote"],
                "properties": {"turn": {"type": "integer"}, "quote": {"type": "string"}},
            },
        },
    },
}
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["dimensions", "strengths", "improvements", "patient_perspective"],
    "properties": {
        "dimensions": {"type": "array", "items": _DIM},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "improvements": {"type": "array", "items": {"type": "string"}},
        "patient_perspective": {"type": "string"},
    },
}


def model_name() -> str:
    # not on the live path (it runs while the result screen loads), so the strongest model
    return os.getenv("OPENAI_FEEDBACK_MODEL", "gpt-5.5")


def build_input(session: Any) -> dict[str, Any]:
    p = session.persona
    t = p["traits"]
    return {
        "patient": {
            "name": p["name"], "age": p["age"],
            "personality": p["archetype"],
            "anxiety": band(t["anxiety"]), "openness": band(t["openness"]),
            "medical_vocabulary": band(t["health_literacy"]),
            "what_this_patient_needs": NEEDS.get(p["archetype"], "Respect, clarity and empathy."),
        },
        "consultation": session.transcript,
    }


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')).strip().lower()


def validate(raw: dict[str, Any], transcript: list[dict[str, Any]]) -> dict[str, Any]:
    """Clamp scores, keep only real quotes, fill missing areas, compute the overall score."""
    said = {entry["turn"]: _norm(entry["student"]) for entry in transcript}
    by_id: dict[str, dict[str, Any]] = {}
    for dim in raw.get("dimensions", []):
        if dim.get("id") in DIMENSIONS and dim["id"] not in by_id:
            by_id[dim["id"]] = dim
    dimensions = []
    for dim_id, (label, weight) in DIMENSIONS.items():
        dim = by_id.get(dim_id, {})
        score = min(5, max(0, int(dim.get("score", 0) or 0)))
        evidence = []
        for item in dim.get("evidence", [])[:3]:
            quote = str(item.get("quote", "")).strip().strip('"“”')
            turn = item.get("turn")
            if quote and turn in said and _norm(quote) in said[turn]:
                evidence.append({"turn": turn, "quote": quote})
        dimensions.append({"id": dim_id, "label": label, "weight": weight, "score": score,
                           "comment": str(dim.get("comment", "")).strip(), "evidence": evidence})
    overall = round(sum(d["score"] / 5 * d["weight"] for d in dimensions))
    return {
        "overall": overall,
        "dimensions": dimensions,
        "strengths": [str(s).strip() for s in raw.get("strengths", []) if str(s).strip()][:MAX_POINTS],
        "improvements": [str(s).strip() for s in raw.get("improvements", []) if str(s).strip()][:MAX_POINTS],
        "patient_perspective": str(raw.get("patient_perspective", "")).strip(),
        "turns": len(transcript),
    }


async def communication_feedback(client: Any, session: Any) -> dict[str, Any] | None:
    """Score the consultation's communication; None when the student never said anything."""
    if not session.transcript:
        return None
    model = model_name()
    # GPT-5-family models take no temperature; with function tools this endpoint needs reasoning "none"
    sampling = ({"reasoning_effort": os.getenv("OPENAI_FEEDBACK_REASONING", "none")} if model.startswith(("gpt-5", "o"))
                else {"temperature": 0})
    completion = await client.chat.completions.create(
        model=model,
        **sampling,
        messages=[
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": json.dumps(build_input(session), ensure_ascii=False)},
        ],
        tools=[{
            "type": "function",
            "function": {
                "name": "communication_feedback",
                "description": "Return the structured communication feedback for this consultation.",
                "parameters": SCHEMA,
                "strict": True,
            },
        }],
        tool_choice={"type": "function", "function": {"name": "communication_feedback"}},
    )
    calls = completion.choices[0].message.tool_calls if completion.choices else None
    call = next((c for c in calls or [] if c.function.name == "communication_feedback"), None)
    if call is None:
        raise ValueError("the feedback model returned no structured feedback")
    return validate(json.loads(call.function.arguments), session.transcript)
