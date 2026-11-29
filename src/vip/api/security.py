"""Request checks: allowed browser origins and the per-browser device identifier."""

from __future__ import annotations

import os
from uuid import UUID

from fastapi import HTTPException, Request

DEFAULT_ALLOWED_ORIGINS = "http://localhost:8000,http://127.0.0.1:8000"


def device_identifier(request: Request) -> str:
    value = request.headers.get("x-device-id", "")
    try:
        return str(UUID(value))
    except ValueError as error:
        raise HTTPException(status_code=422, detail="A valid device identifier is required") from error



def allowed_origins() -> set[str]:
    configured = os.getenv("APP_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    return {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}


def require_allowed_origin(request: Request) -> None:
    origin = request.headers.get("origin", "").rstrip("/")
    if origin not in allowed_origins():
        raise HTTPException(status_code=403, detail="Unexpected request origin")
