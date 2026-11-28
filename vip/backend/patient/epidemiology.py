"""Diagnosis -> realistic age and sex, plus a plausibility check for case files.

    P(age, sex | diagnosis) ∝ age_curve(age) * sex_ratio(sex) * consultations(age, sex)

The first two factors say how likely the diagnosis is at that age/sex; the last says how many
people of that age/sex see a doctor at all. Numbers live in data/distributions/epidemiology.yaml.

The case's own age_range / sex are hard limits when present, because case facts can depend on
age ("father died at 52", "smoking since 17"). A diagnosis not in the catalogue falls back to a
uniform age inside the case's range.

This reads the case's diagnosis (examiner_view) to pick an age. That happens offline in the
sampler; the diagnosis itself never reaches the patient prompt.
"""

from __future__ import annotations

import random
from typing import Any

ADULT_AGE = 18
MAX_AGE = 95
RARE = 0.1  # age-curve multiplier below which a condition counts as implausible at that age


def _curve(points: list[list[float]], age: float) -> float:
    if age <= points[0][0]:
        return points[0][1]
    for (a0, m0), (a1, m1) in zip(points, points[1:]):
        if age <= a1:
            return m0 + (m1 - m0) * (age - a0) / (a1 - a0)
    return points[-1][1]


def _consultations(d: dict[str, Any], age: int, sex: str) -> float:
    for band, by_sex in d["consultation_weights"].items():
        lo, hi = (int(x) for x in band.split("-"))
        if lo <= age <= hi:
            return by_sex.get(sex, 0.0)
    return 0.0


def match_condition(case: dict[str, Any], d: dict[str, Any]) -> dict[str, Any] | None:
    """Catalogue entry for a case: explicit condition_id first, then diagnosis name matching."""
    conditions = d["conditions"]
    if cid := case.get("condition_id"):
        return next((c for c in conditions if c["id"] == cid), None)
    ev = case.get("examiner_view", {})
    terms = [t.lower() for t in [ev.get("diagnosis", ""), *ev.get("diagnosis_accept", [])] if t]
    for c in conditions:
        names = [c["label"].lower(), c["id"].replace("_", " "), *c.get("aliases", [])]
        if any(name in term for name in names for term in terms):
            return c
    return None


def case_bounds(case: dict[str, Any]) -> tuple[int, int, list[str]]:
    lo, hi = case.get("age_range") or (ADULT_AGE, MAX_AGE)
    if hi < ADULT_AGE:
        raise ValueError(f"{case.get('case_id')}: patients must be adults (18+), age_range is {case.get('age_range')}")
    return max(lo, ADULT_AGE), min(hi, MAX_AGE), list(case.get("sex") or ["M", "F"])


def age_sex_distribution(case: dict[str, Any], d: dict[str, Any]) -> list[tuple[int, str, float]]:
    """Normalised P(age, sex | diagnosis) over every allowed (age, sex) pair."""
    lo, hi, sexes = case_bounds(case)
    cond = match_condition(case, d)
    cells = []
    for sex in sexes:
        for age in range(lo, hi + 1):
            if cond is None:
                w = 1.0
            else:
                w = _curve(cond["age_curve"], age) * cond.get("sex", {}).get(sex, 1.0) * _consultations(d, age, sex)
            cells.append((age, sex, max(w, 0.0)))
    total = sum(w for *_, w in cells)
    if total <= 0:  # every cell impossible: fall back to uniform so the case still runs
        return [(a, s, 1 / len(cells)) for a, s, _ in cells]
    return [(a, s, w / total) for a, s, w in cells]


def sample_age_sex(rng: random.Random, case: dict[str, Any], d: dict[str, Any]) -> tuple[int, str]:
    cells = age_sex_distribution(case, d)
    age, sex, _ = rng.choices(cells, weights=[w for *_, w in cells])[0]
    return age, sex


def plausibility_warnings(case: dict[str, Any], d: dict[str, Any]) -> list[str]:
    cond = match_condition(case, d)
    if cond is None:
        return ["diagnosis not in the condition catalogue, so ages are uniform inside the case's range "
                "(add it to epidemiology.yaml or set condition_id)"]
    warnings = []
    lo, hi = (case.get("age_range") or (ADULT_AGE, MAX_AGE))
    if lo < ADULT_AGE:
        warnings.append(f"age_range starts at {lo}: patients must be adults (18+)")
    for sex in case.get("sex") or ["M", "F"]:
        if cond.get("sex", {}).get(sex, 1.0) == 0:
            warnings.append(f"{cond['label']} is impossible for sex {sex}")
    at_lo, at_hi = _curve(cond["age_curve"], lo), _curve(cond["age_curve"], hi)
    if max(at_lo, at_hi, _curve(cond["age_curve"], (lo + hi) / 2)) < RARE:
        warnings.append(f"{cond['label']} is implausible across the whole range {lo}-{hi}")
    elif at_lo < RARE:
        warnings.append(f"{cond['label']} is very rare at age {lo}; consider raising the lower bound")
    elif at_hi < RARE:
        warnings.append(f"{cond['label']} is very rare at age {hi}; consider lowering the upper bound")
    return warnings
