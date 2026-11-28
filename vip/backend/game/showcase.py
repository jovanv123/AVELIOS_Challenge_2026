"""Showcase mode: what happens under the hood, for demos and pitches.

Turned on with VIP_SHOWCASE=1 (see showcase.sh). The game then sends the browser the patient's
hidden side: the sampled personality, the facts they keep back, how their mood moves and why, the
private note each turn, and (asked from the model only in this mode) what they think but don't say
and what they deliberately played down.

This exposes case facts to the browser, so it is for demos only, never for a real game. The
diagnosis is still not sent: the patient model never has it either.
"""

from __future__ import annotations

import os
from typing import Any

import yaml

from vip.backend.cases import load_cases
from vip.backend.paths import CONFIG_DIR

from vip.backend.patient.state import OPENING_TURNS, SETTLING_TURNS

from . import clues

TRAITS = ("openness", "verbosity", "anxiety", "health_literacy")

# Extra fields the patient model fills in showcase mode only (they cost a little latency).
RESPONSE_PROPERTIES: dict[str, Any] = {
    "inner_thought": {"type": "string"},
    "held_back": {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["fact_id", "said"],
            "properties": {"fact_id": {"type": "string"}, "said": {"type": "string"}},
        },
    },
}
RESPONSE_PROMPT = """
- inner_thought: one short sentence, in first person, of what you are privately thinking or feeling
  right now and do NOT say out loud (an embarrassment, a worry, a reason for keeping something back).
- held_back: only facts the doctor's question was directly about that you played down or denied in
  THIS reply (for example you gave only your vague first answer). fact_id is the fact's id; said is
  the vague thing you said instead. NOT facts you simply didn't mention. Usually empty."""


def enabled() -> bool:
    return os.getenv("VIP_SHOWCASE") == "1"


_scripted_done = False  # the scripted patient is only the first one of a showcase run


def reset() -> None:
    """Make the next consultation the scripted one again (also what a server restart does)."""
    global _scripted_done
    _scripted_done = False


def next_scenario() -> dict[str, Any]:
    """game.start() arguments for the next showcase consultation: the scripted demo patient the
    first time, then {} so every later patient is generated normally (the panel still shows them)."""
    global _scripted_done
    if _scripted_done:
        return {}
    _scripted_done = True
    return scenario()


def scenario() -> dict[str, Any]:
    """The scripted demo patient from data/config/showcase.yaml, as game.start() arguments."""
    path = CONFIG_DIR / "showcase.yaml"
    if not path.exists():
        return {}
    conf = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    changes = {fid: dict(change) for fid, change in (conf.get("facts") or {}).items()}
    keep = conf.get("secrets")
    if keep and conf.get("case") in load_cases():
        # Only these facts stay secret; every other one becomes a plain answer, so the patient
        # behaves exactly like the panel says (no random hidden habits either).
        for fact in load_cases()[conf["case"]]["patient_view"].get("facts", []):
            if fact["id"] in keep:
                continue
            plain = changes.setdefault(fact["id"], {})
            plain.update({"conceal": False, "first_answer": ""})
            if fact.get("disclosure") == "on_specific_probe":
                plain["disclosure"] = "on_question"
    return {"case_id": conf.get("case"), "seed": conf.get("seed"), "archetype": conf.get("archetype"),
            "fact_changes": changes or None}


def _facts(session: Any) -> dict[str, dict[str, Any]]:
    view = session.case["patient_view"]
    return {f["id"]: f for f in [*view.get("facts", []), *view.get("pertinent_negatives", [])]}


def _fact(session: Any, fact_id: str, known: dict[str, dict[str, Any]]) -> dict[str, Any]:
    fact = _facts(session)[fact_id]
    topic = fact.get("topic", "negative")
    return {
        "id": known[fact_id]["key"],
        "topic": clues.TOPIC_LABELS.get(topic, "Ruled out") if fact_id in known else topic,
        "truth": fact.get("lay_text", ""),
        "first": fact.get("first_answer") or "",
        "level": fact.get("disclosure", "negative"),
        "probe": fact.get("probe_hint") or "",
    }


