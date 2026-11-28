import json
from datetime import date

import pytest

from vip.backend.game import daily

DEVICE_ID = "c06d5d46-ea70-45e8-9672-0fc7c084a989"
PEER_ONE_ID = "0486de92-29ea-4f2b-8bdf-5877d8fdb784"
PEER_TWO_ID = "a1921ab0-b81e-4248-bc2c-e8be58bb40f9"


def report(score, correct, questions, exams, dimensions=None):
    return {
        "score": score,
        "correct": correct,
        "questions": questions,
        "exams": exams,
        "communication": {"dimensions": dimensions or []},
    }


@pytest.fixture
def daily_database(tmp_path, monkeypatch):
    path = tmp_path / "daily_games.json"
    monkeypatch.setattr(daily, "DAILY_GAMES_FILE", path)
    return path


def test_results_persist_per_device_and_consecutive_days_build_streak(daily_database):
    first = daily.record_result(
        DEVICE_ID, "2026-11-27", "session-1", {"score": 72}, case_id="case-a", patient_mood="calm")
    second = daily.record_result(
        DEVICE_ID, "2026-11-28", "session-2", {"score": 81}, case_id="case-a", patient_mood="calm")

    assert first["streak"] == 1
    assert second["streak"] == 2
    assert second["id"] != DEVICE_ID
    assert daily.status(DEVICE_ID, date(2026, 11, 28)) == {
        "challenge_date": "2026-11-28",
        "played_today": True,
        "streak": 2,
    }
    database = json.loads(daily_database.read_text(encoding="utf-8"))
    assert [item["score_report"]["score"] for item in database["devices"][DEVICE_ID]["results"]] == [72, 81]


def test_streak_resets_after_a_missed_day(daily_database):
    daily.record_result(
        DEVICE_ID, "2026-11-25", "session-1", {"score": 72}, case_id="case-a", patient_mood="calm")
    result = daily.record_result(
        DEVICE_ID, "2026-11-27", "session-2", {"score": 81}, case_id="case-a", patient_mood="calm")

    assert result["streak"] == 1
    assert daily.status(DEVICE_ID, date(2026, 11, 28))["streak"] == 1


def test_a_device_cannot_record_two_games_for_one_date(daily_database):
    first = daily.record_result(
        DEVICE_ID, "2026-11-27", "session-1", {"score": 72}, case_id="case-a", patient_mood="calm")
    retry = daily.record_result(
        DEVICE_ID, "2026-11-27", "session-1", {"score": 10}, case_id="case-a", patient_mood="calm")

    assert retry == first
    with pytest.raises(daily.DailyGameAlreadyPlayed):
        daily.record_result(
            DEVICE_ID, "2026-11-27", "session-2", {"score": 50}, case_id="case-a", patient_mood="calm")


def test_statistics_compare_only_other_devices_for_the_same_patient_and_date(daily_database):
    dimensions = [
        {"id": "empathy", "label": "Empathy", "score": 4},
        {"id": "structure", "label": "Structure", "score": 2},
    ]
    daily.record_result(
        DEVICE_ID, "2026-11-28", "mine",
        report(80, True, 8, 1, dimensions), case_id="case-a", patient_mood="worried")
    daily.record_result(
        PEER_ONE_ID, "2026-11-28", "peer-1",
        report(90, True, 6, 0, [
            {"id": "empathy", "label": "Empathy", "score": 5},
            {"id": "structure", "label": "Structure", "score": 2},
        ]), case_id="case-a", patient_mood="calm")
    daily.record_result(
        PEER_TWO_ID, "2026-11-28", "peer-2",
        report(40, False, 12, 3, [
            {"id": "empathy", "label": "Empathy", "score": 3},
            {"id": "structure", "label": "Structure", "score": 1},
        ]), case_id="case-a", patient_mood="uneasy")
    daily.record_result(
        "57ce9e9e-97f2-4ba5-96c8-69bb4f95b2f3", "2026-11-28", "other-case",
        report(100, True, 2, 0), case_id="case-b", patient_mood="calm")
    daily.record_result(
        "c24f204d-b9a8-459d-a5e4-8e5a749ca96c", "2026-11-27", "other-day",
        report(100, True, 2, 0), case_id="case-a", patient_mood="calm")

    stats = daily.statistics(DEVICE_ID, "mine")

    assert stats["peer_count"] == 2
    assert stats["your_result"]["score"] == 80
    assert stats["your_result"]["patient_mood"] == "worried"
    assert stats["your_result"]["went_well"] == [
        {"label": "Empathy", "score": 4, "other_players": 1}
    ]
    assert stats["your_result"]["needs_work"] == [
        {"label": "Structure", "score": 2, "other_players": 2}
    ]
    assert stats["other_players"] == {
        "diagnosis_correct_count": 1,
        "diagnosis_correct_percentage": 50,
        "average_turns": 9.0,
        "used_exams_count": 1,
        "missed_diagnosis_count": 1,
        "patient_moods": [
            {"mood": "calm", "count": 1},
            {"mood": "uneasy", "count": 1},
        ],
        "communication_feedback_count": 2,
    }
    assert stats["top_percentage"] == 67
