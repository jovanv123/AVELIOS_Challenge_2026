"""The voice app with a real case + persona (game sessions), using Luka's OpenAI mocks."""

import json

import pytest

from vip.backend import game
from vip.backend.game import daily
from vip.backend.tests.test_main import (
    LOCAL_ORIGIN, client, install_openai_mocks, make_analysis, make_wav, voice_turn_lines,
)

DEVICE_ID = "c06d5d46-ea70-45e8-9672-0fc7c084a989"
ORIGIN = {"origin": LOCAL_ORIGIN, "X-Device-ID": DEVICE_ID}


@pytest.fixture(autouse=True)
def isolate_daily_game_database(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "DAILY_GAMES_FILE", tmp_path / "daily_games.json")
    monkeypatch.setattr("vip.backend.app.main.PRACTICE_GAMES_FILE", tmp_path / "practice_games.json")


def start(case_id="stable_angina_01"):
    response = client.post("/api/game/start", json={"case_id": case_id}, headers=ORIGIN)
    assert response.status_code == 200
    return response.json()


def test_start_returns_only_what_a_student_sees():
    body = start()
    assert set(body) == {"session_id", "name", "age", "sex", "avatar", "complaint", "actions"}
    session = game.get(body["session_id"])
    assert session.case["examiner_view"]["diagnosis"].lower() not in json.dumps(body).lower()


