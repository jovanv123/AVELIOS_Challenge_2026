"""Persona sampler: case + seed -> persona dict (contract §4.2).

Hierarchical sampling, each level conditioned on the ones above it:
    diagnosis            -> age, sex: P(age, sex | diagnosis) inside the case's age_range / sex
                            (epidemiology.py; adults only)
    age, sex             -> occupation, living situation, name
                         -> archetype (Categorical, weights per sex/age group)
                              -> openness, verbosity, anxiety (Beta per archetype)
    occupation           -> health_literacy (Beta per occupation)
    all of the above     -> visit reason, ideas/concerns/expectations, opener, quirks, life
                            details, and how they are in themselves (sleep, mood, stress, coping)
    persona + condition  -> voice: Realtime voice, speed, delivery, audible presentation (voice.py)
                            (pools.yaml: options filtered by age/sex/job/living/traits and
                            re-weighted per archetype)

Ownership: the case owns every medical fact, including smoking, alcohol, diet, family and past
history. The persona owns personality and the psychosocial picture. Where a case fact already
talks about sleep or mood, the persona leaves that part out so the two can't contradict.

From examiner_view the sampler reads only the diagnosis name, to weight the age; nothing derived
from it except the age itself ends up in the persona. From patient_view it reads the facts' lay
text (to spot sleep/mood overlap) and the optional `chief_complaint_variants` and `lay_ideas`.
"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

from vip.backend.paths import PERSONA_DIR

from .distributions import load_distributions
from .epidemiology import sample_age_sex
from .voice import build_voice

Persona = dict[str, Any]

PSYCHOSOCIAL = ("sleep", "mood", "stress", "coping")

# If a case fact mentions these, the case owns that part of the psychosocial picture.
CASE_COVERS = {
    "sleep": re.compile(r"\b(sleep\w*|slept|insomnia)\b", re.I),
    "mood": re.compile(r"\b(mood|depress\w*|feeling (low|down|flat)|anxiety|panic\w*)\b", re.I),
    "stress": re.compile(r"\b(stress\w*|under pressure)\b", re.I),
}


def _case_living(text: str) -> dict[str, Any]:
    """A case's own home life ("Lives with wife and two children") as a sampler living entry."""
    low = text.lower()
    nudger = next((who for word, who in (("wife", "wife"), ("husband", "husband"), ("partner", "partner"),
                                          ("boyfriend", "boyfriend"), ("girlfriend", "girlfriend"), ("mum", "mum"),
                                          ("mother", "mum"), ("parents", "mum"), ("daughter", "daughter"),
                                          ("son", "son"), ("flatmate", "flatmate")) if re.search(rf"\b{word}\b", low)), "best friend")
    tags = {t for t in ("married", "widowed", "divorced", "single") if t in low}
    if re.search(r"\b(wife|husband)\b", low):
        tags.add("married")
    if re.search(r"\bpartner|boyfriend|girlfriend\b", low):
        tags.add("partner")
    if "alone" in low:
        tags.add("alone")
    if re.search(r"\bparents|mum|mother|father\b", low):
        tags.add("parents")
    if re.search(r"\bflat|house\s*mates?|flatmates?\b", low):
        tags.add("shared")
    if re.search(r"\bchild|children|kids|baby|toddler|son|daughter\b", low):
        tags.add("young_kids" if re.search(r"baby|toddler|young|small", low) else "with_family")
    return {"text": text[0].lower() + text[1:] if text[:2] != text[:2].upper() else text, "nudger": nudger, "tags": sorted(tags)}


def case_covers(patient_view: dict[str, Any]) -> set[str]:
    text = " ".join(f["lay_text"] for f in [*patient_view.get("facts", []), *patient_view.get("pertinent_negatives", [])])
    return {part for part, pattern in CASE_COVERS.items() if pattern.search(text)}


THIRD_PERSON = {"subj": "they", "obj": "them", "poss": "their", "refl": "themselves"}
SECOND_PERSON = {"subj": "you", "obj": "you", "poss": "your", "refl": "yourself"}


def age_band(age: int) -> str:
    if age < 25:
        return "18-24"
    if age < 40:
        return "25-39"
    if age < 55:
        return "40-54"
    if age < 70:
        return "55-69"
    return "70+"


