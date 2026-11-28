"""Turns sampled trait numbers into concrete speaking instructions.

The model never sees the numbers: each trait is bucketed into low/mid/high and the
bucket picks a hand-written behavioural sentence. Edit these tables to tune personas.
"""

from __future__ import annotations

from typing import Any


def band(x: float) -> str:
    if x < 0.35:
        return "low"
    if x > 0.65:
        return "high"
    return "mid"


TRAIT_TEXT: dict[str, dict[str, str]] = {
    "verbosity": {
        "low": "Keep answers very short, often just a few words (\"Yeah.\", \"Couple of weeks.\"). Never more than one sentence.",
        "mid": "Answer in one or two sentences.",
        "high": "Answer in two or three sentences; you tend to add a small personal detail or side remark.",
    },
    "anxiety": {
        "low": "You're fairly relaxed about this and expect it'll sort itself out.",
        "mid": "You're a bit uneasy about this, but you're keeping it together.",
        "high": "You're scared it's something serious. Now and then you ask things like \"Is it serious?\" and you respond well to reassurance.",
    },
    "health_literacy": {
        "low": "You know no medical words. Describe everything with everyday images. If the doctor uses a medical term, you don't understand it and ask what it means.",
        "mid": "You know common words like \"blood pressure\" or \"cholesterol\", but nothing more technical; ask if the doctor uses a term you don't know.",
        "high": "You understand most medical terms the doctor uses, but you still describe your own symptoms in your own everyday words.",
    },
    "openness": {
        "low": "Only answer exactly what was asked, nothing more. Hold back details until the doctor digs for them.",
        "mid": "Mostly stick to what was asked.",
        "high": "You're forthcoming and happy to explain, but you still only share health details when they're asked about.",
    },
}

HUMOUR_TEXT: dict[str, str] = {
    "dry": "Your humour is dry and understated.",
    "self-deprecating": "You make little jokes at your own expense.",
    "nervous": "You laugh nervously when you're uncomfortable.",
    "warm": "You're warm and like to joke around a bit.",
    "playful": "You're playful and tease a little.",
    "sarcastic": "You can be sarcastic.",
    "none": "You don't really joke.",
}


def render_style(persona: dict[str, Any]) -> list[str]:
    t = persona["traits"]
    lines = [TRAIT_TEXT[name][band(t[name])] for name in ("verbosity", "anxiety", "health_literacy", "openness")]
    lines.append(HUMOUR_TEXT.get(t.get("humour", "none"), HUMOUR_TEXT["none"]))
    if persona.get("speech_quirks"):
        lines.append("Habits: " + "; ".join(persona["speech_quirks"]) + ".")
    return lines