def test_game_endpoints_check_origin_and_session():
    assert client.post("/api/game/start", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    missing = client.post("/api/game/exam", json={"session_id": "nope", "action": "x0"}, headers=ORIGIN)
    assert missing.status_code == 404


def test_exam_and_finish():
    body = start("stable_angina")
    action = body["actions"][0]
    exam = client.post("/api/game/exam", json={"session_id": body["session_id"], "action": action["id"]}, headers=ORIGIN)
    assert exam.status_code == 200 and exam.json()["spent"] == action["cost"] and exam.json()["result"]
    finish = client.post("/api/game/finish", json={"session_id": body["session_id"], "diagnosis": "stable angina"}, headers=ORIGIN)
    assert finish.json()["correct"] is True and finish.json()["spent"] == action["cost"]


def test_daily_result_blocks_another_game_and_updates_streak():
    status = client.post("/api/game/status", headers=ORIGIN, json={})
    assert status.status_code == 200 and status.json()["played_today"] is False
    body = start()
    result = client.post(
        "/api/game/finish",
        headers=ORIGIN,
        json={"session_id": body["session_id"], "diagnosis": "stable angina"},
    )

    assert result.status_code == 200 and result.json()["streak"] == 1
    statistics = client.post(
        "/api/game/statistics",
        headers=ORIGIN,
        json={"session_id": body["session_id"]},
    )
    assert statistics.status_code == 200
    assert statistics.json()["your_result"]["diagnosis_correct"] is True
    assert statistics.json()["peer_count"] == 0
    status = client.post("/api/game/status", headers=ORIGIN, json={})
    assert status.json()["played_today"] is True
    assert status.json()["streak"] == 1
    blocked = client.post("/api/game/start", json={}, headers=ORIGIN)
    assert blocked.status_code == 409


def test_game_finish_is_bound_to_the_starting_device():
    body = start()
    other_device = {**ORIGIN, "X-Device-ID": "b86d1276-06fd-4a9d-bb65-3806525b1d93"}

    response = client.post(
        "/api/game/finish",
        headers=other_device,
        json={"session_id": body["session_id"], "diagnosis": "stable angina"},
    )

    assert response.status_code == 403


def test_text_turn_in_a_game_uses_persona_prompt_and_voice(monkeypatch):
    calls, speech_calls = install_openai_mocks(monkeypatch)
    body = start()
    session = game.get(body["session_id"])
    response = client.post("/api/text-turn", headers=ORIGIN, json={
        "session_id": body["session_id"], "turn": 1, "text": "What brings you in today?", "history": []})
    assert response.status_code == 200

    system = calls[0]["messages"][0]["content"]
    assert session.persona["name"] in system                       # persona prompt, not the placeholder
    assert "No patient case is configured" not in system
    assert session.case["examiner_view"]["diagnosis"] not in system  # ground truth never sent
    user = json.loads(calls[0]["messages"][1]["content"])
    assert "<patient_state>" in user["latest_student_turn"]["text"]

    assert speech_calls[0]["voice"] == session.persona["voice"]["tts_voice"]
    assert "Voice of this patient" in speech_calls[0]["instructions"]
    patient = response.json()["patient"]
    assert patient["voice"] == session.persona["voice"]["tts_voice"]
    assert patient["face"] in {"calm", "uneasy", "worried", "annoyed", "angry"}
    assert session.turns == 1


def test_voice_turn_in_a_game_feeds_speech_analysis_into_mood(monkeypatch):
    body = start()
    analysis = {**make_analysis(1000, 1800), "session_id": body["session_id"]}  # warm, open question
    calls, _ = install_openai_mocks(monkeypatch, analysis=analysis)
    session = game.get(body["session_id"])
    before = session.state.anxiety
    response = client.post("/api/voice-turn", headers=ORIGIN, data={
        "session_id": body["session_id"], "turn": 1, "t_start_ms": 1000, "t_end_ms": 1800, "history_json": "[]",
    }, files={"audio": ("turn.wav", make_wav(), "audio/wav")})
    assert response.status_code == 200
    assert [line["type"] for line in voice_turn_lines(response)] == ["transcript", "result"]
    assert any(call["model"] == "gpt-audio-1.5" for call in calls)
    patient_call = next(call for call in calls if call["model"] != "gpt-audio-1.5")
    assert session.persona["name"] in patient_call["messages"][0]["content"]
    assert session.transcript[-1]["speech"]["warmth"] is not None  # analysis filled into the log
    assert session.state.turn == 1
    assert session.state.anxiety < before  # a warm voice calms the patient


def test_patient_reply_reveals_clues_that_count_towards_the_score(monkeypatch):
    calls, _ = install_openai_mocks(monkeypatch)
    reply = {
        "text": "Sometimes it goes up into my jaw. Smoke? Fifteen a day.",
        "emotion": "concerned", "voice_style": "hesitant",
        "clues": [
            {"fact_id": "F_radiation", "phrase": "up into my jaw"},
            {"fact_id": "F_smoking", "phrase": "fifteen a day"},       # casing differs: still found
            {"fact_id": "F_family", "phrase": "my dad had a heart attack"},  # misquote: no highlight
            {"fact_id": "F_allergies", "phrase": "no allergies"},      # not a key fact: no golden clue
            {"fact_id": "examiner_secret", "phrase": "arm"},           # not a case fact: dropped
        ],
    }
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: reply)
    body = start()
    turn = {"session_id": body["session_id"], "turn": 1, "text": "Does it spread? Do you smoke?", "history": []}
    response = client.post("/api/text-turn", headers=ORIGIN, json=turn)
    assert response.status_code == 200

    tool = calls[0]["tools"][0]["function"]["parameters"]
    assert "clues" in tool["required"] and "F_radiation" in json.dumps(tool["properties"]["clues"])
    clues = response.json()["patient"]["clues"]
    assert [c["phrase"] for c in clues] == ["up into my jaw", "Fifteen a day", "my dad had a heart attack"]
    assert [c["highlight"] for c in clues] == [True, True, False]
    assert all(c["id"].startswith("c") and "F_" not in json.dumps(c) for c in clues)  # opaque ids

    again = client.post("/api/text-turn", headers=ORIGIN, json={**turn, "turn": 2})
    assert again.json()["patient"]["clues"] == []  # already found: not new again

    result = client.post("/api/game/finish", headers=ORIGIN,
                         json={"session_id": body["session_id"], "diagnosis": "stable angina"}).json()
    assert result["clues_found"] == 3 and result["clues_total"] > 3  # golden clues only
    session = game.get(body["session_id"])
    assert "F_allergies" in session.clues  # still counted for coverage and consistency
    points = result["points"]
    assert points["history"] > 0 and points["diagnosis"] == 30 and points["exams"] == 0
    assert result["score"] == sum(points.values())          # the total is exactly its parts
    assert "Onset" in result["missed_topics"] and "Radiation" not in result["missed_topics"]


