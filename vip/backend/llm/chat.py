"""Text chat with a sampled patient over the Realtime API.

Stateless per turn: the caller keeps the history and sends it back each time. The conversation
and the SessionState are rebuilt by replaying earlier student turns in order; the state's dice
are seeded from the persona, so the replay matches a continuous live session.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from openai import OpenAI

from vip.backend.patient.state import SessionState

from .config import model_name
from .errors import RealtimeError
from .session import session_config
from .usage import usage_dict

MAX_TURNS = 80
MAX_CHARS = 2000


def _user(text: str) -> dict[str, Any]:
    return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}


def stream_reply(persona: dict[str, Any], patient_view: dict[str, Any], history: list[dict[str, str]],
                 question: str, client: OpenAI | None = None) -> Iterator[dict[str, Any]]:
    """history = [{"q": student text, "a": patient reply}, ...]. Yields "a" deltas, then "end_turn"."""
    state = SessionState(persona, patient_view)
    items: list[dict[str, Any]] = []
    for turn in history[-MAX_TURNS:]:
        items.append(_user(state.wrap_student_turn(turn["q"][:MAX_CHARS])))
        items.append({"type": "message", "role": "assistant",
                      "content": [{"type": "output_text", "text": turn["a"][:MAX_CHARS]}]})
    items.append(_user(state.wrap_student_turn(question[:MAX_CHARS])))

    client = client or OpenAI()
    with client.realtime.connect(model=model_name()) as conn:
        conn.session.update(session=session_config(persona, patient_view, text_only=True))
        for item in items:
            conn.conversation.item.create(item=item)
        conn.response.create()
        for event in conn:
            if event.type == "response.output_text.delta":
                yield {"type": "a", "delta": event.delta}
            elif event.type == "error":
                raise RealtimeError(event.error.message)
            elif event.type == "response.done":
                yield {"type": "end_turn", "mood": state.mood_text(), "emotion": state.tts_emotion(),
                       "usage": usage_dict(event.response.usage)}
                return
