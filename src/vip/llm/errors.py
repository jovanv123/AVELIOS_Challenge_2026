"""Errors from Realtime calls, turned into messages a person can act on."""

from __future__ import annotations

import openai


class RealtimeError(RuntimeError):
    """An `error` event sent by the Realtime API."""


def friendly_error(e: Exception) -> str:
    if isinstance(e, RealtimeError):
        return f"OpenAI returned an error: {e}"
    if isinstance(e, openai.AuthenticationError):
        return f"OpenAI rejected the API key: {e}"
    if isinstance(e, openai.RateLimitError):
        return "Rate limited by OpenAI. Wait a moment and try again."
    if isinstance(e, openai.APIConnectionError):
        return "Couldn't reach the OpenAI API. Check your network."
    if isinstance(e, openai.OpenAIError):
        return f"{type(e).__name__}: {e}. Is OPENAI_API_KEY set in .env?"
    return f"{type(e).__name__}: {e}"