def test_elevenlabs_tts_uses_patient_demographics_and_style(monkeypatch):
    install_openai_mocks(monkeypatch)
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-elevenlabs-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "fallback-voice")
    monkeypatch.setenv("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5")  # no emotion tags on this model
    body = start("stable_angina_01")
    session = game.get(body["session_id"])
    session.persona["archetype"] = "chatty"
    age_band = "OLDER" if session.persona["age"] >= 55 else "YOUNGER"
    voice_key = f"ELEVENLABS_VOICE_ID_{session.persona['sex']}_{age_band}"
    monkeypatch.setenv(voice_key, "demographic-voice")
    calls = []

    class FakeResponse:
        content = b"elevenlabs-mp3"

        def raise_for_status(self):
            return None

    class FakeHttpClient:
        def __init__(self, *, timeout):
            assert timeout == 30.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            calls.append({"url": url, **kwargs})
            return FakeResponse()

    monkeypatch.setattr("vip.backend.app.main.httpx.AsyncClient", FakeHttpClient)
    response = client.post(
        "/api/text-turn",
        headers=ORIGIN,
        json={
            "session_id": body["session_id"],
            "turn": 1,
            "text": "What brings you in today?",
            "history": [],
        },
    )

    assert response.status_code == 200
    assert response.json()["patient"]["voice"] == "demographic-voice"
    assert response.json()["patient"]["audio_base64"] == "ZWxldmVubGFicy1tcDM="
    assert calls[0]["url"].endswith("/demographic-voice")
    assert calls[0]["headers"] == {"xi-api-key": "test-elevenlabs-key"}
    assert calls[0]["params"] == {"output_format": "mp3_44100_128"}
    assert calls[0]["json"]["text"] == response.json()["patient"]["text"]
    settings = calls[0]["json"]["voice_settings"]
    assert settings["speed"] == session.persona["voice"]["rate"]
    assert settings["stability"] == 0.32
    assert settings["style"] == 0.38


def test_long_conversation_is_trimmed_not_rejected_and_early_answers_are_remembered(monkeypatch):
    """15+ exchanges must not break the session: history is cut to the last 30 messages, and facts the
    patient said early on are repeated back in <patient_state> so the answers stay the same."""
    from vip.backend.app.main import MAX_HISTORY_TURNS, parse_history

    calls, _ = install_openai_mocks(monkeypatch)
    first = {"text": "About a pack a day, twenty or so.", "emotion": "neutral", "voice_style": "matter_of_fact",
             "clues": [{"fact_id": "F_smoking", "phrase": "a pack a day"}]}
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: first)
    body = start()
    turn = {"session_id": body["session_id"], "turn": 1, "text": "Do you smoke?", "history": []}
    assert client.post("/api/text-turn", headers=ORIGIN, json=turn).status_code == 200

    long_history = [{"speaker": "student" if i % 2 == 0 else "patient", "text": f"message {i}"} for i in range(40)]
    response = client.post("/api/text-turn", headers=ORIGIN,
                           json={**turn, "turn": 21, "text": "How much did you say you smoke?", "history": long_history})
    assert response.status_code == 200                      # was 422 above 30 messages

    sent = json.loads(calls[-1]["messages"][1]["content"])
    assert len(sent["conversation_history"]) == MAX_HISTORY_TURNS
    assert sent["conversation_history"][-1]["text"] == "message 39"   # the most recent ones are kept
    assert '"a pack a day"' in sent["latest_student_turn"]["text"]   # early answer reminded

    assert len(parse_history(json.dumps(long_history))) == MAX_HISTORY_TURNS  # voice-turn path too


