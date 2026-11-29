"""Convert Nikola's simple medical-record cases (data/simple_cases.json) to the full case format.

Simple format, per case:
    patient   -> what the patient knows and can say (hpi, negatives, pmh, meds, family, social)
    exam      -> vitals + findings, examiner only (revealed through exam actions)
    tests     -> investigation results, examiner only (revealed through test actions)
    diagnosis -> ground truth, examiner only

Output: the §4.1 case shape the patient engine reads (patient_view facts with disclosure levels,
pertinent negatives) plus examiner_view (diagnosis, exam, tests). The conversion is deterministic,
so editing simple_cases.json and reloading is enough; no generated files to keep in sync.

Disclosure rules follow Nikola's hand-written angina case:
    chief complaint, character       -> spontaneous
    radiation                        -> only on a specific probe ("does it spread anywhere?")
    lists (triggers, relief, ...)    -> first item first, the rest on follow-up
    medication details in brackets   -> e.g. "(misses doses)": only on a specific probe
    smoking / alcohol                -> vague first answer, numbers on follow-up
    everything else                  -> told when asked
"""

from __future__ import annotations

import re
from typing import Any

HPI_TOPIC = {
    "onset": "onset", "character": "character", "location": "location", "radiation": "radiation",
    "duration": "timing", "frequency": "timing", "severity": "severity", "triggers": "triggers",
    "relief": "relief", "associated": "assoc_symptoms",
}
HPI_TEXT = {
    "onset": "It started {v}.",
    "character": "What it feels like: {v}.",
    "location": "Where it is: {v}.",
    "radiation": "Whether it spreads: {v}.",
    "duration": "How long it lasts: {v}.",
    "frequency": "How often: {v}.",
    "severity": "How bad it is: {v}.",
    "triggers": "What brings it on or makes it worse: {v}.",
    "relief": "What helps: {v}.",
    "associated": "Other things that come with it: {v}.",
}
PROBE = {
    "radiation": "asked whether it spreads or moves anywhere (arm, neck, jaw, back...)",
    "triggers": "asked whether anything else brings it on",
    "relief": "asked whether anything else helps",
    "associated": "asked about other symptoms that come with it",
}
SOCIAL_TEXT = {
    "smoking": "Smoking: {v}.", "alcohol": "Alcohol: {v}.", "drugs": "Recreational drugs: {v}.",
    "activity": "Exercise and activity: {v}.", "diet": "Diet: {v}.", "sexual_history": "Sexual history: {v}.",
    "occupation": "Work: {v}.", "living": "Home life: {v}.", "travel": "Recent travel: {v}.",
}
NONE_WORDS = re.compile(r"^\s*(none|no|never|nil|n/a)\b", re.I)


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    return [str(x) for x in v] if isinstance(v, list) else [str(v)]


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def convert(simple: dict[str, Any], source: str = "simple_cases.json") -> dict[str, Any]:
    p = simple["patient"]
    facts: list[dict[str, Any]] = []

    def add(fid: str, topic: str, text: str, disclosure: str = "on_question", **extra: str) -> None:
        facts.append({"id": fid, "topic": topic, "lay_text": text, "disclosure": disclosure, **extra})

    for key, value in (p.get("hpi") or {}).items():
        items = _as_list(value)
        if not items:
            continue
        topic = HPI_TOPIC.get(key, "assoc_symptoms")
        text = HPI_TEXT.get(key, f"{key.replace('_', ' ').capitalize()}: {{v}}.").format(v=_join(items))
        if key == "character":
            add(f"F_{key}", topic, text, "spontaneous")
        elif key == "radiation" and not NONE_WORDS.match(items[0]):
            add(f"F_{key}", topic, text, "on_specific_probe", first_answer="Mostly it just stays where it is.",
                probe_hint=PROBE["radiation"])
        elif len(items) > 1:
            add(f"F_{key}", topic, text, first_answer=f"{items[0][0].upper()}{items[0][1:]}, mostly.",
                probe_hint=PROBE.get(key, f"asked for more about {key.replace('_', ' ')}"))
        else:
            add(f"F_{key}", topic, text)

    pmh = _as_list(p.get("pmh"))
    if not pmh:
        add("F_pmh", "pmh", "No other medical problems.")
    for i, item in enumerate(pmh):
        if i == 0:
            add(f"F_pmh_{i + 1}", "pmh", f"Past medical history: {item}.")
        else:
            add(f"F_pmh_{i + 1}", "pmh", f"Past medical history: {item}.", first_answer="Nothing else, I think.",
                probe_hint=f"asked specifically about other conditions (e.g. {item.split('(')[0].strip()})")

    meds = _as_list(p.get("medications"))
    if not meds:
        add("F_meds", "meds", "Takes no regular medication.")
    for i, item in enumerate(meds):
        base = re.split(r"\s+[-–(]\s*", item, maxsplit=1)[0]
        rest = item[len(base):].strip(" -–()")
        add(f"F_med_{i + 1}", "meds", f"Medication: {base}.")
        if rest:
            add(f"F_med_{i + 1}_detail", "meds", f"About the {base.split()[0]}: {rest}.", "on_specific_probe",
                probe_hint=f"asked whether they actually take the {base.split()[0]} as prescribed / still take it")

    allergies = _as_list(p.get("allergies"))
    add("F_allergies", "allergies", f"Allergies: {_join(allergies)}." if allergies else "No allergies that they know of.")

    family = _as_list(p.get("family_history"))
    add("F_family", "family", f"Family history: {_join(family)}." if family else "Nothing runs in the family that they know of.")

    for key, value in (p.get("social") or {}).items():
        if isinstance(value, list):  # e.g. "other": exposures and circumstances, one fact each
            for i, item in enumerate(_as_list(value)):
                add(f"F_{key}_{i + 1}", "social", f"{item[0].upper()}{item[1:]}.".replace("..", "."))
            continue
        text = SOCIAL_TEXT.get(key, f"{key.replace('_', ' ').capitalize()}: {{v}}.").format(v=value)
        if key == "smoking" and not NONE_WORDS.match(str(value)):
            add(f"F_{key}", "social", text, first_answer="I smoke a bit.", probe_hint="asked how many a day and for how long")
        elif key == "alcohol" and re.search(r"\d", str(value)):
            add(f"F_{key}", "social", text, first_answer="Just socially.", probe_hint="asked how much exactly, or how many a week")
        else:
            add(f"F_{key}", "social", text)

    negatives = [{"id": f"N_{i + 1}", "topic": "ros", "lay_text": f"{n[0].upper()}{n[1:]}."}
                 for i, n in enumerate(_as_list(p.get("negatives")))]

    social = p.get("social") or {}
    # A real person's job and home life: the persona adopts them instead of sampling its own.
    identity = {k: str(social[k]) for k in ("occupation", "living") if isinstance(social.get(k), str) and social[k].strip()}

    return {
        "case_id": simple["case_id"],
        "title": p.get("chief_complaint", simple["case_id"]).capitalize(),
        "age_range": simple["age_range"],
        "sex": simple["sex"],
        "source": source,
        "patient_view": {
            "chief_complaint_lay": p["chief_complaint"],
            "facts": facts,
            "pertinent_negatives": negatives,
            "unknown_default": "deny_or_unsure",
            **({"identity": identity} if identity else {}),
        },
        "examiner_view": {
            "diagnosis": simple["diagnosis"],
            "diagnosis_accept": [],
            "differential": [],
            "red_flags_to_check": [],
            "expected_next_steps": [],
            "checklist": [],
            "exam": simple.get("exam", {}),
            "tests": simple.get("tests", {}),
            "author_notes": simple.get("notes", ""),
            "simulated": simple.get("simulated", {}),
        },
    }
