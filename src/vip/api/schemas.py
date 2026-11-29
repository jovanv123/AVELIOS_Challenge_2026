"""Request bodies and size limits for the HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

MAX_AUDIO_BYTES = 4 * 1024 * 1024
MAX_AUDIO_SECONDS = 30
MAX_TEXT_CHARS = 4000
MAX_HISTORY_TURNS = 30  # messages the patient model sees; older ones are dropped (facts said stay via state)
MAX_HISTORY_ACCEPTED = 1000  # hard cap on what a request may carry; anything up to this is trimmed, not rejected


class ConversationTurn(BaseModel):
    speaker: Literal["student", "patient"]
    text: str = Field(max_length=MAX_TEXT_CHARS)
    speech_analysis: dict | None = None
    response_metadata: dict | None = None


class TextTurnRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    turn: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    t_start_ms: int | None = Field(default=None, ge=0)
    t_end_ms: int | None = Field(default=None, ge=0)
    history: list[ConversationTurn] = Field(default_factory=list, max_length=MAX_HISTORY_ACCEPTED)

    @field_validator("history")
    @classmethod
    def keep_recent_history(cls, history: list[ConversationTurn]) -> list[ConversationTurn]:
        return history[-MAX_HISTORY_TURNS:]


class GameStartRequest(BaseModel):
    case_id: str | None = Field(default=None, max_length=128)
    practice: bool = False  # after today's game: play another one that doesn't count


class GameExamRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    action: str = Field(min_length=1, max_length=32)


class GameInterruptRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    turn: int = Field(ge=0)
    spoken_chars: int = Field(ge=0, le=MAX_TEXT_CHARS)


class SessionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class GameFinishRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    diagnosis: str = Field(min_length=1, max_length=500)


class GameStatisticsRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