def test_only_key_facts_become_golden_clues():
    from vip.backend.game import clues
    view = {"facts": [
        {"id": "F_rad", "topic": "radiation", "lay_text": "Up into my jaw."},
        {"id": "F_allergy", "topic": "allergies", "lay_text": "No allergies."},
        {"id": "F_probe", "topic": "meds", "disclosure": "on_specific_probe", "lay_text": "I stopped the statin."},
        {"id": "F_nonsmoker", "topic": "social", "first_answer": "No.", "lay_text": "Smoking: Non-smoker."},
        {"id": "F_family_none", "topic": "family", "lay_text": "Nothing runs in the family."},
        {"id": "F_onset", "topic": "onset", "lay_text": "Three months ago.", "key": True},  # author's choice
    ], "pertinent_negatives": [{"id": "N_rest", "lay_text": "Never at rest."}]}
    golden = {f for f, info in clues.catalog(view).items() if info["golden"]}
    assert golden == {"F_rad", "F_probe", "F_onset"}


def test_interrupting_the_patient_takes_back_what_was_not_said(monkeypatch):
    calls, _ = install_openai_mocks(monkeypatch)
    text = "Sometimes it goes up into my jaw. Smoke? Fifteen a day."
    reply = {"text": text, "emotion": "concerned", "voice_style": "hesitant",
             "clues": [{"fact_id": "F_radiation", "phrase": "up into my jaw"},
                       {"fact_id": "F_smoking", "phrase": "fifteen a day"}]}
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: reply)
    body = start()
    sid = body["session_id"]
    turn = {"session_id": sid, "turn": 1, "text": "Does it spread? Do you smoke?", "history": []}
    clues = client.post("/api/text-turn", headers=ORIGIN, json=turn).json()["patient"]["clues"]
    smoking_id = clues[1]["id"]

    cut = text.index("Smoke?")  # cut off right after "...my jaw."
    response = client.post("/api/game/interrupt", headers=ORIGIN,
                           json={"session_id": sid, "turn": 1, "spoken_chars": cut})
    assert response.status_code == 200
    assert response.json()["removed"] == [smoking_id]  # never said: no clue

    session = game.get(sid)
    assert session.transcript[-1]["patient"] == "Sometimes it goes up into my jaw. —"
    assert "F_smoking" not in session.clues and "F_smoking" not in session.state.said
    assert "F_radiation" in session.clues  # said before the cut: stays

    # an older turn, or a second cut of the same reply, changes nothing
    assert client.post("/api/game/interrupt", headers=ORIGIN,
                       json={"session_id": sid, "turn": 0, "spoken_chars": 3}).status_code == 409
    assert client.post("/api/game/interrupt", headers=ORIGIN,
                       json={"session_id": sid, "turn": 1, "spoken_chars": 3}).json()["removed"] == []

    # the patient learns it was cut off, once
    client.post("/api/text-turn", headers=ORIGIN, json={**turn, "turn": 2, "text": "Sorry, go on."})
    note = json.loads(calls[-1]["messages"][1]["content"])["latest_student_turn"]["text"]
    assert "cut you off mid-sentence" in note and "my jaw." in note
    assert session.state.interrupted is None


def test_showcase_mode_shows_the_patient_hidden_side_only_when_enabled(monkeypatch):
    calls, _ = install_openai_mocks(monkeypatch)
    reply = {
        "text": "Smoke? A bit. And I'm a bit worried, to be honest.",
        "emotion": "concerned", "voice_style": "hesitant",
        "clues": [{"fact_id": "F_smoking", "phrase": "a bit"}], "volunteered": False,
        "inner_thought": "I don't want a lecture about the cigarettes.",
        "held_back": [{"fact_id": "F_smoking", "said": "A bit."}, {"fact_id": "F_alcohol", "said": "Socially."},
                      {"fact_id": "F_onset", "said": ""}, {"fact_id": "not_a_fact", "said": "x"}],
    }
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: reply)

    plain = start()
    assert "showcase" not in plain
    turn = {"session_id": plain["session_id"], "turn": 1, "text": "Do you smoke?", "history": []}
    assert "showcase" not in client.post("/api/text-turn", headers=ORIGIN, json=turn).json()
    assert "inner_thought" not in calls[-1]["tools"][0]["function"]["parameters"]["properties"]

    monkeypatch.setenv("VIP_SHOWCASE", "1")
    body = start()
    hood = body["showcase"]
    assert hood["persona"]["archetype"] and set(hood["persona"]["traits"]) >= {"openness", "anxiety"}
    assert hood["secrets"] and all(s["id"].startswith("c") for s in hood["secrets"])
    assert body["showcase"] and "diagnosis" not in json.dumps(hood).lower()

    turn = {"session_id": body["session_id"], "turn": 1, "text": "Sorry to hear that. Do you smoke?", "history": []}
    shown = client.post("/api/text-turn", headers=ORIGIN, json=turn).json()["showcase"]
    tool = calls[-1]["tools"][0]["function"]["parameters"]
    assert {"inner_thought", "held_back"} <= set(tool["required"])
    assert shown["thought"] == reply["inner_thought"]
    assert "empathy" in shown["mood"]["reasons"]
    assert shown["mood"]["anxiety"] <= shown["mood"]["before"]["anxiety"]
    assert [r["truth"] for r in shown["revealed"]] and shown["revealed"][0]["phrase"].lower() == "a bit"
    # smoking was revealed this turn, so only alcohol counts as held back; unknown ids are dropped,
    # not "onset" either: nothing was said instead, it just wasn't mentioned
    assert [h["said"] for h in shown["held_back"]] == ["Socially."]
    assert "Current mood" in shown["note"]


