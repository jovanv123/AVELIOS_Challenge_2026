"""The 'afterthought' nudge: when the patient may add one extra fact, which one, and the model's veto.

Rules (patient/state.py):
- answer first, then the extra fact as an afterthought, only if it fits (the model can veto)
- the fact comes from the same topic group as the last reply (pain -> pain, timing -> timing ...)
- no nudge in the first 2 turns, when irritated, or after a reply that touched no case fact
- never an on_specific_probe fact; a vetoed fact may be offered again later, a used one never
"""

import copy
import json

from vip.backend import game
from vip.backend.cases import load_cases
from vip.backend.patient import sample_persona
from vip.backend.patient.state import TOPIC_GROUP, SessionState
from vip.backend.tests.test_main import LOCAL_ORIGIN, client, install_openai_mocks

CASE = load_cases()["stable_angina"]
FACTS = {f["id"]: f for f in CASE["patient_view"]["facts"]}
ORIGIN = {"origin": LOCAL_ORIGIN, "X-Device-ID": "bd8872a2-913a-4cf4-8dd1-2dc89a9e3f63"}


def state(openness: float = 1.0) -> SessionState:
    persona = copy.deepcopy(sample_persona(CASE, 1))
    persona["traits"]["openness"] = openness  # 1.0: the roll always hits, so only the rules decide
    st = SessionState(persona, CASE["patient_view"])
    st.irritation = 0.0
    return st


def warm_up(st: SessionState, turns: int = 2) -> None:
    for _ in range(turns):
        st.next_turn("Okay.")


def offered(st: SessionState, question: str = "And what else?") -> dict | None:
    note = st.next_turn(question)
    return FACTS[st.offered] if st.offered else (None if "First answer" not in note else {})


def test_no_afterthought_in_the_first_two_turns():
    st = state()
    st.note_reply(["F_character"], False)
    assert offered(st) is None and offered(st) is None


def test_no_afterthought_after_small_talk():
    st = state()
    warm_up(st)
    st.note_reply([], False)  # last reply revealed no case fact
    assert offered(st, "Why do you speak so little?") is None


def test_no_afterthought_when_irritated():
    st = state()
    warm_up(st)
    st.note_reply(["F_character"], False)
    st.irritation = 0.6
    assert offered(st) is None


def test_afterthought_stays_on_the_subject_just_talked_about():
    st = state()
    warm_up(st)
    st.note_reply(["F_character"], False)            # just described what the pain feels like
    fact = offered(st)
    assert fact and TOPIC_GROUP[fact["topic"]] == "complaint" and fact["id"] != "F_character"

    st.note_reply(["F_smoking"], False)               # now talking about smoking
    fact = offered(st)
    assert fact and TOPIC_GROUP[fact["topic"]] == "life"


def test_note_tells_the_model_to_answer_first_and_lets_it_veto():
    st = state()
    warm_up(st)
    st.note_reply(["F_character"], False)
    note = st.next_turn("How bad is it?")
    assert note.index("First answer the doctor's question") < note.index("Oh, and")
    assert "leave it out" in note and "volunteered" in note


def test_never_offers_a_specific_probe_fact():
    probe = {i for i, f in FACTS.items() if f["disclosure"] == "on_specific_probe"}
    assert probe  # stable_angina has some (radiation, missed doses)
    for seed in range(10):
        st = state()
        st.rng.seed(seed)
        warm_up(st)
        for fid in FACTS:
            st.note_reply([fid], False)
            st.next_turn("Go on.")
            assert st.offered not in probe


def test_nothing_left_on_the_subject_means_no_afterthought():
    st = state()
    warm_up(st)
    complaint = [i for i, f in FACTS.items() if TOPIC_GROUP.get(f["topic"]) == "complaint"]
    for fid in complaint:
        st.mark_disclosed(fid)
    st.note_reply([complaint[0]], False)
    assert offered(st) is None


def test_veto_keeps_the_fact_for_later_but_a_used_fact_never_comes_back():
    st = state()
    warm_up(st)
    st.note_reply(["F_character"], False)
    first = offered(st)["id"]
    st.note_reply(["F_character"], volunteered=False)  # model said it didn't fit
    assert offered(st)["id"] == first                   # offered again at the next chance
    st.note_reply(["F_character"], volunteered=True)   # this time it was said
    again = offered(st)
    assert again is None or again["id"] != first


def test_api_asks_for_the_veto_and_feeds_it_back(monkeypatch):
    calls, _ = install_openai_mocks(monkeypatch)
    reply = {"text": "It's a tight, heavy feeling.", "emotion": "neutral", "voice_style": "calm",
             "clues": [{"fact_id": "F_character", "phrase": "tight, heavy feeling"}], "volunteered": False}
    monkeypatch.setattr("vip.backend.tests.test_main.make_patient_response", lambda: reply)
    body = client.post("/api/game/start", json={"case_id": "stable_angina"}, headers=ORIGIN).json()
    session = game.get(body["session_id"])
    turn = {"session_id": body["session_id"], "turn": 1, "text": "What does it feel like?", "history": []}
    assert client.post("/api/text-turn", headers=ORIGIN, json=turn).status_code == 200

    tool = calls[0]["tools"][0]["function"]["parameters"]
    assert "volunteered" in tool["required"] and tool["properties"]["volunteered"]["type"] == "boolean"
    assert session.state.last_groups == {"complaint"}  # the reply's topic reached the state
    assert "volunteered" in json.dumps(calls[0]["messages"][0]["content"])  # the prompt explains it
