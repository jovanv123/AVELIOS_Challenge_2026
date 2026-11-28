import copy
import re

from vip.backend.cases import load_cases
from vip.backend.llm import session_config
from vip.backend.patient import build_patient_prompt, sample_persona
from vip.backend.patient.distributions import load_config
from vip.backend.patient.voice import presentation_cues, turn_delivery

CASES = load_cases()
VOICES = {v for sex in load_config("voices")["voices"].values() for group in sex.values() for v in group}


def test_every_patient_gets_a_real_voice_in_range():
    for cid, case in CASES.items():
        for seed in range(15):
            v = sample_persona(case, seed)["voice"]
            assert v["tts_voice"] in VOICES
            assert 0.82 <= v["rate"] <= 1.08
            assert v["delivery"], cid


def test_voice_is_stable_per_patient_and_varies_across_patients():
    case = CASES["stable_angina_01"]
    assert sample_persona(case, 3)["voice"] == sample_persona(case, 3)["voice"]
    assert len({sample_persona(case, s)["voice"]["tts_voice"] for s in range(40)}) >= 3


def test_audible_presentation_follows_the_condition():
    assert any("breath" in c for c in presentation_cues(CASES["asthma_exacerbation"]))
    assert any("pain" in c for c in presentation_cues(CASES["acute_appendicitis"]))
    assert presentation_cues(CASES["stable_angina_01"]) == []  # stable angina is silent at rest
    assert presentation_cues(CASES["migraine"]) == []          # between attacks


def test_presentation_dropped_when_the_case_contradicts_it():
    case = copy.deepcopy(CASES["asthma_exacerbation"])
    case["patient_view"]["pertinent_negatives"].append({"id": "N_x", "topic": "ros", "lay_text": "Not short of breath at all."})
    assert not any("breath" in c for c in presentation_cues(case))


def test_case_can_add_its_own_cues():
    case = copy.deepcopy(CASES["migraine"])
    case["patient_view"]["voice_cues"] = ["Speak quietly; noise hurts."]
    assert presentation_cues(case) == ["Speak quietly; noise hurts."]


def test_voice_cues_never_name_the_diagnosis():
    for cid, case in CASES.items():
        dx = case["examiner_view"]["diagnosis"].lower()
        for seed in range(5):
            p = sample_persona(case, seed)
            text = " ".join(p["voice"]["delivery"] + p["voice"]["presentation"]).lower()
            assert dx not in text
            assert not re.search(r"\b(asthma|copd|pneumonia|appendic|angina|migraine|diabet|anaemi)\w*", text), (cid, text)


def test_prompt_and_session_carry_the_voice():
    case = CASES["asthma_exacerbation"]
    p = sample_persona(case, 7)
    assert "# How you sound" in build_patient_prompt(p, case["patient_view"])
    session = session_config(p, case["patient_view"])
    assert session["audio"]["output"] == {"voice": p["voice"]["tts_voice"], "speed": p["voice"]["rate"]}
    assert "audio" not in session_config(p, case["patient_view"], text_only=True)


def test_turn_delivery_follows_mood():
    assert turn_delivery("relaxed") == "relaxed and natural"
    assert "sharper" in turn_delivery("a little uneasy, irritated")
    assert "worried" in turn_delivery("anxious and looking for reassurance")
