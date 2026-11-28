"""Exam and test actions: buttons the student can press, each revealing a result for a cost.

Built from a case's examiner_view `exam` (vitals + findings) and `tests`. A button label must never
give away the result ("Listen to the heart", not "heart sounds normal"), so each finding is mapped
to a neutral examination by keyword. Costs come from data/config/exam_costs.yaml.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import yaml

from vip.backend.paths import CONFIG_DIR

COSTS_FILE = CONFIG_DIR / "exam_costs.yaml"

VITALS = {
    "bp": ("Blood pressure", "mmHg"), "hr": ("Pulse", "bpm"), "rr": ("Respiratory rate", "/min"),
    "temp_c": ("Temperature", "°C"), "spo2": ("Oxygen saturation", "%"), "bmi": ("Height & weight (BMI)", "kg/m²"),
}

# (pattern on the finding text, neutral exam label). First match wins; order matters.
EXAMS = [
    (r"fundoscop|papilloedema", "Look into the eyes (fundoscopy)"),
    (r"conjunctiv", "Look at the eyelids (conjunctivae)"),
    (r"nail", "Look at the hands and nails"),
    (r"neck stiff", "Check for neck stiffness"),
    (r"heart and lungs", "Listen to the heart and lungs"),
    (r"heart sound|murmur", "Listen to the heart"),
    (r"percussion|dull", "Percuss the chest"),
    (r"chest clear|crackles|bronchial|wheeze|breath sounds", "Listen to the lungs"),
    (r"full sentences|accessory muscle|work of breathing", "Watch how they breathe"),
    (r"chest wall", "Press on the chest wall"),
    (r"ankle|oedema|edema", "Check the ankles for swelling"),
    (r"renal angle", "Press over the kidneys (renal angle)"),
    (r"suprapubic", "Press above the pubic bone"),
    (r"epigastr|abdom|masses|iliac fossa|guarding|rebound|rovsing|\bRIF\b", "Examine the abdomen"),
    (r"monofilament|sensation .* sole", "Test sensation in the feet (monofilament)"),
    (r"foot pulse|pedal", "Feel the foot pulses"),
    (r"straight leg", "Straight leg raise test"),
    (r"paraspinal|bending|spine|back", "Examine the back"),
    (r"neurolog|power|reflex", "Neurological examination"),
    (r"alert|oriented|conscious", "Check alertness and orientation"),
    (r"obes|general|appearance|pale", "General inspection"),
]

TESTS = [  # (pattern on the test key, label, cost group)
    (r"curb", "CURB-65 score", "score"),
    (r"^ecg", "Resting ECG", "bedside"),
    (r"urine_pregnancy|pregnancy", "Pregnancy test", "bedside"),
    (r"urine_dipstick", "Urine dipstick", "bedside"),
    (r"urine_culture|culture", "Urine culture", "microbiology"),
    (r"capillary_glucose", "Finger-prick glucose", "bedside"),
    (r"peak_flow", "Peak flow", "bedside"),
    (r"hba1c", "HbA1c (blood)", "bloods"),
    (r"^bloods?$", "Blood tests", "bloods"),
    (r"trial_of", "Trial of treatment", "treatment_trial"),
    (r"ct_|mri|angiograph", None, "advanced_imaging"),
    (r"xray|x_ray|ultrasound|imaging", None, "imaging"),
]

UNITS = {
    "mmol_l": "mmol/L", "umol_l": "µmol/L", "g_dl": "g/dL", "mg_l": "mg/L", "ug_l": "µg/L", "fl": "fL",
    "10e9_l": "×10⁹/L", "percent": "%", "mmol_mol": "mmol/mol",
}
NAMES = {"wbc": "White cells", "crp": "CRP", "hb": "Haemoglobin", "mcv": "MCV", "ldl": "LDL cholesterol",
         "tsh": "TSH", "egfr": "eGFR", "hba1c": "HbA1c", "urea": "Urea", "creatinine": "Creatinine"}


@lru_cache(maxsize=1)
def costs() -> dict[str, int]:
    return yaml.safe_load(COSTS_FILE.read_text())["costs"]


def _pretty(key: str) -> str:
    text = key.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _with_unit(key: str, value: Any) -> str:
    for suffix, unit in sorted(UNITS.items(), key=lambda kv: -len(kv[0])):
        if key.endswith("_" + suffix):
            name = key[: -len(suffix) - 1]
            return f"{NAMES.get(name, _pretty(name))}: {value} {unit}"
    return f"{NAMES.get(key, _pretty(key))}: {value}"


def exam_label(finding: str) -> str:
    for pattern, label in EXAMS:
        if re.search(pattern, finding, re.I):
            return label
    return "Other examination"


def build_actions(examiner_view: dict[str, Any], sex: str | None = None) -> list[dict[str, Any]]:
    c = costs()
    actions: list[dict[str, Any]] = []
    exam = examiner_view.get("exam") or {}

    for key, value in (exam.get("vitals") or {}).items():
        label, unit = VITALS.get(key, (_pretty(key), ""))
        actions.append({"id": f"vital_{key}", "group": "Vital signs", "label": label,
                        "result": [f"{value} {unit}".strip()], "cost": c["vitals"]})

    grouped: dict[str, list[str]] = {}
    for finding in exam.get("findings") or []:
        grouped.setdefault(exam_label(finding), []).append(finding)
    for label, findings in grouped.items():
        actions.append({"id": "exam_" + re.sub(r"\W+", "_", label.lower()).strip("_"), "group": "Examination",
                        "label": label, "result": findings, "cost": c["exam"]})

    for key, value in (examiner_view.get("tests") or {}).items():
        label, group = None, "other"
        for pattern, lbl, grp in TESTS:
            if re.search(pattern, key, re.I):
                label, group = lbl, grp
                break
        if group == "bedside" and "pregnan" in key and sex == "M":
            continue  # not offered for male patients
        label = label or _pretty(key.replace("ct_", "CT ").replace("xray", "X-ray").replace("mri", "MRI"))
        if isinstance(value, dict):
            result = [_with_unit(k, v) for k, v in value.items()]
        else:
            result = [_with_unit(key, value) if any(key.endswith("_" + u) for u in UNITS) else str(value)]
        section = "Bedside tests" if group in ("bedside", "score") else "Blood tests" if group == "bloods" else \
            "Imaging" if "imaging" in group else "Other investigations"
        actions.append({"id": f"test_{key}", "group": section, "label": label, "result": result, "cost": c[group]})
    return actions
