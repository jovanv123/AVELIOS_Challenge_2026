"""Shared OpenAI client and helpers for strict function-calling responses."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import HTTPException
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

_openai_client: tuple[type, str, AsyncOpenAI] | None = None


@asynccontextmanager
async def shared_openai(api_key: str) -> AsyncIterator[AsyncOpenAI]:
    """One long-lived client, so turns reuse its open HTTPS connections instead of a new handshake."""
    global _openai_client
    if _openai_client is None or _openai_client[0] is not AsyncOpenAI or _openai_client[1] != api_key:
        _openai_client = (AsyncOpenAI, api_key, AsyncOpenAI(api_key=api_key))
    yield _openai_client[2]


def parse_tool_output(response: object, tool_name: str, error_detail: str) -> dict:
    choices = getattr(response, "choices", None)
    tool_calls = choices[0].message.tool_calls if choices else None
    if not tool_calls:
        logger.error("OpenAI did not return the required %s tool call", tool_name)
        raise HTTPException(status_code=502, detail=error_detail)

    tool_call = next(
        (
            call
            for call in tool_calls
            if call.function.name == tool_name
        ),
        None,
    )
    if tool_call is None:
        logger.error("OpenAI returned an unexpected tool call")
        raise HTTPException(status_code=502, detail=error_detail)

    try:
        result = json.loads(tool_call.function.arguments)
    except json.JSONDecodeError as error:
        logger.exception("OpenAI returned invalid JSON in %s", tool_name)
        raise HTTPException(status_code=502, detail=error_detail) from error
    if not isinstance(result, dict):
        logger.error("OpenAI returned a non-object from %s", tool_name)
        raise HTTPException(status_code=502, detail=error_detail)
    return result


def function_parameters(schema: dict) -> dict:
    return {
        key: value
        for key, value in schema.items()
        if key not in {"$schema", "title", "description"}
    }
