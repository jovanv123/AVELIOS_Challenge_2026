"""One consultation as a game: a hidden case and patient, paid examinations, a final diagnosis.

    session = start()                       # random case + seed; nothing examiner-side leaves here
    public(session)                         # what the student may see: name, age, sex, complaint, exam menu
    examine(session, "x3")                  # reveals one result, adds its cost
    finish(session, "stable angina")        # reveals the diagnosis, marks it right or wrong

Used by the voice app (vip/backend/app) and the student preview (vip/backend/apps/student). The
session also carries the live SessionState, so the patient's mood carries across turns.
"""

from __future__ import annotations

import copy
import random
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from vip.backend.cases import build_actions, load_cases
from vip.backend.patient.distributions import load_distributions
from vip.backend.patient.epidemiology import match_condition
from vip.backend.patient.habits import hidden_habits
from vip.backend.patient.sampler import sample_persona
from vip.backend.patient.state import SessionState

from . import clues

SESSION_TTL_S = 3 * 3600


@dataclass
class GameSession:
    token: str
    case_id: str
    seed: int
    persona: dict[str, Any]
    state: SessionState
    actions: dict[str, dict[str, Any]]      # opaque id ("x3") -> action with its result
    created: float = field(default_factory=time.time)
    spent: int = 0
    done: list[str] = field(default_factory=list)
    turns: int = 0
    finished: dict[str, Any] | None = None
    clues: dict[str, dict[str, Any]] = field(default_factory=dict)  # fact id -> clue, in found order
    transcript: list[dict[str, Any]] = field(default_factory=list)   # one entry per turn, for feedback
    turn_clues: dict[int, list[str]] = field(default_factory=dict)   # turn -> fact ids first revealed then
    turn_brushed: dict[int, list[str]] = field(default_factory=dict)  # turn -> concealed facts denied then
    hood_log: list[dict[str, Any]] = field(default_factory=list)  # showcase: per-turn mood and secrets
    case_data: dict[str, Any] | None = None  # this session's own copy of the case, when a demo changes facts
    device_id: str | None = None
    challenge_date: str | None = None
    showcase_scripted: bool = False
    practice: bool = False  # extra game after the daily one (or a showcase run): no streak

    @property
    def case(self) -> dict[str, Any]:
        return self.case_data or load_cases()[self.case_id]


_sessions: dict[str, GameSession] = {}
_lock = threading.Lock()


