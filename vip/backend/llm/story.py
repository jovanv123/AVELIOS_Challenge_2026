"""A short written portrait of a sampled patient (Patient Lab only, not part of the game).

Same Realtime model as the patient, text-only. The story gets the persona and the complaint in
lay words only and must not invent clinical facts.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from openai import OpenAI

from vip.backend.patient.traits_text import band

from .config import model_name
from .errors import RealtimeError
from .usage import usage_dict

SYSTEM = """You write short character portraits for a medical-education simulator. Each portrait introduces a patient that a medical student is about to interview, so the actor playing the patient has a consistent inner life to draw on.

Write in plain, warm, literary English, in the third person. Show who this person is through a small concrete scene from the day of the appointment (getting ready, the journey, the waiting room) plus a few details from their life. Let their personality come through in how they think, talk and act, never by naming traits or labels. Weave in why they came, what they privately think it is, what worries them and what they hope for, without stating them as a list.

Hard limits:
- No medical content beyond the complaint you are given, in the patient's own words. Do not invent symptoms, diagnoses, medications, past illnesses, test results, or habits that bear on health (smoking, drinking, diet, exercise, fitness).
- Do not mention any numbers, scores, archetypes or personality labels from the brief.
- 3 or 4 short paragraphs, about 250-350 words. No title, no headings, no lists.
- End just before they are called in to see the doctor."""


def _brief(persona: dict[str, Any]) -> str:
    t = persona["traits"]
    describe = {
        "openness": {"low": "guarded, keeps things to themselves", "mid": "fairly ordinary about sharing", "high": "open and forthcoming"},
        "verbosity": {"low": "a person of few words", "mid": "talks a normal amount", "high": "a big talker"},
        "anxiety": {"low": "unbothered, expects it'll sort itself out", "mid": "a little uneasy", "high": "frightened it's serious"},
        "health_literacy": {"low": "knows nothing about medicine", "mid": "knows the everyday basics about health", "high": "fairly medically savvy"},
    }
    ice = persona.get("ice") or {}
    return "\n".join(filter(None, [
        f"Name: {persona['name']}",
        f"Age: {persona['age']}, sex: {persona['sex']}",
        f"Occupation: {persona['occupation']}",
        f"Home life: {persona['family']}",
        f"Why they're coming in: {persona.get('visit_reason', 'not specified')}",
        f"The complaint, in their own words: \"{persona.get('chief_complaint_said', '')}\"",
        f"What they privately think it is: \"{ice['idea']}\"" if ice.get("idea") else "",
        f"What worries them most: {ice['concern']}" if ice.get("concern") else "",
        f"What they hope to get from the visit: {ice['expectation']}" if ice.get("expectation") else "",
        *(f"{label}: {persona['psychosocial'][key]}" for key, label in
          (("sleep", "Sleep"), ("mood", "Mood lately"), ("stress", "What's weighing on them"), ("coping", "How they cope"))
          if persona.get("psychosocial", {}).get(key)),
        "Temperament: " + "; ".join(describe[k][band(t[k])] for k in describe),
        f"Sense of humour: {t.get('humour', 'none')}",
        f"Habits of speech: {'; '.join(persona.get('speech_quirks', []))}",
        f"Details of their life: {' '.join(h.rstrip('.') + '.' for h in persona.get('backstory_hooks', []))}",
    ]))


def stream_story(persona: dict[str, Any], client: OpenAI | None = None, on_usage=None) -> Iterator[str]:
    """Yields the portrait as text chunks while the model writes it."""
    client = client or OpenAI()
    with client.realtime.connect(model=model_name()) as conn:
        conn.session.update(session={"type": "realtime", "output_modalities": ["text"], "instructions": SYSTEM})
        conn.conversation.item.create(item={
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": "Write the portrait for this patient.\n\n" + _brief(persona)}],
        })
        conn.response.create()
        for event in conn:
            if event.type == "response.output_text.delta":
                yield event.delta
            elif event.type == "error":
                raise RealtimeError(event.error.message)
            elif event.type == "response.done":
                if on_usage:
                    on_usage(usage_dict(event.response.usage))
                if event.response.status != "completed":
                    details = event.response.status_details
                    reason = getattr(details, "reason", None) or getattr(getattr(details, "error", None), "message", None)
                    yield f"\n\n[Response {event.response.status}{': ' + reason if reason else ''}]"
                return