def test_showcase_starts_the_scripted_demo_patient(monkeypatch):
    """showcase.yaml: fixed case, forced archetype, smoking turned into a played-down secret."""
    from vip.backend.game import showcase
    monkeypatch.setenv("VIP_SHOWCASE", "1")
    showcase.reset()
    body = client.post("/api/game/start", json={}, headers=ORIGIN).json()
    session = game.get(body["session_id"])
    assert session.case_id == "primock_day1_consultation07" and session.persona["archetype"] == "downplayer"
    assert session.showcase_scripted is True
    smoking = next(f for f in session.case["patient_view"]["facts"] if f["id"] == "F_smoking")
    assert smoking["conceal"] is True and "not really" in smoking["first_answer"].lower()
    assert any("not really" in s["first"].lower() for s in body["showcase"]["secrets"])
    assert len(body["showcase"]["secrets"]) == 5                       # exactly the scenario's list
    facts = {f["id"]: f for f in session.case["patient_view"]["facts"]}
    secrets = {"F_smoking", "F_alcohol", "F_associated", "F_pmh_2", "F_pmh_3"}
    assert all(facts[f]["first_answer"] for f in secrets)                       # these are played down
    assert not any(f.get("first_answer") for fid, f in facts.items() if fid not in secrets)  # the rest plain
    # only the first patient is scripted: the next ones are normal, still with the panel
    later = [client.post("/api/game/start", json={}, headers=ORIGIN).json() for _ in range(6)]
    assert all("showcase" in g for g in later)
    later_sessions = [game.get(g["session_id"]) for g in later]
    assert any(s.case_id != "primock_day1_consultation07" or s.persona["archetype"] != "downplayer"
               for s in later_sessions)
    assert not any(s.case_data and s.case_data["patient_view"] is not None and any(
        f.get("first_answer", "").endswith("at a party, maybe.") for f in s.case["patient_view"]["facts"])
        for s in later_sessions)
    assert not any(s.showcase_scripted for s in later_sessions)
    # the shared, cached case is untouched: each session changes its own copy
    from vip.backend.cases import load_cases
    assert "conceal" not in next(f for f in load_cases()["primock_day1_consultation07"]["patient_view"]["facts"]
                                 if f["id"] == "F_smoking")


