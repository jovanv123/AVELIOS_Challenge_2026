"""Clues: case facts the patient has actually said out loud, and the words that said them.

Each patient reply in a game comes back with `clues`: the patient_view fact ids it revealed, plus
the exact phrase in the reply that carries each one. The model's tags are untrusted, so a clue only
counts if its id is a real fact or pertinent negative of this case. The phrase is used for the
highlight only when it really occurs in the reply text.

Ids sent to the browser are opaque ("c3"): ids like F_statin_stopped would hint at the case.
"""

from __future__ import annotations

import re
from typing import Any

TOPIC_LABELS = {
    "onset": "Onset", "character": "Character", "location": "Location", "radiation": "Radiation",
    "severity": "Severity", "timing": "Timing", "triggers": "Triggers", "relief": "Relief",
    "assoc_symptoms": "Associated", "pmh": "Past history", "meds": "Medication",
    "allergies": "Allergies", "family": "Family", "social": "Lifestyle", "ros": "Concerns",
    "negative": "Ruled out",
}
# Harder-to-get facts are worth more: a specific probe beats something the patient says unprompted.
WEIGHTS = {"spontaneous": 1, "on_question": 2, "on_specific_probe": 3, "negative": 1}
MAX_PHRASE_WORDS = 8


def catalog(patient_view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every discoverable item of a case: fact id -> {key, topic, weight}."""
    items = [(f, f.get("topic", "ros"), f.get("disclosure", "on_question")) for f in patient_view.get("facts", [])]
    items += [(n, "negative", "negative") for n in patient_view.get("pertinent_negatives", [])]
    return {
        item["id"]: {"key": f"c{i}", "topic": topic, "weight": WEIGHTS.get(disclosure, 2)}
        for i, (item, topic, disclosure) in enumerate(items)
    }


def schema(patient_view: dict[str, Any]) -> dict[str, Any]:
    """The `clues` property added to the patient response tool in a game; ids limited to this case."""
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["fact_id", "phrase"],
            "properties": {
                "fact_id": {"enum": list(catalog(patient_view))},
                "phrase": {"type": "string"},
            },
        },
    }


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip().lower()


def find_phrase(text: str, phrase: str) -> str | None:
    """The phrase as it appears in text (original casing), or None when the model misquoted."""
    phrase = _norm(phrase).strip(" .,!?;:\"'")
    if not phrase or len(phrase.split()) > MAX_PHRASE_WORDS:
        return None
    flat = re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'"))
    start = flat.lower().find(phrase)
    return flat[start:start + len(phrase)] if start >= 0 else None


def collect(found: dict[str, dict[str, Any]], patient_view: dict[str, Any], text: str,
            tagged: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Record the newly revealed clues of one reply in `found` and return them for the browser."""
    known = catalog(patient_view)
    new = []
    for tag in tagged or []:
        fact_id = tag.get("fact_id")
        if fact_id not in known or fact_id in found:
            continue
        info = known[fact_id]
        phrase = find_phrase(text, str(tag.get("phrase", "")))
        clue = {"id": info["key"], "topic": TOPIC_LABELS.get(info["topic"], "Other"),
                "negative": info["topic"] == "negative",
                "phrase": phrase or str(tag.get("phrase", "")).strip()[:80], "highlight": phrase is not None}
        found[fact_id] = clue
        new.append(clue)
    return new


def summary(found: dict[str, dict[str, Any]], patient_view: dict[str, Any]) -> dict[str, Any]:
    """Weighted history coverage for the result screen, plus the topics never touched."""
    known = catalog(patient_view)
    total = sum(i["weight"] for i in known.values()) or 1
    got = sum(known[f]["weight"] for f in found if f in known)
    touched = {known[f]["topic"] for f in found if f in known}
    missed = [TOPIC_LABELS.get(t, "Other") for t in dict.fromkeys(i["topic"] for i in known.values())
              if t not in touched and t != "negative"]
    return {"found": len(found), "total": len(known), "coverage": got / total, "missed_topics": missed}
