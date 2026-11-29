"""Per-session patient state: mood, openness rolls and improvised details.

The static prompt can't do randomness or remember drift, so code does it and injects the
result each turn as a short <patient_state> block appended to the student's message.
That keeps the cached static prefix untouched.

    state = SessionState(persona, case["patient_view"])
    user_content = state.wrap_student_turn(student_text)   # send this as the user message
    ...after the reply: state.add_improv("dog is called Bruno") / state.mark_disclosed("F_onset")
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import Any

from .habits import habit_kind
from .prompt import TOPIC_LABELS
from .voice import turn_delivery

JARGON = re.compile(
    r"\b(angina|myocard\w*|infarct\w*|dyspno?e\w*|orthopn\w*|isch(a)?em\w*|syncop\w*|palpitat\w*|"
    r"hypertens\w*|hyperlipid\w*|radiat\w*|diaphores\w*|exertion\w*|nitrat\w*|troponin|ecg|ekg|"
    r"echocardiog\w*|comorbid\w*|a?etiolog\w*|prodrom\w*|paroxysm\w*|claudication|o?edema|"
    r"tachycard\w*|bradycard\w*)\b",
    re.IGNORECASE,
)
RUDE = re.compile(r"\b(hurry up|just answer|whatever|stupid|shut up|come on|obviously)\b", re.IGNORECASE)
EMPATHY = re.compile(
    r"(sorry to hear|that must be|i understand|take your time|don't worry|do not worry|"
    r"that sounds (hard|difficult|worrying|scary|frightening)|thank you for)",
    re.IGNORECASE,
)
# Turns 1..OPENING_TURNS: greet back, name only the main problem, personality faint.
# Up to SETTLING_TURNS: brief answers, personality growing. After that: the full persona.
OPENING_TURNS = 2
SETTLING_TURNS = 3

# Facts that belong to the same subject: an afterthought must stay on the subject just talked about.
TOPIC_GROUP = {
    "character": "complaint", "location": "complaint", "severity": "complaint", "radiation": "complaint",
    "onset": "timing", "timing": "timing",
    "triggers": "modifiers", "relief": "modifiers",
    "assoc_symptoms": "other_symptoms", "ros": "other_symptoms",
    "pmh": "background", "meds": "background", "allergies": "background", "family": "background",
    "social": "life",
}
# The doctor asking about the problem itself ("what brings you in?"), as opposed to small talk.
ASKS_COMPLAINT = re.compile(
    r"(what brings|brought you|how can i help|what can i do for you|what seems to be|what'?s (wrong|the (problem|matter|issue)|going on)|"
    r"what is (wrong|the (problem|matter|issue))|tell me (about|what|why)|why (are you|have you come)|reason for|what'?s up|"
    r"what('?s| is) troubling|problem|complain|symptom)", re.IGNORECASE)
ASKS_HOW_ARE_YOU = re.compile(
    r"(how are (you|things)|how'?s it going|how have you been|how do you feel|how are you feeling|how'?re you|you ok(ay)?\b|"
    r"you doing (ok|okay|well|alright)|how'?s (your day|everything))", re.IGNORECASE)
SCARY = re.compile(r"\b(heart attack|serious|cancer|emergency|hospital|surgery|operation)\b", re.IGNORECASE)


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


@dataclass
class SessionState:
    persona: dict[str, Any]
    patient_view: dict[str, Any]
    anxiety: float = field(init=False)
    irritation: float = field(init=False)
    disclosed: set[str] = field(default_factory=set)
    said: dict[str, str] = field(default_factory=dict)  # fact id -> the words the patient used for it
    last_groups: set[str] = field(default_factory=set)  # topic groups the last reply talked about
    offered: str | None = None                          # fact offered as an afterthought this turn
    volunteered: set[str] = field(default_factory=set)
    improv_memory: list[str] = field(default_factory=list)
    turn: int = 0
    interrupted: str | None = None  # the patient's last words when the doctor cut them off
    brushed_off: set[str] = field(default_factory=set)  # concealed facts already denied/played down once
    # What the last turn did, for the showcase view: why the mood moved, and the hidden note sent.
    last_reasons: list[str] = field(default_factory=list)
    last_note: str = ""
    mood_before: tuple[float, float] = (0.0, 0.0)

    def forget_disclosed(self, fact_id: str) -> None:
        """Undo mark_disclosed: the reply was cut off before the patient said this."""
        self.disclosed.discard(fact_id)
        self.said.pop(fact_id, None)
        self.volunteered.discard(fact_id)

    def __post_init__(self) -> None:
        traits = self.persona["traits"]
        self.anxiety = traits["anxiety"]
        self.irritation = 0.4 if self.persona["voice"]["emotion_default"] == "annoyed" else 0.1
        self.rng = random.Random(self.persona.get("seed", 0) * 7919 + 1)

    # --- mood -------------------------------------------------------------
    def update_from_student(self, text: str) -> None:
        traits = self.persona["traits"]
        triggered = False
        if JARGON.search(text):
            self.irritation += 0.15 * (1 - traits["health_literacy"])
            self.last_reasons.append("medical jargon")
            triggered = True
        if RUDE.search(text):
            self.irritation += 0.25
            self.anxiety += 0.05
            self.last_reasons.append("rude wording")
            triggered = True
        if SCARY.search(text):
            self.anxiety += 0.1 * (0.5 + traits["anxiety"])
            self.last_reasons.append("scary words")
        if EMPATHY.search(text):
            self.anxiety -= 0.1
            self.irritation -= 0.1
            self.last_reasons.append("empathy")
            triggered = True
        if not triggered:
            self.irritation -= 0.03  # cools off slowly when nothing provokes it
        self.anxiety, self.irritation = _clamp(self.anxiety), _clamp(self.irritation)

    def update_from_speech(self, analysis: dict[str, Any] | None) -> None:
        """How the student SOUNDED (from the voice app's speech analysis), not just what they said."""
        if not analysis:
            return
        audio = analysis.get("audio_observations") or {}
        language = analysis.get("language_observations") or {}
        if audio.get("perceived_warmth") == "high":
            self.anxiety -= 0.06
            self.irritation -= 0.06
            self.last_reasons.append("warm voice")
        elif audio.get("perceived_warmth") == "low":
            self.irritation += 0.08
            self.last_reasons.append("cold voice")
        if audio.get("pace") == "fast":
            self.anxiety += 0.04  # feels rushed
            self.last_reasons.append("rushed pace")
        if language.get("jargon") == "frequent":
            self.irritation += 0.1 * (1 - self.persona["traits"]["health_literacy"])
            self.last_reasons.append("lots of jargon")
        self.anxiety, self.irritation = _clamp(self.anxiety), _clamp(self.irritation)

    def face(self) -> str:
        """What the student can read off the patient's face: calm, uneasy, worried, annoyed or angry."""
        mood = self.mood_text()
        for word, face in (("irritated", "angry"), ("impatient", "annoyed"), ("anxious", "worried"), ("uneasy", "uneasy")):
            if word in mood:
                return face
        return "calm"

    def mood_text(self) -> str:
        if self.anxiety < 0.35:
            parts = ["relaxed"]
        elif self.anxiety < 0.65:
            parts = ["a little uneasy"]
        else:
            parts = ["anxious and looking for reassurance"]
        if self.irritation >= 0.5:
            parts.append("irritated")
        elif self.irritation >= 0.25:
            parts.append("a bit impatient")
        return ", ".join(parts)

    # How each personality sounds when nothing in particular is going on (emotion, voice_style).
    RESTING_VOICE = {
        "anxious": ("concerned", "hesitant"), "chatty": ("neutral", "upbeat"),
        "downplayer": ("neutral", "matter_of_fact"), "stoic": ("neutral", "calm"),
        "irritable": ("irritated", "matter_of_fact"), "embarrassed": ("neutral", "soft"),
        "researcher": ("curious", "matter_of_fact"),
    }
    FLAT_STYLES = {"calm", "matter_of_fact"}

    def voice_for_mood(self) -> tuple[str, str]:
        """The emotion and voice style the current mood calls for."""
        if self.irritation >= 0.5:
            return "irritated", "frustrated"
        if self.anxiety >= 0.65:
            return "anxious", "worried"
        if self.irritation >= 0.25:
            return "irritated", "matter_of_fact"
        if self.anxiety >= 0.35:
            return "concerned", "hesitant"
        return self.RESTING_VOICE.get(self.persona.get("archetype"), ("neutral", "calm"))

    def tune_delivery(self, response: dict[str, Any]) -> dict[str, Any]:
        """The patient model nearly always answers "neutral"/"calm", which makes every voice flat.
        A deliberate choice (relieved, sad, curious...) is kept; a flat one follows the mood."""
        emotion, style = response.get("emotion"), response.get("voice_style")
        if emotion != "neutral":
            return response
        mood_emotion, mood_style = self.voice_for_mood()
        tuned = {**response, "emotion": mood_emotion}
        if style in self.FLAT_STYLES:
            tuned["voice_style"] = mood_style
        return tuned

    def tts_emotion(self) -> str:
        if self.irritation >= 0.5:
            return "annoyed"
        if self.anxiety >= 0.65:
            return "worried"
        return self.persona["voice"]["emotion_default"]

    # --- disclosure -------------------------------------------------------
    def mark_disclosed(self, fact_id: str, phrase: str | None = None) -> None:
        self.disclosed.add(fact_id)
        if phrase and fact_id not in self.said:
            self.said[fact_id] = phrase  # the patient's own words, repeated back so early answers survive history trimming

    def note_reply(self, fact_ids: list[str], volunteered: bool) -> None:
        """After each reply: which facts it talked about (sets the current topic) and whether the
        patient actually added the offered extra fact (the model can veto it when it doesn't fit)."""
        topics = {f["id"]: f.get("topic") for f in self.patient_view.get("facts", [])}
        self.last_groups = {TOPIC_GROUP[topics[i]] for i in fact_ids if topics.get(i) in TOPIC_GROUP}
        if self.offered and volunteered:
            self.volunteered.add(self.offered)
        self.offered = None  # declined offers can come back later, at a better moment

    def _volunteer_cue(self) -> dict[str, Any] | None:
        """Maybe offer ONE extra fact to add after answering. Code decides whether and which; the model
        decides if it really fits this question (it may leave it out and says so in `volunteered`).
        Never on_specific_probe facts; never early, when irritated, or after a reply that touched no
        case fact (small talk); only a fact from the same topic group as the last reply."""
        self.offered = None
        if self.turn <= 2 or self.irritation >= 0.5 or not self.last_groups:
            return None
        if self.rng.random() >= self.persona["traits"]["openness"]:
            return None
        for fact in self.patient_view.get("facts", []):
            if (fact.get("disclosure") == "on_question"
                    and TOPIC_GROUP.get(fact.get("topic")) in self.last_groups
                    and fact["id"] not in self.disclosed | self.volunteered):
                self.offered = fact["id"]
                return fact
        return None

    # --- the first few turns -----------------------------------------------
    def _opening_direction(self, student_text: str = "") -> str | None:
        """A consultation starts like any meeting with a stranger: greet back, then name the problem
        briefly. The personality (chattiness, worry, joking...) builds up over the next turns
        instead of everything pouring out at the first "Hi"."""
        reserved = ("Don't say your own name unless they ask for it (they already know it, never repeat it "
                    "back), and don't offer your age, job, family or any story about yourself. Personality "
                    "shows only faintly for now: polite and a little reserved.")
        if self.turn == 1:
            # The very first reply always opens with a greeting, then answers whatever they asked.
            start = ("These are the doctor's first words to you; you've only just sat down with a doctor you "
                     "don't know. Start your reply with a short greeting back, in your own words. ")
            if ASKS_COMPLAINT.search(student_text):
                return (start + "They asked about your problem, so after the greeting say only the main "
                        "problem in one or two plain sentences. " + reserved)
            if ASKS_HOW_ARE_YOU.search(student_text):
                return (start + "They asked how you are: after the greeting add a few words on how you feel "
                        "today, without saying why. Don't mention your problem or why you came yet; that "
                        "comes when they ask. " + reserved)
            # Just a hello or an introduction: nothing was asked, so there is nothing to answer.
            return (start + "They only greeted you; they didn't ask you anything. So your whole reply is that "
                    "greeting, two to five words (you may add something like \"nice to meet you\" if they "
                    "introduced themselves). Don't say how you are, don't thank them for asking, and don't "
                    "mention your problem or why you came. " + reserved)
        if self.turn <= OPENING_TURNS:
            return ("This is still the start of the consultation. You've already greeted the doctor, so don't "
                    "greet again. Reply to exactly what they just said and to nothing else: if they ask what "
                    "brings you in, say only the main problem in one or two plain sentences. Don't repeat "
                    "anything you've already said. " + reserved)
        if self.turn <= SETTLING_TURNS:
            return ("You're still settling in: keep answers brief and let your usual personality start to "
                    "show a little more.")
        return None

    # --- concealed facts ("conceal": true): deny once, admit when pressed ----
    def concealed(self) -> list[dict[str, Any]]:
        return [f for f in self.patient_view.get("facts", []) if f.get("conceal") and f.get("first_answer")]

    def _concealment(self) -> list[str]:
        lines = []
        for fact in self.concealed():
            if fact["id"] in self.disclosed:
                continue
            about = habit_kind(fact) or TOPIC_LABELS.get(fact.get("topic", ""), "this")  # name it: never mix two up
            if fact["id"] in self.brushed_off:
                lines.append(f'Your {about}: you already brushed it off once ("{fact["first_answer"]}"). If the '
                             f"doctor asks about your {about} again or follows up on it, now admit the truth: "
                             f"{fact['lay_text']}")
            else:
                lines.append(f'Your {about}: if the doctor asks about it now, do NOT admit it yet; say only '
                             f'something like "{fact["first_answer"]}" (the truth, which you keep to yourself '
                             f"for now: {fact['lay_text']}). This is only about your {about}.")
        return lines

    # --- improvisation ----------------------------------------------------
    def add_improv(self, note: str) -> None:
        if note not in self.improv_memory:
            self.improv_memory.append(note)

    # --- per-turn output --------------------------------------------------
    def next_turn(self, student_text: str, speech: dict[str, Any] | None = None) -> str:
        """Update state from the student's words (and voice, if known) and return the dynamic suffix."""
        self.turn += 1
        self.last_reasons = []
        self.mood_before = (self.anxiety, self.irritation)
        self.update_from_speech(speech)
        self.update_from_student(student_text)
        lines = [f"Current mood: {self.mood_text()}. Your voice right now: {turn_delivery(self.mood_text())}."]
        if self.interrupted is not None:
            tail = " ".join(self.interrupted.split()[-8:])
            lines.append(
                "The doctor just cut you off mid-sentence"
                + (f' (your last words were "...{tail}")' if tail else " before you got a word out")
                + ". You never finished that thought. React like a real person would, in your own way; "
                "if what you didn't get to say matters, you can come back to it later.")
            self.interrupted = None
        if opening := self._opening_direction(student_text):
            lines.append(opening)
        lines += self._concealment()
        cue = self._volunteer_cue()
        if cue:
            lines.append(
                "First answer the doctor's question. Then, only if their question was about your health "
                "problem, you may add this one related thing as a natural afterthought (\"Oh, and...\"): "
                f"\"{cue.get('first_answer') or cue['lay_text']}\". If it doesn't fit this question, "
                "leave it out. Set volunteered to true only if you said it.")
        if self.said:
            lines.append("What you've already told the doctor (if it comes up again, say it the same way): "
                         + "; ".join(f'"{p}"' for p in self.said.values()) + ".")
        if self.improv_memory:
            lines.append("Things you've already said (stay consistent): " + "; ".join(self.improv_memory) + ".")
        self.last_note = "\n".join(lines)
        return self.last_note

    def wrap_student_turn(self, student_text: str, speech: dict[str, Any] | None = None) -> str:
        return f"{student_text}\n\n<patient_state>\n{self.next_turn(student_text, speech)}\n</patient_state>"