def _with_fact_changes(case: dict[str, Any], changes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """A copy of the case with some facts' fields replaced (the cached case is left alone)."""
    case = copy.deepcopy(case)
    for fact in case["patient_view"].get("facts", []):
        fact.update(changes.get(fact["id"], {}))
    return case


# Patient photos by sex and age band (vip/frontend/avatars/<key>.jpg). Back-to-back patients never
# share a photo, an age group or a surname: on a pitch two look-alike patients in a row look broken.
AVATAR_BANDS = {"F": ((27, "f20"), (42, "f30"), (62, "f50"), (200, "f70")),
                "M": ((30, "m20"), (45, "m35"), (65, "m50"), (200, "m70"))}
AGE_GROUPS = (30, 45, 65)  # under 30 · 30-44 · 45-64 · 65+
LOOK_TRIES = 40
_last_look: tuple[str, int, str] | None = None


def avatar(sex: str, age: int) -> str:
    return next(key for upto, key in AVATAR_BANDS.get(sex, AVATAR_BANDS["M"]) if age < upto)


def _look(persona: dict[str, Any]) -> tuple[str, int, str]:
    """Photo, age group and surname: none of them may repeat from one patient to the next."""
    return (avatar(persona["sex"], persona["age"]), sum(persona["age"] >= edge for edge in AGE_GROUPS),
            persona["name"].split()[-1])


def _looks_like_last(persona: dict[str, Any]) -> bool:
    if _last_look is None:
        return False
    return any(now == before for now, before in zip(_look(persona), _last_look))


def _remember_look(persona: dict[str, Any]) -> None:
    global _last_look
    _last_look = _look(persona)


def start(case_id: str | None = None, seed: int | None = None, archetype: str | None = None,
          fact_changes: dict[str, dict[str, Any]] | None = None, random_habits: bool = True) -> GameSession:
    """A new consultation. `archetype` and `fact_changes` are for scripted demos (showcase mode)."""
    cases = load_cases()
    fixed_case, fixed_seed = case_id in cases, seed is not None
    for _ in range(LOOK_TRIES):
        # Pick a case and a patient; re-pick if they'd look like the previous patient. If nothing
        # else fits (a fixed seed, or a case that only allows one look), the last pick stands.
        picked_case = case_id if fixed_case else random.choice(list(cases))
        base = cases[picked_case]
        pick = seed
        if pick is None and archetype:
            # Try random seeds until one samples that personality; everything else stays random.
            pick = next((s for s in random.sample(range(10_000), 2_000)
                         if sample_persona(base, s)["archetype"] == archetype), None)
        pick = random.randrange(10_000) if pick is None else pick
        if fixed_seed or not _looks_like_last(sample_persona(base, pick)):
            break
    case_id, seed = picked_case, pick
    # Some patients play down their smoking or drinking at first (habits.py); a demo's own
    # changes win over that roll.
    changes = hidden_habits(base["patient_view"], seed) if random_habits else {}
    for fact_id, change in (fact_changes or {}).items():
        changes[fact_id] = {**changes.get(fact_id, {}), **change}
    case = _with_fact_changes(base, changes) if changes else base
    persona = sample_persona(case, seed)
    # Opaque action ids: internal ones like "test_trial_of_ppi" would hint at the diagnosis.
    actions = {f"x{i}": {**a, "id": f"x{i}"} for i, a in enumerate(build_actions(case["examiner_view"], persona["sex"]))}
    _remember_look(persona)
    session = GameSession(token=secrets.token_urlsafe(16), case_id=case_id, seed=seed, persona=persona,
                          state=SessionState(persona, case["patient_view"]), actions=actions,
                          case_data=case if changes else None)
    with _lock:
        now = time.time()
        for token in [t for t, s in _sessions.items() if now - s.created > SESSION_TTL_S]:
            del _sessions[token]
        _sessions[session.token] = session
    return session


def get(token: str | None) -> GameSession | None:
    with _lock:
        return _sessions.get(str(token or ""))


def clear() -> None:
    with _lock:
        _sessions.clear()


def public(session: GameSession) -> dict[str, Any]:
    """Everything the student is allowed to see at the start. No case id, seed or diagnosis."""
    case, p = session.case, session.persona
    complaint = case.get("title") or case["patient_view"]["chief_complaint_lay"]
    return {
        "name": p["name"], "age": p["age"], "sex": p["sex"], "avatar": avatar(p["sex"], p["age"]),
        "complaint": complaint[0].upper() + complaint[1:],
        "actions": [{"id": a["id"], "group": a["group"], "label": a["label"], "cost": a["cost"]}
                    for a in session.actions.values()],
    }


def examine(session: GameSession, action_id: str) -> dict[str, Any] | None:
    action = session.actions.get(action_id)
    if action is None:
        return None
    with _lock:
        if action["id"] not in session.done:
            session.done.append(action["id"])
            session.spent += action["cost"]
    return {"result": action["result"], "spent": session.spent}


def _brush_offs(session: GameSession, text: str, tagged: list[dict[str, Any]],
                held_back: list[dict[str, Any]], turn: int | None) -> list[dict[str, Any]]:
    """The first time a concealed fact comes up the patient denies it: that is not a find.

    A tag counts as the brush-off when its words are the vague first answer's (or aren't in the
    reply at all); real words from the truth still count as revealed. Returns the remaining tags.
    """
    state = session.state
    concealed = {f["id"]: f for f in state.concealed() if f["id"] not in state.disclosed}
    if not concealed:
        return tagged
    first_words = {fid: clues._norm(f["first_answer"]) for fid, f in concealed.items()}
    brushed, kept = [], []
    for tag in tagged:
        fid = tag.get("fact_id")
        if fid in concealed and fid not in state.brushed_off:
            phrase = clues.find_phrase(text, str(tag.get("phrase", "")))
            if phrase is None or clues._norm(phrase) in first_words[fid]:
                brushed.append(fid)
                continue
        kept.append(tag)
    revealed = {tag.get("fact_id") for tag in kept}
    brushed += [h.get("fact_id") for h in held_back
                if h.get("fact_id") in concealed and h.get("fact_id") not in revealed]
    for fid in brushed:
        state.brushed_off.add(fid)
    if turn is not None and brushed:
        session.turn_brushed[turn] = list(dict.fromkeys(brushed))
    return kept


def record_clues(session: GameSession, text: str, tagged: list[dict[str, Any]],
                 volunteered: bool = False, turn: int | None = None,
                 held_back: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Keep the facts this reply revealed; return only the new ones, for the highlight."""
    tagged = _brush_offs(session, text, tagged or [], held_back or [], turn)
    with _lock:
        before = set(session.clues)
        new = clues.collect(session.clues, session.case["patient_view"], text, tagged,
                            session.case.get("examiner_view"))
        if turn is not None:
            session.turn_clues[turn] = [f for f in session.clues if f not in before]
    known = clues.catalog(session.case["patient_view"])
    # what this reply talked about (repeats included) sets the topic for the next afterthought
    session.state.note_reply([t.get("fact_id") for t in tagged or [] if t.get("fact_id") in known], volunteered)
    for fact_id, clue in session.clues.items():
        # said already: no need to volunteer it again; the exact words (only when really in the reply)
        # are repeated back each turn so the answer stays the same after old history is trimmed
        session.state.mark_disclosed(fact_id, clue["phrase"] if clue.get("highlight") else None)
    return new


def _speech_summary(speech: dict[str, Any] | None) -> dict[str, Any] | None:
    if not speech:
        return None
    audio = speech.get("audio_observations") or {}
    language = speech.get("language_observations") or {}
    return {
        "question_style": language.get("question_style"),
        "jargon": language.get("jargon"),
        "rapport_language": language.get("rapport_language"),
        "warmth": audio.get("perceived_warmth"),
        "pace": audio.get("pace"),
    }


def record_speech(session: GameSession, turn: int, speech: dict[str, Any]) -> None:
    """Fill in how a turn sounded once its voice analysis arrives (it runs alongside the reply)."""
    with _lock:
        for entry in reversed(session.transcript):
            if entry["turn"] == turn:
                entry["speech"] = _speech_summary(speech)
                return


def interrupt(session: GameSession, turn: int, spoken_chars: int) -> list[str] | None:
    """The student cut the patient off after `spoken_chars` characters of this turn's reply.

    The logged reply is trimmed to what was actually heard, facts only in the unheard part are
    un-revealed (no clue, not "already said"), and the patient is told it was interrupted.
    Returns the browser ids of the clues taken back, or None if this isn't the latest reply.
    """
    with _lock:
        if not session.transcript or session.transcript[-1]["turn"] != turn:
            return None
        entry = session.transcript[-1]
        full = entry["patient"]
        cut = max(0, min(spoken_chars, len(full)))
        if entry.get("interrupted") or cut >= len(full):
            return []  # already cut, or it had finished anyway
        spoken = full[:cut].rstrip()
        entry["patient"] = f"{spoken} —" if spoken else "—"
        entry["interrupted"] = True
        removed = []
        for fact_id in session.turn_clues.get(turn, []):
            clue = session.clues.get(fact_id)
            if clue is None:
                continue
            at = full.lower().find(clue["phrase"].lower()) if clue.get("highlight") else -1
            if at >= cut:  # only in the part the student never heard
                del session.clues[fact_id]
                session.state.forget_disclosed(fact_id)
                removed.append(clue["id"])
        session.state.interrupted = spoken
    return removed


def record_turn(session: GameSession, turn: int, student_text: str, speech: dict[str, Any] | None,
                patient_text: str, emotion: str) -> None:
    """Keep what was said each turn (the student's own words, never the hidden patient state)."""
    entry = {
        "turn": turn,
        "student": student_text,
        "speech": _speech_summary(speech),
        "patient": patient_text,
        "patient_emotion": emotion,
        "patient_mood": session.state.mood_text(),
    }
    with _lock:
        session.transcript.append(entry)


def diagnosis_correct(case: dict[str, Any], answer: str) -> bool:
    answer = re.sub(r"\s+", " ", answer.lower()).strip()
    if len(answer) < 3:
        return False
    ev = case["examiner_view"]
    names = [ev["diagnosis"], *ev.get("diagnosis_accept", [])]
    if cond := match_condition(case, load_distributions()):
        names += [cond["label"], *cond.get("aliases", [])]
    names = [n.lower() for n in names if n]
    return any(n in answer or (len(answer) >= 6 and answer in n) for n in names)


# One total out of 100, made of parts that add up on the result screen:
#   history taking (weighted clue coverage) 45 + correct diagnosis 30 + communication 25 - exam costs
HISTORY_POINTS = 45
DIAGNOSIS_POINTS = 30
COMMUNICATION_POINTS = 25


def _total(points: dict[str, int]) -> int:
    return max(0, min(100, sum(points.values())))


def finish(session: GameSession, diagnosis: str) -> dict[str, Any]:
    """Placeholder result until Nikola's score_session() exists.

    `points` holds each part of the score (exams negative); `score` is their sum, out of 100.
    Communication is added by add_communication() once the feedback model has scored it.
    """
    correct = diagnosis_correct(session.case, diagnosis)
    found = clues.summary(session.clues, session.case["patient_view"], session.case.get("examiner_view"))
    points = {
        "history": round(HISTORY_POINTS * found["coverage"]),
        "diagnosis": DIAGNOSIS_POINTS if correct else 0,
        "communication": 0,
        "exams": -session.spent,
    }
    session.finished = {
        "correct": correct,
        "score": _total(points),
        "points": points,
        "points_max": {"history": HISTORY_POINTS, "diagnosis": DIAGNOSIS_POINTS,
                       "communication": COMMUNICATION_POINTS},
        "history_points": points["history"],
        "clues_found": found["found"],
        "clues_total": found["total"],
        "missed_topics": found["missed_topics"],
        "diagnosis": session.case["examiner_view"]["diagnosis"],
        "spent": session.spent,
        "exams": len(session.done),
        "questions": session.turns,
    }
    return session.finished


def add_communication(result: dict[str, Any], overall: int | None) -> dict[str, Any]:
    """Fold the communication score (0-100 from the feedback model) into the total."""
    points = dict(result["points"])
    points["communication"] = round(COMMUNICATION_POINTS * max(0, min(100, overall or 0)) / 100)
    result["points"] = points
    result["score"] = _total(points)
    return result
