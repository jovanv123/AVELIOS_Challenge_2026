"""Patient engine: case + seed -> persona -> system prompt, plus per-turn state. No network calls.

    persona = sample_persona(case, seed)                     # sampler.py (+ voice.py)
    prompt  = build_patient_prompt(persona, case["patient_view"])   # prompt.py
    state   = SessionState(persona, case["patient_view"])    # state.py, one per conversation
"""

from .distributions import load_distributions
from .prompt import build_patient_prompt
from .sampler import load_persona, sample_persona, save_persona
from .state import SessionState
from .voice import build_voice, turn_delivery

__all__ = ["sample_persona", "save_persona", "load_persona", "build_patient_prompt", "SessionState",
           "build_voice", "turn_delivery", "load_distributions"]
