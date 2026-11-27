from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
REALTIME_API_URL = "https://api.openai.com/v1/realtime/calls"
MAX_SDP_BYTES = 64 * 1024
DEFAULT_ALLOWED_ORIGINS = "http://localhost:8000,http://127.0.0.1:8000"
DEFAULT_PATIENT_INSTRUCTIONS = (
    "You are a standardized patient in a medical history interview. "
    "Speak naturally and briefly. Do not invent symptoms, medical history, "
    "or a diagnosis. Only disclose facts supplied in the patient case "
    "instructions. No patient case is configured yet; say so rather than "
    "pretending to have a medical history."
)

app = FastAPI(title="Virtual Interview Patient")
app.mount(
    "/static",
    StaticFiles(directory=FRONTEND_DIR),
    name="static",
)


def allowed_origins() -> set[str]:
    configured = os.getenv("APP_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    return {origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()}


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/session")
async def create_realtime_session(request: Request) -> Response:
    origin = request.headers.get("origin", "").rstrip("/")
    if origin not in allowed_origins():
        raise HTTPException(status_code=403, detail="Unexpected request origin")

    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip()
    if content_type != "application/sdp":
        raise HTTPException(status_code=415, detail="Expected an SDP offer")

    offer = bytearray()
    async for chunk in request.stream():
        if len(offer) + len(chunk) > MAX_SDP_BYTES:
            raise HTTPException(status_code=413, detail="SDP offer is too large")
        offer.extend(chunk)

    try:
        sdp = offer.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise HTTPException(status_code=400, detail="Invalid SDP offer") from error
    if not sdp:
        raise HTTPException(status_code=400, detail="An SDP offer is required")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Set OPENAI_API_KEY in the server environment",
        )

    session_config = {
        "type": "realtime",
        "model": os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime-2.1-mini"),
        "instructions": DEFAULT_PATIENT_INSTRUCTIONS,
        "audio": {
            "input": {
                "transcription": {"model": "gpt-4o-mini-transcribe"},
                "turn_detection": {
                    "type": "server_vad",
                    "interrupt_response": True,
                },
            },
            "output": {"voice": os.getenv("OPENAI_REALTIME_VOICE", "marin")},
        },
    }

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            upstream = await client.post(
                REALTIME_API_URL,
                headers={"Authorization": f"Bearer {api_key}"},
                files={
                    "sdp": (None, sdp),
                    "session": (None, json.dumps(session_config)),
                },
            )
    except httpx.HTTPError as error:
        logger.exception("Could not reach the Realtime API")
        raise HTTPException(
            status_code=502,
            detail="Could not reach the Realtime API",
        ) from error

    if not upstream.is_success:
        logger.warning("Realtime API rejected session with HTTP %s", upstream.status_code)
        raise HTTPException(
            status_code=502,
            detail=f"Realtime API rejected the session (HTTP {upstream.status_code})",
        )

    response_headers = {}
    if location := upstream.headers.get("Location"):
        response_headers["X-Session-Location"] = location

    return Response(
        content=upstream.text,
        status_code=upstream.status_code,
        media_type="application/sdp",
        headers=response_headers,
    )