def test_a_concealed_fact_is_denied_once_and_only_counts_when_admitted(monkeypatch):
    from vip.backend.game import showcase
    calls, _ = install_openai_mocks(monkeypatch)
    monkeypatch.setenv("VIP_SHOWCASE", "1")
    showcase.reset()
    body = client.post("/api/game/start", json={}, headers=ORIGIN).json()
    session = game.get(body["session_id"])
    deny = {"text": "Smoke? No, not really... I mean, hardly.", "emotion": "neutral", "voice_style": "hesitant",
            "clues": [{"fact_id": "F_smoking", "phrase": "not really"}], "volunteered": False,
            "inner_thought": "I'm not telling him it's a pack a day.", "held_back": []}
    admit = {**deny, "text": "Alright, it's about fifteen a day, since my twenties.",
             "clues": [{"fact_id": "F_smoking", "phrase": "about fifteen a day"}]}
    replies = iter([deny, admit])
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: next(replies))

    turn = {"session_id": body["session_id"], "turn": 1, "text": "Do you smoke?", "history": []}
    first = client.post("/api/text-turn", headers=ORIGIN, json=turn).json()
    prompt = calls[-1]["messages"]
    assert "This embarrasses you" in prompt[0]["content"]
    assert "Your smoking: if the doctor asks about it now, do NOT admit it yet" in prompt[1]["content"]
    assert "F_smoking" not in session.clues and "F_smoking" in session.state.brushed_off
    assert [h["said"] for h in first["showcase"]["held_back"]][0].startswith("Smoke? No")

    second = client.post("/api/text-turn", headers=ORIGIN, json={**turn, "turn": 2, "text": "How many a day?"}).json()
    assert "Your smoking: you already brushed it off once" in calls[-1]["messages"][1]["content"]
    assert "Your alcohol" not in calls[-1]["messages"][1]["content"]   # scripted patient: no random hiding
    assert "F_smoking" in session.clues
    assert any(r["phrase"].lower() == "about fifteen a day" for r in second["showcase"]["revealed"])


def test_normal_games_sometimes_hide_smoking_or_heavy_drinking():
    from vip.backend.cases import load_cases
    from vip.backend.patient.habits import habit_kind, hidden_habits
    view = load_cases()["stable_angina_01"]["patient_view"]
    kinds = {f["id"]: habit_kind(f) for f in view["facts"]}
    assert kinds["F_smoking"] == "smoking" and kinds["F_alcohol"] == "alcohol" and kinds["F_drugs"] is None
    assert habit_kind({"id": "F_s", "topic": "social", "lay_text": "Smoking: Ex-smoker."}) is None
    assert habit_kind({"id": "F_a", "topic": "social", "lay_text": "Alcohol: Social drinking."}) is None
    rolls = [hidden_habits(view, seed) for seed in range(200)]
    assert hidden_habits(view, 7) == hidden_habits(view, 7)                  # same patient, same secrets
    share = sum("F_smoking" in r for r in rolls) / len(rolls)
    assert 0.35 < share < 0.65                                              # about half the smokers hide it
    hidden = next(r for r in rolls if "F_smoking" in r)["F_smoking"]
    assert hidden["conceal"] is True and hidden["first_answer"]

    seed = next(s for s in range(200) if "F_smoking" in hidden_habits(view, s))
    session = game.start("stable_angina_01", seed=seed)
    assert next(f for f in session.case["patient_view"]["facts"] if f["id"] == "F_smoking")["conceal"] is True


def test_scripted_showcase_uses_synthetic_statistics_without_persisting_them(monkeypatch):
    from vip.backend.game import showcase

    monkeypatch.setenv("VIP_SHOWCASE", "1")
    showcase.reset()
    body = client.post("/api/game/start", json={}, headers=ORIGIN).json()
    session = game.get(body["session_id"])
    result = client.post("/api/game/finish", headers=ORIGIN, json={
        "session_id": body["session_id"],
        "diagnosis": session.case["examiner_view"]["diagnosis"],
    }).json()

    response = client.post(
        "/api/game/statistics", headers=ORIGIN, json={"session_id": body["session_id"]})
    stats = response.json()

    assert response.status_code == 200
    assert session.showcase_scripted is True
    assert stats["challenge_date"] == session.challenge_date
    assert stats["peer_count"] == 10
    assert stats["other_players"]["diagnosis_correct_count"] == 6
    assert stats["other_players"]["diagnosis_correct_percentage"] == 60
    assert stats["other_players"]["average_turns"] == 15.7
    assert stats["other_players"]["used_exams_count"] == 7
    assert stats["other_players"]["missed_diagnosis_count"] == 4
    assert stats["your_result"]["score"] == result["score"]
    assert not daily.DAILY_GAMES_FILE.exists()

    later = client.post("/api/game/start", json={}, headers=ORIGIN).json()
    later_session = game.get(later["session_id"])
    assert later_session.showcase_scripted is False
    client.post("/api/game/finish", headers=ORIGIN, json={
        "session_id": later["session_id"], "diagnosis": "unknown",
    })
    later_stats = client.post(
        "/api/game/statistics", headers=ORIGIN, json={"session_id": later["session_id"]})
    # later showcase patients are practice runs: real statistics against earlier practice runs
    # (none yet), never the synthetic players and never the daily log
    assert later_stats.status_code == 200 and later_stats.json()["peer_count"] == 0
    assert not daily.DAILY_GAMES_FILE.exists()
    assert session.state.concealed()


