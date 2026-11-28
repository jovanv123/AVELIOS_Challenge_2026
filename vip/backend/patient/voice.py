"""Voice builder: persona (+ the case's current presentation) -> how the patient sounds.

    build_voice(persona, case) -> {"tts_voice", "rate", "emotion_default", "delivery", "presentation"}
    turn_delivery(mood_text)   -> short per-turn cue, e.g. "worried, slightly faster, voice rising"

Inputs and what they control (tables in data/config/voices.yaml):
    sex, age band, archetype        -> which Realtime voice (seeded, so stable per patient)
    verbosity, anxiety, age         -> speaking speed
    archetype, age                  -> delivery: pace, tone, sighs, laughs
    the case's condition            -> audible presentation: breathless, in pain, hoarse...

The condition is looked up from the diagnosis offline (same as the age sampling), and only a
neutral description of the SOUND reaches the patient ("short phrases, pause for breath"), never
the diagnosis itself. A cue is dropped if any case fact or negative contradicts it, and a case can
add its own cues in patient_view.voice_cues.
"""

from __future__ import annotations

import random
import re
from typing import Any

from .distributions import load_config, load_distributions
from .epidemiology import match_condition


def _speed(persona: dict[str, Any], cfg: dict[str, Any]) -> float:
    t, age = persona["traits"], persona["age"]
    speed = cfg["base"] + cfg["verbosity"] * (t["verbosity"] - 0.5) + cfg["anxiety"] * (t["anxiety"] - 0.5)
    speed += cfg["age_70"] if age >= 70 else cfg["age_55"] if age >= 55 else 0.0
    return round(min(max(speed, cfg["min"]), cfg["max"]), 2)


def _case_text(case: dict[str, Any]) -> str:
    pv = case.get("patient_view", {})
    return " ".join(f["lay_text"] for f in [*pv.get("facts", []), *pv.get("pertinent_negatives", [])])


def presentation_cues(case: dict[str, Any], d: dict[str, Any] | None = None) -> list[str]:
    """Audible cues for the case's condition that no case fact contradicts, plus the case's own."""
    cfg = load_config("voices")["presentations"]
    cond = match_condition(case, d or load_distributions())
    cues: list[str] = []
    if cond and (entry := cfg.get(cond["id"])):
        conflicts = entry.get("conflicts") or ""
        if not (conflicts and re.search(conflicts, _case_text(case), re.I)):
            cues = list(entry["cues"])
    return cues + list(case.get("patient_view", {}).get("voice_cues", []))


def build_voice(persona: dict[str, Any], case: dict[str, Any], d: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = load_config("voices")
    rng = random.Random(persona["seed"] * 104_729 + 17)  # own stream: doesn't shift other sampling

    pool = cfg["voices"][persona["sex"]]["older" if persona["age"] >= 55 else "younger"]
    prefs = cfg["archetype_preference"].get(persona["archetype"], {})
    voice = rng.choices(pool, weights=[prefs.get(v, 1.0) for v in pool])[0]

    delivery = [cfg["delivery"]["archetype"][persona["archetype"]]]
    if persona["age"] < 30:
        delivery.append(cfg["delivery"]["age"]["young"])
    elif persona["age"] >= 65:
        delivery.append(cfg["delivery"]["age"]["older"])

    return {
        "tts_voice": voice,
        "rate": _speed(persona, cfg["speed"]),
        "emotion_default": persona.get("voice", {}).get("emotion_default", "calm"),
        "delivery": delivery,
        "presentation": presentation_cues(case, d),
    }


def turn_delivery(mood_text: str) -> str:
    """Map SessionState.mood_text() (e.g. "anxious and looking for reassurance, irritated") to voice cues."""
    table = load_config("voices")["mood"]
    cues = [table[key] for key in ("anxious", "uneasy", "irritated", "impatient") if key in mood_text]
    return "; ".join(cues) or table["relaxed"]
