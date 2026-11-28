"""Which habits a patient hides at first: smoking, heavy drinking, drugs.

Real patients often play these down the first time they're asked ("just socially") and admit the
truth when the doctor asks again. Each game rolls this per habit fact (HIDE_CHANCE), only for habits
worth hiding: a current smoker, heavy or regular drinking, recreational drugs. Not "social
drinking", an ex-smoker or "no alcohol".

A hidden fact gets `conceal: true` and a brush-off as its first answer; prompt.py, state.py and
game.record_clues() then make the patient deny it once and admit it when pressed.
"""

from __future__ import annotations

import random
import re
from typing import Any

HIDE_CHANCE = 0.5

SMOKING = re.compile(r"smok|cigar|tobacco|vap(e|ing)", re.I)
FORMER = re.compile(r"\b(ex-?|former|quit|stopped|gave up|used to)\b", re.I)
ALCOHOL = re.compile(r"alcohol|drink|beer|wine|pint|spirits|vodka|whisk(e)?y|lager|units", re.I)
NOT_ALCOHOL = re.compile(r"fluids|water|tea|coffee", re.I)
HEAVY = re.compile(r"heavy|too much|binge|daily|every (day|night|evening)|most (days|nights|evenings)|"
                   r"bottle|pints?\b|\b([7-9]|[1-9]\d+)\b", re.I)
DRUGS = re.compile(r"cannabis|weed|marijuana|cocaine|recreational|\bdrugs?\b", re.I)
DENIAL = re.compile(r"^\s*(?:[\w ]{1,30}:\s*)?(no|non|never|none|not|denies|doesn't|does not)\b", re.I)

BRUSH_OFFS = {
    "smoking": ["Smoke? No, not really... the odd one now and then.",
                "Hardly. Maybe one now and again, when I'm stressed.",
                "Not really, no. I've mostly cut down."],
    "alcohol": ["Just socially, nothing much.",
                "Oh, a glass here and there. Nothing to worry about.",
                "Not much. The odd drink at the weekend."],
    "drugs": ["No, nothing like that.",
              "No... well, no. Not really."],
}


def habit_kind(fact: dict[str, Any]) -> str | None:
    """'smoking', 'alcohol' or 'drugs' when this fact is a habit worth hiding, else None."""
    text = fact.get("lay_text", "")
    if fact.get("topic") != "social" or DENIAL.match(text):
        return None
    words = f"{fact['id']} {text}"
    if SMOKING.search(words):
        return None if FORMER.search(text) else "smoking"
    if DRUGS.search(words):
        return "drugs"
    if ALCOHOL.search(words) and not NOT_ALCOHOL.search(text):
        return "alcohol" if HEAVY.search(text) else None
    return None


def hidden_habits(patient_view: dict[str, Any], seed: int, chance: float = HIDE_CHANCE) -> dict[str, dict[str, Any]]:
    """Fact changes (for game.start) that make this patient hide some habits at first.

    Seeded like the persona: the same case + seed always hides the same things.
    """
    rng = random.Random(seed * 7_919 + 104_729)
    changes = {}
    for fact in patient_view.get("facts", []):
        kind = habit_kind(fact)
        if kind and rng.random() < chance:
            changes[fact["id"]] = {"conceal": True, "first_answer": rng.choice(BRUSH_OFFS[kind])}
    return changes