def living_tags(family: str, explicit: list[str] | None = None) -> set[str]:
    if explicit:
        return set(explicit)
    tags = {t for t in ("married", "widowed", "divorced", "single") if t in family}
    if "lives alone" in family:
        tags.add("alone")
    if "lives with" in family:
        tags.add("with_family")
    return tags


def _lookup(table: dict[str, Any], sex: str, band: str) -> Any:
    for key in (f"{sex}_{band}", band, sex, "default"):
        if key in table:
            return table[key]
    raise KeyError(f"no entry for {sex}_{band}, {band}, {sex} or default")


def _weighted(rng: random.Random, options: dict[str, float] | list[dict[str, Any]]) -> Any:
    """Categorical draw. Accepts {option: weight} or [{..., "weight": w}, ...]."""
    if isinstance(options, dict):
        keys = list(options)
        return rng.choices(keys, weights=[options[k] for k in keys])[0]
    return rng.choices(options, weights=[o["weight"] for o in options])[0]


def _beta(rng: random.Random, params: list[float]) -> float:
    return round(rng.betavariate(*params), 2)


# --- conditional pools ------------------------------------------------------

def _eligible(opt: dict[str, Any], ctx: dict[str, Any]) -> bool:
    if "age" in opt and not opt["age"][0] <= ctx["age"] <= opt["age"][1]:
        return False
    if "sex" in opt and ctx["sex"] not in opt["sex"]:
        return False
    if "occupations" in opt and ctx["occupation"] not in opt["occupations"]:
        return False
    if "retired" in opt and opt["retired"] != ctx["retired"]:
        return False
    if "living" in opt and not set(opt["living"]) & ctx["living"]:
        return False
    if "archetype" in opt and ctx["archetype"] not in opt["archetype"]:
        return False
    for trait, (lo, hi) in opt.get("traits", {}).items():
        if not lo <= ctx["traits"][trait] <= hi:
            return False
    return True


def _weight(opt: dict[str, Any], ctx: dict[str, Any]) -> float:
    return opt.get("weight", 1) * opt.get("boost", {}).get(ctx["archetype"], 1)


def pick(rng: random.Random, pool: list[Any], ctx: dict[str, Any], k: int = 1, exclude: set[str] = frozenset()) -> list[str]:
    """Weighted sample without replacement from the options that fit this patient."""
    options = [o if isinstance(o, dict) else {"text": o} for o in pool]
    options = [o for o in options if o["text"] not in exclude and _eligible(o, ctx) and _weight(o, ctx) > 0]
    chosen: list[str] = []
    while options and len(chosen) < k:
        o = rng.choices(options, weights=[_weight(x, ctx) for x in options])[0]
        chosen.append(o["text"])
        options.remove(o)
    return chosen


def render(template: str, slots: dict[str, str], pronouns: dict[str, str]) -> str:
    text = template.format(**slots, **pronouns)
    return text[0].upper() + text[1:]


def _both(template: str, slots: dict[str, str]) -> tuple[str, str]:
    return render(template, slots, THIRD_PERSON), render(template, slots, SECOND_PERSON)


# --- main entry point -------------------------------------------------------

STYLE_EXAMPLES = 3  # example lines of the archetype shown per patient