def _is_secret(fact: dict[str, Any]) -> bool:
    """A fact the patient keeps back: only for a specific question, or played down at first."""
    if fact.get("conceal"):
        return True
    if fact.get("disclosure") == "spontaneous":
        return False  # they bring it up themselves
    return fact.get("disclosure") == "on_specific_probe" or bool(fact.get("first_answer"))


def _mood(state: Any) -> dict[str, Any]:
    return {"anxiety": round(state.anxiety, 2), "irritation": round(state.irritation, 2),
            "text": state.mood_text(), "face": state.face()}


def _phase(turn: int) -> str:
    if turn <= OPENING_TURNS:
        return "Opening: polite, personality faint"
    if turn <= SETTLING_TURNS:
        return "Settling in: personality growing"
    return "Full personality"


def intro(session: Any) -> dict[str, Any]:
    """The hidden side of a new patient."""
    p, case = session.persona, session.case
    known = clues.catalog(case["patient_view"], case.get("examiner_view"))
    facts = case["patient_view"].get("facts", [])
    return {
        "persona": {
            "archetype": p["archetype"],
            "traits": {t: p["traits"][t] for t in TRAITS},
            "humour": p["traits"].get("humour"),
            "occupation": p["occupation"],
            "family": p["family"],
            "quirks": p["speech_quirks"],
            "worry": p["ice"]["concern"],
            "idea": p["ice"]["idea"],
            "voice": "; ".join(p["voice"].get("delivery", [])),
            "seed": p["seed"],
        },
        "facts_total": len(facts),
        "secrets": [_fact(session, f["id"], known) for f in facts if _is_secret(f)],
        "mood": _mood(session.state),
    }


def turn(session: Any, turn_number: int, response: dict[str, Any], offered: str | None) -> dict[str, Any]:
    """What happened inside the patient on this turn."""
    case = session.case
    known = clues.catalog(case["patient_view"], case.get("examiner_view"))
    state = session.state
    revealed = [{**_fact(session, f, known), "phrase": session.clues[f]["phrase"]}
                for f in session.turn_clues.get(turn_number, []) if f in known]
    revealed_ids = set(session.turn_clues.get(turn_number, []))
    held = []
    for item in response.get("held_back") or []:
        fact_id = item.get("fact_id")
        said = str(item.get("said", "")).strip()
        # only something they actually played down; the model tends to list every fact it didn't mention
        if (said and fact_id in known and fact_id not in revealed_ids
                and fact_id not in {h["fid"] for h in held}):
            held.append({"fid": fact_id, **_fact(session, fact_id, known), "said": str(item.get("said", ""))[:120]})
    for fact_id in session.turn_brushed.get(turn_number, []):  # concealed facts it just denied
        if fact_id in known and fact_id not in {h["fid"] for h in held}:
            fact = next(f for f in state.concealed() if f["id"] == fact_id)
            held.append({"fid": fact_id, **_fact(session, fact_id, known), "said": fact["first_answer"]})
    for h in held:
        del h["fid"]
    afterthought = None
    if offered and offered in known:
        afterthought = {**_fact(session, offered, known), "taken": bool(response.get("volunteered"))}
    before_anxiety, before_irritation = state.mood_before
    return {
        "turn": turn_number,
        "phase": _phase(state.turn),
        "mood": {**_mood(state), "before": {"anxiety": round(before_anxiety, 2),
                                            "irritation": round(before_irritation, 2)},
                 "reasons": list(state.last_reasons)},
        "thought": str(response.get("inner_thought", "")).strip(),
        "revealed": revealed,
        "held_back": held,
        "afterthought": afterthought,
        "note": state.last_note,
    }