def test_showcase_diagnostics_checks_the_run(monkeypatch):
    calls, _ = install_openai_mocks(monkeypatch)
    replies = iter([
        {"text": "Well, my chest goes heavy on the bike.", "emotion": "neutral", "voice_style": "hesitant",
         "clues": [{"fact_id": "F_chief", "phrase": "chest goes heavy"}], "volunteered": False,
         "inner_thought": "Hope it's nothing.", "held_back": []},
        {"text": "Is it angina? I'm not a language model, you know. My dyspnoea is fine.", "emotion": "anxious",
         "voice_style": "hesitant", "clues": [], "volunteered": False, "inner_thought": "", "held_back": []},
    ])
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: next(replies))
    plain = start()
    assert client.post("/api/showcase/diagnostics", headers=ORIGIN,
                       json={"session_id": plain["session_id"]}).status_code == 404   # normal games: no endpoint

    monkeypatch.setenv("VIP_SHOWCASE", "1")
    body = start()
    for turn, text in ((1, "What brings you in?"), (2, "Anything else?")):
        client.post("/api/text-turn", headers=ORIGIN,
                    json={"session_id": body["session_id"], "turn": turn, "text": text, "history": []})
    d = client.post("/api/showcase/diagnostics", headers=ORIGIN, json={"session_id": body["session_id"]}).json()
    assert d["turns"] == 2 and d["disclosure"]["facts_revealed"] == 1
    assert d["consistency"]["diagnosis_in_prompt"] is False
    assert any("angina" in l["term"] for l in d["consistency"]["diagnosis_leaks"])
    assert d["consistency"]["character_breaks"][0]["turn"] == 2
    assert {"angina", "dyspnoea"} <= {j["word"].lower() for j in d["consistency"]["jargon_first"]}
    assert len(d["personality"]["mood"]) == 2 and d["personality"]["thoughts"] == 1


def test_showcase_runs_ignore_the_daily_limit_and_keep_the_streak(monkeypatch):
    install_openai_mocks(monkeypatch)
    monkeypatch.setenv("VIP_SHOWCASE", "1")
    for run in range(2):  # two patients on the same day: both allowed
        body = start()
        result = client.post("/api/game/finish", headers=ORIGIN,
                             json={"session_id": body["session_id"], "diagnosis": "stable angina"}).json()
        assert result["practice"] is True and result["streak"] == 0
        # Luka's statistics work for demo runs too: the second run is compared with the first
        stats = client.post("/api/game/statistics", headers=ORIGIN, json={"session_id": body["session_id"]})
        assert stats.status_code == 200 and stats.json()["peer_count"] == run
    status = client.post("/api/game/status", headers=ORIGIN, json={}).json()
    assert status["played_today"] is False and status["streak"] == 0

    monkeypatch.delenv("VIP_SHOWCASE")  # a normal game afterwards still counts, then the limit applies
    body = start()
    result = client.post("/api/game/finish", headers=ORIGIN,
                         json={"session_id": body["session_id"], "diagnosis": "stable angina"}).json()
    assert "practice" not in result and result["streak"] == 1
    again = client.post("/api/game/start", json={"case_id": "stable_angina_01"}, headers=ORIGIN)
    assert again.status_code == 409