def sample_persona(case: dict[str, Any], seed: int, dists: dict[str, Any] | None = None) -> Persona:
    d = dists or load_distributions()
    rng = random.Random(seed)
    pv = case.get("patient_view", {})

    age, sex = sample_age_sex(rng, case, d)
    band = age_band(age)

    occupation = _weighted(rng, _lookup(d["occupations"], sex, band))
    living = _weighted(rng, _lookup(d["living"], sex, band))
    identity = pv.get("identity") or {}
    if identity.get("occupation"):
        occupation = "case:" + identity["occupation"].strip().lower()  # real job: no sampled job-specific details
    if identity.get("living"):
        living = _case_living(identity["living"])
    archetype = _weighted(rng, _lookup(d["archetype_weights"], sex, band))
    arch = d["archetypes"][archetype]

    traits: dict[str, Any] = {t: _beta(rng, arch["traits"][t]) for t in ("openness", "verbosity", "anxiety")}
    hl_table = d["health_literacy_by_occupation"]
    traits["health_literacy"] = _beta(rng, hl_table.get(occupation, hl_table["default"]))
    traits["humour"] = rng.choice(arch["humour"])

    ctx = {
        "age": age, "sex": sex, "occupation": occupation, "retired": occupation.startswith("retired_"),
        "living": living_tags(living["text"], living.get("tags")), "archetype": archetype, "traits": traits,
    }

    kid_rel = rng.choice(list(d["kid_names"]))
    grand_rel = rng.choice(list(d["grandkid_names"]))
    slots = {
        "nudger": living["nudger"],
        "dog": rng.choice(d["dog_names"]),
        "cat": rng.choice(d["cat_names"]),
        "kid": f"{kid_rel} {rng.choice(d['kid_names'][kid_rel])}",
        "grandkid": f"{grand_rel} {rng.choice(d['grandkid_names'][grand_rel])}",
    }

    visit, visit_you = _both(pick(rng, d["visit_reasons"], ctx)[0], slots)
    concern, concern_you = _both(pick(rng, d["concerns"], ctx)[0], slots)
    expectation, expectation_you = _both(pick(rng, d["expectations"], ctx)[0], slots)
    details = [_both(t, slots) for t in pick(rng, d["life_details"], ctx, k=3)]

    core_quirk = rng.choice(arch["quirks"])
    quirks = [core_quirk] + pick(rng, d["speech_quirks"], ctx, k=2, exclude={core_quirk})
    opener = pick(rng, d["openers"], ctx)
    complaint = pick(rng, pv.get("chief_complaint_variants") or [pv.get("chief_complaint_lay", "")], ctx)[0]
    idea = (pick(rng, pv.get("lay_ideas") or d["lay_ideas"], ctx) or [None])[0]

    covered = case_covers(pv)
    inner = {}
    for part in PSYCHOSOCIAL:
        if part not in covered and (choice := pick(rng, d[f"{part}_states"], ctx)):
            inner[part] = _both(choice[0], slots)

    name = f"{rng.choice(_lookup(d['first_names'], sex, band))} {rng.choice(d['last_names'])}"
    # A few of the archetype's example lines, so two patients of one type don't share the same ones.
    examples = arch.get("examples", [])
    style_examples = [list(pair) for pair in rng.sample(examples, k=min(STYLE_EXAMPLES, len(examples)))]

    persona = {
        "persona_id": f"p_{case['case_id']}_{seed:04d}",
        "case_id": case["case_id"],
        "seed": seed,
        "name": name,
        "age": age,
        "sex": sex,
        "occupation": occupation.removeprefix("case:") if occupation.startswith("case:") else occupation.replace("_", " "),
        "family": living["text"],
        "archetype": archetype,
        "traits": traits,
        "speech_quirks": quirks,
        "backstory_hooks": [third for third, _ in details],
        "visit_reason": visit,
        "chief_complaint_said": complaint,
        "opening_line": opener[0].format(**slots) if opener else "",
        "style_examples": style_examples,
        # Ideas, concerns, expectations. These replace a case's own ICE fact (see prompt.py).
        "ice": {"idea": idea, "concern": concern, "expectation": expectation},
        # How they are in themselves; parts the case already covers are left out.
        "psychosocial": {part: third for part, (third, _) in inner.items()},
        # Same content addressed to the patient, for the system prompt.
        "second_person": {
            "visit_reason": visit_you,
            "concern": concern_you,
            "expectation": expectation_you,
            "backstory_hooks": [you for _, you in details],
            "psychosocial": {part: you for part, (_, you) in inner.items()},
        },
        "voice": {"emotion_default": arch["emotion_default"]},
    }
    # How they sound: Realtime voice, speed, delivery and any audible presentation (voice.py).
    persona["voice"] = build_voice(persona, case, d)
    return persona


def save_persona(persona: Persona, out_dir: Path = PERSONA_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{persona['persona_id']}.json"
    path.write_text(json.dumps(persona, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def load_persona(path: Path) -> Persona:
    return json.loads(Path(path).read_text(encoding="utf-8"))
