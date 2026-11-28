"""Local JSON persistence for daily results and per-device streaks."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from vip.backend.paths import DAILY_GAMES_FILE

_lock = threading.Lock()


class DailyGameAlreadyPlayed(Exception):
    """The device already has a completed result for this date."""


class DailyResultNotFound(Exception):
    """A completed result for the requested session is not available."""


def _read_database(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "devices": {}}
    try:
        database = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError("The daily game database could not be read.") from error
    if (
        not isinstance(database, dict)
        or database.get("schema_version") != 1
        or not isinstance(database.get("devices"), dict)
    ):
        raise RuntimeError("The daily game database has an invalid format.")
    return database


def _write_database(path: Path, database: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f"{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = temporary_file.name
            json.dump(database, temporary_file, ensure_ascii=False, indent=2)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    except OSError as error:
        raise RuntimeError("The daily game database could not be saved.") from error
    finally:
        if temporary_path and os.path.exists(temporary_path):
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass


def _device(database: dict[str, Any], device_id: str) -> dict[str, Any] | None:
    device = database["devices"].get(device_id)
    if device is None:
        return None
    if not isinstance(device, dict) or not isinstance(device.get("results"), list):
        raise RuntimeError("The daily game database has an invalid device record.")
    return device


def status(device_id: str, today: date | None = None) -> dict[str, Any]:
    current_date = today or date.today()
    challenge_date = current_date.isoformat()
    yesterday = (current_date - timedelta(days=1)).isoformat()
    with _lock:
        database = _read_database(DAILY_GAMES_FILE)
        device = _device(database, device_id)
        if device is None:
            return {"challenge_date": challenge_date, "played_today": False, "streak": 0}
        results = device["results"]
        played_today = any(
            isinstance(result, dict) and result.get("challenge_date") == challenge_date
            for result in results
        )
        last_played_date = device.get("last_played_date")
        streak = device.get("streak", 0) if last_played_date in {challenge_date, yesterday} else 0
    return {"challenge_date": challenge_date, "played_today": played_today, "streak": streak}


def record_result(
    device_id: str,
    challenge_date: str,
    session_id: str,
    score_report: dict[str, Any],
    *,
    case_id: str,
    patient_mood: str,
    store: Path | None = None,
) -> dict[str, Any]:
    """`store`: another database file (showcase demo runs use their own)."""
    store = store or DAILY_GAMES_FILE
    challenge_date = date.fromisoformat(challenge_date).isoformat()
    with _lock:
        database = _read_database(store)
        device = _device(database, device_id)
        if device is None:
            device = {
                "id": str(uuid.uuid4()),
                "streak": 0,
                "last_played_date": None,
                "results": [],
            }
            database["devices"][device_id] = device

        existing = next(
            (item for item in device["results"] if item.get("challenge_date") == challenge_date),
            None,
        )
        if existing:
            if existing.get("session_id") == session_id:
                return {**existing, "streak": existing.get("streak", device.get("streak", 0))}
            raise DailyGameAlreadyPlayed

        result = {
            "id": str(uuid.uuid4()),
            "game_id": "patient_interview",
            "challenge_date": challenge_date,
            "session_id": session_id,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "case_id": case_id,
            "patient_mood": patient_mood,
            "score_report": score_report,
        }
        device["results"].append(result)
        played_dates = {
            date.fromisoformat(item["challenge_date"])
            for item in device["results"]
        }
        latest_date = max(played_dates)
        streak = 1
        previous_date = latest_date - timedelta(days=1)
        while previous_date in played_dates:
            streak += 1
            previous_date -= timedelta(days=1)
        device["streak"] = streak
        device["last_played_date"] = latest_date.isoformat()
        result["streak"] = streak
        _write_database(store, database)
    return result


def _metric(report: dict[str, Any], key: str) -> int | None:
    value = report.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _communication_dimensions(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    communication = report.get("communication")
    dimensions = communication.get("dimensions") if isinstance(communication, dict) else None
    if not isinstance(dimensions, list):
        return {}
    return {
        dimension["id"]: dimension
        for dimension in dimensions
        if isinstance(dimension, dict)
        and isinstance(dimension.get("id"), str)
        and isinstance(dimension.get("score"), int)
        and not isinstance(dimension.get("score"), bool)
    }


def statistics(device_id: str, session_id: str, store: Path | None = None) -> dict[str, Any]:
    with _lock:
        database = _read_database(store or DAILY_GAMES_FILE)
        device = _device(database, device_id)
        current = next(
            (item for item in device["results"] if item.get("session_id") == session_id),
            None,
        ) if device else None
        if not current or not current.get("case_id") or not current.get("challenge_date"):
            raise DailyResultNotFound

        peers = []
        for other_device_id, other_device in database["devices"].items():
            if other_device_id == device_id:
                continue
            if not isinstance(other_device, dict) or not isinstance(other_device.get("results"), list):
                raise RuntimeError("The daily game database has an invalid device record.")
            peers.extend(
                result
                for result in other_device["results"]
                if isinstance(result, dict)
                and result.get("case_id") == current["case_id"]
                and result.get("challenge_date") == current["challenge_date"]
            )

    return statistics_for_results(current, peers)


def statistics_for_results(current: dict[str, Any], peers: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate one completed result with a same-case, same-date peer cohort."""
    if not current.get("case_id") or not current.get("challenge_date"):
        raise DailyResultNotFound
    peers = [
        result
        for result in peers
        if result.get("case_id") == current["case_id"]
        and result.get("challenge_date") == current["challenge_date"]
    ]

    own_report = current.get("score_report")
    own_report = own_report if isinstance(own_report, dict) else {}
    peer_reports = [
        result["score_report"] if isinstance(result.get("score_report"), dict) else {}
        for result in peers
    ]
    own_score = _metric(own_report, "score")
    peer_scores = [score for report in peer_reports if (score := _metric(report, "score")) is not None]
    top_percentage = None
    if own_score is not None and peer_scores:
        rank_count = 1 + sum(score >= own_score for score in peer_scores)
        top_percentage = round(rank_count / (len(peer_scores) + 1) * 100)

    peer_turns = [turns for report in peer_reports if (turns := _metric(report, "questions")) is not None]
    correct_count = sum(report.get("correct") is True for report in peer_reports)
    missed_count = sum(report.get("correct") is False for report in peer_reports)
    exams_used_count = sum((_metric(report, "exams") or 0) > 0 for report in peer_reports)

    mood_counts: dict[str, int] = {}
    for result in peers:
        mood = result.get("patient_mood")
        if isinstance(mood, str):
            mood_counts[mood] = mood_counts.get(mood, 0) + 1

    own_dimensions = _communication_dimensions(own_report)
    peer_feedback_count = 0
    went_well_counts: dict[str, int] = {}
    needs_work_counts: dict[str, int] = {}
    for report in peer_reports:
        dimensions = _communication_dimensions(report)
        if dimensions:
            peer_feedback_count += 1
        for dimension_id, dimension in dimensions.items():
            score = dimension["score"]
            if score >= 4:
                went_well_counts[dimension_id] = went_well_counts.get(dimension_id, 0) + 1
            if score <= 2:
                needs_work_counts[dimension_id] = needs_work_counts.get(dimension_id, 0) + 1

    went_well = [
        {
            "label": dimension.get("label", dimension_id),
            "score": dimension["score"],
            "other_players": went_well_counts.get(dimension_id, 0),
        }
        for dimension_id, dimension in own_dimensions.items()
        if dimension["score"] >= 4
    ]
    needs_work = [
        {
            "label": dimension.get("label", dimension_id),
            "score": dimension["score"],
            "other_players": needs_work_counts.get(dimension_id, 0),
        }
        for dimension_id, dimension in own_dimensions.items()
        if dimension["score"] <= 2
    ]
    own_turns = _metric(own_report, "questions")
    own_exams = _metric(own_report, "exams")

    return {
        "challenge_date": current["challenge_date"],
        "peer_count": len(peers),
        "your_result": {
            "score": own_score,
            "diagnosis_correct": own_report.get("correct") is True,
            "turns": own_turns,
            "exams": own_exams,
            "patient_mood": current.get("patient_mood"),
            "went_well": went_well,
            "needs_work": needs_work,
        },
        "other_players": {
            "diagnosis_correct_count": correct_count,
            "diagnosis_correct_percentage": round(correct_count / len(peers) * 100) if peers else None,
            "average_turns": round(sum(peer_turns) / len(peer_turns), 1) if peer_turns else None,
            "used_exams_count": exams_used_count,
            "missed_diagnosis_count": missed_count,
            "patient_moods": [
                {"mood": mood, "count": count}
                for mood, count in sorted(mood_counts.items(), key=lambda item: (-item[1], item[0]))
            ],
            "communication_feedback_count": peer_feedback_count,
        },
        "top_percentage": top_percentage,
    }
