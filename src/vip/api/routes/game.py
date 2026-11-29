"""Game endpoints: start a consultation, examine, interrupt, finish and view statistics."""

from __future__ import annotations

import json
import logging
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from openai import APIError

from vip import feedback, game
from vip.api.schemas import (
    GameExamRequest,
    GameFinishRequest,
    GameInterruptRequest,
    GameStartRequest,
    GameStatisticsRequest,
    SessionRequest,
)
from vip.api.security import device_identifier, require_allowed_origin
from vip.game import daily, showcase
from vip.paths import PRACTICE_GAMES_FILE
from vip.pipeline.openai_client import shared_openai

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def practice_player(device_id: str, session: game.GameSession) -> str:
    """Each practice run counts as its own player, so several runs a day compare with each other."""
    return f"{device_id}:{session.token}"


@router.post("/game/start")
async def game_start(request: Request, payload: GameStartRequest) -> JSONResponse:
    """Start a consultation with a hidden case and patient. Use the returned session_id for turns."""
    require_allowed_origin(request)
    device_id = device_identifier(request)
    try:
        daily_status = daily.status(device_id)
    except RuntimeError as error:
        logger.exception("Could not read local daily game status")
        raise HTTPException(status_code=500, detail="Daily game status is unavailable.") from error
    # One daily game per device; after it, practice games (and every showcase run) don't count.
    practice = showcase.enabled() or (daily_status["played_today"] and payload.practice)
    if daily_status["played_today"] and not practice:
        raise HTTPException(status_code=409, detail="Today's game is already complete. Come back tomorrow.")
    if showcase.enabled() and not payload.case_id:
        # first patient of the run: the scripted demo one; after that, normal random patients
        scenario, scripted = showcase.next_scenario()
        session = game.start(**scenario)
        session.showcase_scripted = scripted
    else:
        session = game.start(payload.case_id)
    session.device_id = device_id
    session.challenge_date = daily_status["challenge_date"]
    session.practice = practice
    content = {"session_id": session.token, **game.public(session)}
    if showcase.enabled():
        content["showcase"] = showcase.intro(session)
    return JSONResponse(content=content)


@router.post("/game/status")
async def game_status(request: Request) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    try:
        status = daily.status(device_id)
    except RuntimeError as error:
        logger.exception("Could not read local daily game status")
        raise HTTPException(status_code=500, detail="Daily game status is unavailable.") from error
    if showcase.enabled():
        status["played_today"] = False  # demo runs: play as many patients as needed
    return JSONResponse(content=status)


@router.post("/game/exam")
async def game_exam(request: Request, payload: GameExamRequest) -> JSONResponse:
    require_allowed_origin(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    result = game.examine(session, payload.action)
    if result is None:
        raise HTTPException(status_code=422, detail="Unknown examination")
    return JSONResponse(content=result)


@router.post("/game/interrupt")
async def game_interrupt(request: Request, payload: GameInterruptRequest) -> JSONResponse:
    """The student talked over the patient: keep only what was heard of the latest reply."""
    require_allowed_origin(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    removed = game.interrupt(session, payload.turn, payload.spoken_chars)
    if removed is None:
        raise HTTPException(status_code=409, detail="Only the patient's latest reply can be interrupted")
    return JSONResponse(content={"removed": removed})


@router.post("/showcase/diagnostics")
async def showcase_diagnostics(request: Request, payload: SessionRequest) -> JSONResponse:
    """Showcase mode only: behaviour checks for the current consultation (latency comes from the browser)."""
    require_allowed_origin(request)
    if not showcase.enabled():
        raise HTTPException(status_code=404, detail="Not found")
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    return JSONResponse(content=showcase.diagnostics(session))


@router.post("/game/finish")
async def game_finish(request: Request, payload: GameFinishRequest) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired. Start a new one.")
    if session.device_id != device_id or session.challenge_date is None:
        raise HTTPException(status_code=403, detail="This consultation belongs to another device.")
    if session.finished and "streak" in session.finished:
        return JSONResponse(content=session.finished)
    result = dict(game.finish(session, payload.diagnosis))
    # How the student talked: scored from the transcript, judged against this patient's personality.
    result["communication"] = None
    api_key = os.getenv("OPENAI_API_KEY")
    if session.transcript and api_key:
        try:
            async with shared_openai(api_key) as client:
                result["communication"] = await feedback.communication_feedback(client, session)
                game.add_communication(result, result["communication"]["overall"])
        except (APIError, ValueError, json.JSONDecodeError):
            logger.exception("Communication feedback failed")
            result["communication_error"] = "Feedback on your communication couldn't be generated this time."
    if session.practice:
        # Practice and showcase runs: saved in their own store (one entry per run), so results,
        # statistics and the share text all work, but the daily game and streak are untouched.
        try:
            daily.record_result(practice_player(device_id, session), session.challenge_date, session.token,
                                result, case_id=session.case_id, patient_mood=session.state.face(),
                                store=PRACTICE_GAMES_FILE)
        except (RuntimeError, ValueError):
            logger.exception("Could not save practice result")
        result["streak"] = daily.status(device_id)["streak"]
        result["practice"] = True
        session.finished = result
        return JSONResponse(content=result)
    try:
        saved_result = daily.record_result(
            device_id,
            session.challenge_date,
            session.token,
            result,
            case_id=session.case_id,
            patient_mood=session.state.face(),
        )
    except daily.DailyGameAlreadyPlayed as error:
        raise HTTPException(status_code=409, detail="Today's game is already complete. Come back tomorrow.") from error
    except (RuntimeError, ValueError) as error:
        logger.exception("Could not save local daily game result")
        raise HTTPException(status_code=500, detail="Your result could not be saved. Please try again.") from error
    result["streak"] = saved_result["streak"]
    session.finished = result
    return JSONResponse(content=result)


@router.post("/game/statistics")
async def game_statistics(request: Request, payload: GameStatisticsRequest) -> JSONResponse:
    require_allowed_origin(request)
    device_id = device_identifier(request)
    session = game.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This consultation has expired.")
    if session.device_id != device_id:
        raise HTTPException(status_code=403, detail="This consultation belongs to another device.")
    if not session.finished or "streak" not in session.finished:
        raise HTTPException(status_code=409, detail="Finish the game before viewing statistics.")
    try:
        if showcase.enabled() and session.showcase_scripted:
            if session.challenge_date is None:
                raise HTTPException(status_code=409, detail="The showcase challenge date is unavailable.")
            current_result = {
                "case_id": session.case_id,
                "challenge_date": session.challenge_date,
                "patient_mood": session.state.face(),
                "score_report": session.finished,
            }
            peers = showcase.statistics_peers(session.case_id, session.challenge_date)
            return JSONResponse(content=daily.statistics_for_results(current_result, peers))
        if session.finished.get("practice"):  # compared with the other practice runs
            return JSONResponse(content=daily.statistics(practice_player(device_id, session), session.token,
                                                         store=PRACTICE_GAMES_FILE))
        return JSONResponse(content=daily.statistics(device_id, session.token))
    except daily.DailyResultNotFound as error:
        raise HTTPException(status_code=404, detail="Statistics are not available for this game.") from error
    except RuntimeError as error:
        logger.exception("Could not read local daily game statistics")
        raise HTTPException(status_code=500, detail="Daily game statistics are unavailable.") from error
