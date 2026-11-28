import copy
import json
import re
from statistics import mean

import pytest

from vip.backend.patient import SessionState, build_patient_prompt, sample_persona
from vip.backend.patient.epidemiology import age_sex_distribution, match_condition, plausibility_warnings
from vip.backend.patient.prompt import is_ice_fact
from vip.backend.cases import load_cases
from vip.backend.patient.distributions import load_distributions

CASES = load_cases()
CASE = CASES["stable_angina_01"]
D = load_distributions()

HEALTH_HABIT = re.compile(r"\b(smok\w*|cigar\w*|drink\w*|alcohol|beer|wine|pub|gym|jog\w*|running|marathon|"
                          r"diet\w*|exercis\w*|fitness|walks?|tired\w*|appetite|weight)\b", re.I)


# --- sampling ---------------------------------------------------------------

def test_same_seed_same_persona():
    assert sample_persona(CASE, 42) == sample_persona(CASE, 42)


def test_seeds_give_variety():
    assert len({sample_persona(CASE, s)["archetype"] for s in range(40)}) >= 4


@pytest.mark.parametrize("case_id", CASES)
def test_persona_stays_inside_case_bounds(case_id):
    case = CASES[case_id]
    lo, hi = case["age_range"]
    for s in range(200):
        p = sample_persona(case, s)
        assert max(lo, 18) <= p["age"] <= hi and p["sex"] in case["sex"]


def test_age_follows_the_diagnosis():
    """Angina gets commoner with age, so the top of Nikola's 55-68 range must be favoured."""
    ages = [sample_persona(CASE, s)["age"] for s in range(1500)]
    top, bottom = sum(a >= 65 for a in ages), sum(a <= 58 for a in ages)
    assert top > 1.4 * bottom and mean(ages) > (55 + 68) / 2
    assert bottom > 100, "the low end must still occur"


def test_no_range_means_catalogue_decides():
    case = copy.deepcopy(CASE)
    del case["age_range"], case["sex"]
    dist = age_sex_distribution(case, D)
    p_young = sum(w for a, _, w in dist if a < 35)
    p_male = sum(w for _, s, w in dist if s == "M")
    assert p_young < 0.01 and 0.55 < p_male < 0.8


def test_plausibility_flags_impossible_cases():
    assert match_condition(CASE, D)["id"] == "stable_angina"
    assert plausibility_warnings(CASE, D) == []
    child = copy.deepcopy(CASE)
    child["age_range"] = [10, 12]
    assert any("adults" in w for w in plausibility_warnings(child, D))
    young = copy.deepcopy(CASE)
    young["age_range"] = [20, 30]
    assert any("implausible" in w for w in plausibility_warnings(young, D))
    with pytest.raises(ValueError):
        sample_persona(child, 1)


# --- ownership: case = medical facts, persona = personality + psychosocial ---

def test_prompt_has_no_examiner_content():
    ev = CASE["examiner_view"]
    banned = [ev["diagnosis"], *ev["diagnosis_accept"], *ev["differential"]]
    for s in range(20):
        prompt = build_patient_prompt(sample_persona(CASE, s), CASE["patient_view"])
        for term in banned:
            assert not re.search(rf"\b{re.escape(term)}\b", prompt, re.I), term


def test_prompt_rejects_full_case():
    with pytest.raises(ValueError):
        build_patient_prompt(sample_persona(CASE, 1), CASE)


def test_case_medical_facts_reach_the_prompt():
    prompt = build_patient_prompt(sample_persona(CASE, 3), CASE["patient_view"])
    for fact in CASE["patient_view"]["facts"]:
        if not is_ice_fact(fact):
            assert fact["lay_text"] in prompt, fact["id"]


def test_persona_worry_replaces_case_ice():
    ice = next(f for f in CASE["patient_view"]["facts"] if is_ice_fact(f))
    p = sample_persona(CASE, 3)
    prompt = build_patient_prompt(p, CASE["patient_view"])
    assert ice["lay_text"] not in prompt
    assert p["second_person"]["concern"][1:] in prompt
    p["ice"] = {}
    assert ice["lay_text"] in build_patient_prompt(p, CASE["patient_view"]), "case ICE is the backup"


def test_psychosocial_present_unless_case_covers_it():
    p = sample_persona(CASE, 5)
    assert {"sleep", "mood", "stress", "coping"} <= set(p["psychosocial"])
    case = copy.deepcopy(CASE)
    case["patient_view"]["facts"].append({"id": "F_sleep", "topic": "ros", "disclosure": "on_question",
                                          "lay_text": "I haven't slept properly in weeks."})
    assert "sleep" not in sample_persona(case, 5)["psychosocial"]


# --- pools ------------------------------------------------------------------

def test_pools_render_for_many_patients():
    for s in range(300):
        p = sample_persona(CASE, s)
        texts = [p["visit_reason"], p["opening_line"], *p["backstory_hooks"], *p["ice"].values(),
                 *p["psychosocial"].values(), *p["second_person"]["psychosocial"].values()]
        assert all("{" not in t for t in texts if t), texts
        assert len(p["speech_quirks"]) == len(set(p["speech_quirks"])) >= 2


def test_pools_never_touch_medical_facts():
    """Lifestyle, symptoms and history belong to the case, so persona pools must stay clear of them."""
    pools = ["visit_reasons", "concerns", "expectations", "life_details", "openers", "speech_quirks",
             "lay_ideas", "sleep_states", "mood_states", "stress_states", "coping_states"]
    for pool in pools:
        for opt in D[pool]:
            text = opt if isinstance(opt, str) else opt["text"]
            assert not HEALTH_HABIT.search(text), (pool, text)


