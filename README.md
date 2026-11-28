# VIP – Virtual Interview Patient

A voice-first virtual patient that medical students can take a history from: it has a believable
medical story, a distinct personality and voice, and reveals facts only when asked the right
questions. Built at hackaTUM 2026 for the Avelios challenge.

Team: **Jovan** (patient engine) · **Nikola** (cases & scoring) · **Luka** (app & realtime voice).
The shared plan and contracts live in [`CLAUDE.md`](CLAUDE.md).

## Quick start

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env            # then fill in OPENAI_API_KEY (ask the team, never commit it)

.venv/bin/python -m backend.apps.student   # the game, as a student sees it   → http://127.0.0.1:8766
.venv/bin/python -m backend.apps.lab       # Patient Lab: debug view          → http://127.0.0.1:8765
.venv/bin/python -m backend.patient --case migraine --seeds 1 2   # personas in the terminal
```

Use `OPENAI_REALTIME_MODEL=gpt-realtime-2.1-mini` in `.env` while developing (about 3× cheaper);
switch to `gpt-realtime-2.1` for the demo. Every call's tokens are logged to `logs/usage.jsonl`.

## How a patient is made

```
case (Nikola) ──► age + sex ──► life ──► personality ──► extras ──► voice ──► prompt ──► per-turn state
                  P(age|dx)     job,      archetype +     worries,    Realtime   rules,      mood, openness
                  inside the    family,   Beta traits     sleep/mood, voice,     persona,    dice, voice cue
                  case range    name                      quirks      delivery   case facts
```

- **The case owns every medical fact** (symptoms, history, medication, smoking, alcohol). The
  **persona owns personality**: why they came, worries, sleep/mood, speech habits, voice.
- The diagnosis is only used offline (to weight age and pick audible cues such as breathlessness);
  it never reaches the patient prompt. Tests check this for every case.
- Same case + same seed = same patient; different seeds = clearly different people.

## Repository layout

```
backend/
  paths.py            every data/config/log location
  patient/            persona engine (pure Python, no network)
    sampler.py          case + seed → persona
    epidemiology.py     P(age, sex | diagnosis), plausibility checks for case files
    voice.py            persona + condition → Realtime voice, speed, delivery, audible cues
    prompt.py           persona + patient_view → system prompt
    state.py            per-conversation mood, openness dice, voice cue per turn
    traits_text.py      trait levels → speaking instructions
  cases/              case loading: full cases + simple_cases.json (converted), exam/test actions
  llm/                everything that talks to OpenAI
    session.py          session_config(persona, patient_view): the hand-off to the voice pipeline
    chat.py · story.py  text chat with a patient · short patient portrait
    usage.py            token usage log
  apps/
    student/            the game as a student sees it (no debug data reaches the browser)
    lab/                Patient Lab: persona, script, answer key, chat, story
data/
  cases/*.json          full hand-written cases (Nikola)
  simple_cases.json     simple medical-record cases (Nikola), converted on load
  distributions/*.yaml  persona sampling tables: archetypes, demographics, pools, epidemiology
  config/*.yaml         voices, exam/test costs, model pricing
tests/                engine, cases, voice, student-app tests
eval/                 case-file checks (Nikola); eval harness goes here
docs/                 challenge material (gitignored)
```

## For the voice pipeline (Luka)

```python
from backend.cases import load_cases
from backend.llm import session_config
from backend.patient import sample_persona, SessionState

case = load_cases()["stable_angina_01"]
persona = sample_persona(case, seed=42)
conn.session.update(session=session_config(persona, case["patient_view"]))   # prompt + voice + speed
state = SessionState(persona, case["patient_view"])
# text turn:  send state.wrap_student_turn(text) as the user message
# voice turn: after the student's audio, add state.next_turn(transcript) as a short text item
#             (mood + voice cue for this turn), then response.create
```

## Tests

```bash
.venv/bin/python -m pytest
```

If ROS (or anything else) sets `PYTHONPATH` on your machine, run `env -u PYTHONPATH .venv/bin/python -m pytest`.