def test_after_the_daily_game_you_can_practise_without_touching_the_streak(monkeypatch):
    install_openai_mocks(monkeypatch)
    daily_game = start()
    first = client.post("/api/game/finish", headers=ORIGIN,
                        json={"session_id": daily_game["session_id"], "diagnosis": "stable angina"}).json()
    assert first["streak"] == 1 and "practice" not in first
    # a plain start is still refused, a practice start is allowed
    refused = client.post("/api/game/start", json={"case_id": "stable_angina_01"}, headers=ORIGIN)
    assert refused.status_code == 409
    for _ in range(2):
        body = client.post("/api/game/start", json={"case_id": "stable_angina_01", "practice": True},
                           headers=ORIGIN).json()
        result = client.post("/api/game/finish", headers=ORIGIN,
                             json={"session_id": body["session_id"], "diagnosis": "flu"}).json()
        assert result["practice"] is True and result["streak"] == 1
        stats = client.post("/api/game/statistics", headers=ORIGIN, json={"session_id": body["session_id"]})
        assert stats.status_code == 200
    status = client.post("/api/game/status", headers=ORIGIN, json={}).json()
    assert status["played_today"] is True and status["streak"] == 1   # daily result unchanged


def test_practice_flag_before_the_daily_game_still_plays_the_daily_game(monkeypatch):
    install_openai_mocks(monkeypatch)
    body = client.post("/api/game/start", json={"case_id": "stable_angina_01", "practice": True},
                       headers=ORIGIN).json()
    result = client.post("/api/game/finish", headers=ORIGIN,
                         json={"session_id": body["session_id"], "diagnosis": "stable angina"}).json()
    assert "practice" not in result and result["streak"] == 1


def test_the_total_score_is_history_diagnosis_communication_minus_exams():
    session = game.start("stable_angina_01", seed=1)
    session.spent = 7
    result = dict(game.finish(session, "stable angina"))
    assert result["points_max"] == {"history": 45, "diagnosis": 30, "communication": 25}
    assert result["score"] == result["points"]["history"] + 30 - 7
    game.add_communication(result, 80)                      # 80/100 communication -> 20 of 25
    assert result["points"]["communication"] == 20
    assert result["score"] == sum(result["points"].values())
    assert game.add_communication(dict(result), 100)["score"] <= 100


def test_eleven_v4_acts_out_the_reply_emotion_with_a_tag_but_the_transcript_stays_clean():
    from vip.backend.app.main import elevenlabs_text
    worried = {"text": "Is it my heart?", "emotion": "anxious", "voice_style": "worried"}
    assert elevenlabs_text(worried, "eleven_v4_turbo") == "[nervously] Is it my heart?"
    assert elevenlabs_text({**worried, "emotion": "irritated"}, "eleven_v3_conversational").startswith("[annoyed] ")
    # neutral: the voice style decides; plain calm gets nothing
    assert elevenlabs_text({"text": "Hi.", "emotion": "neutral", "voice_style": "soft"}, "eleven_v4") == "[softly] Hi."
    assert elevenlabs_text({"text": "Hi.", "emotion": "neutral", "voice_style": "calm"}, "eleven_v4_turbo") == "Hi."
    # older models would read a tag out loud, so they never get one
    assert elevenlabs_text(worried, "eleven_flash_v2_5") == "Is it my heart?"


def test_back_to_back_patients_never_share_a_photo_or_an_age_group():
    looks = []
    for _ in range(40):
        p = game.start().persona
        looks.append((game.avatar(p["sex"], p["age"]), sum(p["age"] >= edge for edge in game.AGE_GROUPS),
                      p["name"].split()[-1]))
    for before, now in zip(looks, looks[1:]):
        assert all(a != b for a, b in zip(before, now)), (before, now)   # photo, age group, surname
    assert len({photo for photo, _, _ in looks}) >= 5   # still a good mix of faces
    # a fixed case still varies its look when it can (angina: 55-68, men only)
    angina = [game.start("stable_angina_01").persona["age"] for _ in range(6)]
    groups = [age >= 65 for age in angina]
    assert all(a != b for a, b in zip(groups, groups[1:]))
    assert game.avatar("F", 26) == "f20" and game.avatar("M", 64) == "m50" and game.avatar("M", 70) == "m70"
