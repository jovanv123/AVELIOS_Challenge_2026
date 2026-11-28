"""Inspect sampled personas from the terminal.

    python -m vip.backend.patient                               # 2 patients for stable_angina_01
    python -m vip.backend.patient --case migraine --seeds 1 2 3
    python -m vip.backend.patient --seeds 42 --prompt           # also print the full system prompt
    python -m vip.backend.patient --seeds 42 7 --save           # write data/personas/*.json
"""

from __future__ import annotations

import argparse

from vip.backend.cases import load_cases

from .prompt import build_patient_prompt
from .sampler import sample_persona, save_persona
from .traits_text import band


def main() -> None:
    cases = load_cases()
    ap = argparse.ArgumentParser(prog="python -m vip.backend.patient")
    ap.add_argument("--case", default="stable_angina_01", choices=sorted(cases), metavar="CASE_ID")
    ap.add_argument("--seeds", type=int, nargs="+", default=[42, 7])
    ap.add_argument("--prompt", action="store_true", help="print the full system prompt")
    ap.add_argument("--save", action="store_true", help="save personas to data/personas/")
    args = ap.parse_args()

    case = cases[args.case]
    for seed in args.seeds:
        p = sample_persona(case, seed)
        t, v = p["traits"], p["voice"]
        print(f"=== seed {seed}: {p['name']}, {p['age']}{p['sex']}, {p['occupation']}, {p['family']}")
        print(f"    archetype: {p['archetype']}   humour: {t['humour']}")
        for k in ("openness", "verbosity", "anxiety", "health_literacy"):
            print(f"    {k:<16}{t[k]:.2f}  ({band(t[k])})")
        print(f"    visit:  {p['visit_reason']}")
        print(f"    quirks: {'; '.join(p['speech_quirks'])}")
        print(f"    voice:  {v['tts_voice']} at {v['rate']}x; {' '.join(v['delivery'] + v['presentation'])}")
        if args.save:
            print(f"    saved -> {save_persona(p)}")
        if args.prompt:
            print("\n" + build_patient_prompt(p, case["patient_view"]))
        print()


if __name__ == "__main__":
    main()
