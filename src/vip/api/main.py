"""FastAPI entry point.

    uvicorn vip.api.main:app --env-file .env

Serves the static frontend from ``frontend/`` and mounts the API routers.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from vip.api.routes import game, turns
from vip.paths import FRONTEND_DIR

app = FastAPI(title="Virtual Interview Patient")


class FrontendFiles(StaticFiles):
    """Frontend assets that browsers must revalidate on every load (cheap 304 via ETag).

    Without this a browser keeps an old app.js or audio worklet after an update, and an old
    worklet paired with new page code breaks push-to-talk.
    """

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", FrontendFiles(directory=FRONTEND_DIR), name="static")
app.include_router(game.router)
app.include_router(turns.router)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