def test_pronouns_are_third_person_for_display():
    for s in range(50):
        p = sample_persona(CASE, s)
        shown = " ".join([p["visit_reason"], *p["backstory_hooks"], *p["psychosocial"].values()])
        assert not re.search(r"\b(you|your|yourself)\b", shown, re.I), shown


# --- runtime state ------------------------------------------------------------

def test_consultation_opens_politely_before_the_personality_shows():
    st = SessionState(sample_persona(CASE, 7), CASE["patient_view"])
    first, second, third, fourth = (st.next_turn(q) for q in
                                    ("Hello", "What brings you in?", "When did it start?", "Does it spread?"))
    assert "Start your reply with a short greeting back" in first and "They only greeted you" in first
    assert "never repeat it back" in first
    assert "don't greet again" in second and "Reply to exactly what they just said" in second
    assert "still settling in" in third
    assert "settling in" not in fourth and "Reply to exactly" not in fourth

def test_state_reacts_to_jargon_and_empathy():
    p = sample_persona(CASE, 42)
    st = SessionState(p, CASE["patient_view"])
    before = st.irritation
    st.next_turn("Any dyspnoea or palpitations on exertion?")
    assert st.irritation > before or p["traits"]["health_literacy"] == 1
    assert "<patient_state>" in st.wrap_student_turn("Hello")


def test_never_volunteers_specific_probe_facts():
    probe = {f["lay_text"] for f in CASE["patient_view"]["facts"] if f["disclosure"] == "on_specific_probe"}
    for s in range(20):
        st = SessionState(sample_persona(CASE, s), CASE["patient_view"])
        for _ in range(30):
            assert not any(t in st.next_turn("Okay.") for t in probe)


def test_every_archetype_is_wired_everywhere():
    """A new archetype needs its voice, delivery, TTS style, feedback needs, demographic weights,
    humour texts and openers; names used in pool filters must be real archetypes."""
    import yaml

    from vip.backend.app.main import ELEVENLABS_STYLE_BY_ARCHETYPE
    from vip.backend.feedback import NEEDS
    from vip.backend.paths import CONFIG_DIR
    from vip.backend.patient.distributions import load_distributions
    from vip.backend.patient.traits_text import HUMOUR_TEXT

    d = load_distributions()
    names = set(d["archetypes"])
    voices = yaml.safe_load((CONFIG_DIR / "voices.yaml").read_text(encoding="utf-8"))
    assert set(voices["archetype_preference"]) == names
    assert set(voices["delivery"]["archetype"]) == names
    assert set(ELEVENLABS_STYLE_BY_ARCHETYPE) == names
    assert set(NEEDS) == names
    assert all(set(weights) == names for weights in d["archetype_weights"].values())
    for arch in d["archetypes"].values():
        assert set(arch["humour"]) <= set(HUMOUR_TEXT)
        assert len(arch["examples"]) >= 8  # enough for every patient to get a different few
    for name in names:
        assert any(name in o.get("archetype", names) for o in d["openers"]), name
    used = {a for o in d["openers"] for a in o.get("archetype", [])}
    assert used <= names


def test_a_flat_voice_follows_the_patients_mood():
    from vip.backend.cases import load_cases
    from vip.backend.patient import SessionState, sample_persona
    case = load_cases()["stable_angina_01"]
    persona = sample_persona(case, 3)
    state = SessionState(persona, case["patient_view"])
    flat = {"text": "Fine.", "emotion": "neutral", "voice_style": "calm"}

    state.anxiety, state.irritation = 0.5, 0.0                      # a little uneasy
    assert state.tune_delivery(flat) | {} == {**flat, "emotion": "concerned", "voice_style": "hesitant"}
    state.anxiety, state.irritation = 0.2, 0.6                      # irritated
    assert state.tune_delivery(flat)["emotion"] == "irritated"
    assert state.tune_delivery(flat)["voice_style"] == "frustrated"
    # a deliberate choice by the model is kept as it is
    sad = {"text": "Oh.", "emotion": "sad", "voice_style": "soft"}
    assert state.tune_delivery(sad) == sad
    # relaxed: the personality's own resting voice, not always "calm"
    state.anxiety, state.irritation = 0.1, 0.0
    persona["archetype"] = "chatty"
    assert state.tune_delivery(flat)["voice_style"] == "upbeat"


def test_the_first_reply_greets_and_only_names_the_problem_when_asked():
    from vip.backend.cases import load_cases
    from vip.backend.patient import SessionState, sample_persona
    case = load_cases()["stable_angina_01"]
    for opener, asks in (("Hello.", False), ("Hi, I'm Dr. Vasic.", False), ("Hello Martin, how are you doing?", False),
                         ("Good morning, what brings you in today?", True), ("How can I help you?", True),
                         ("What seems to be the problem?", True)):
        note = SessionState(sample_persona(case, 1), case["patient_view"]).next_turn(opener)
        assert "Start your reply with a short greeting back" in note
        assert ("say only the main problem" in note) is asks, opener
        assert ("They only greeted you" in note) is (opener in ("Hello.", "Hi, I'm Dr. Vasic.")), opener
        assert ("They asked how you are" in note) is ("how are you" in opener), opener
