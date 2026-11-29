# `vip` — backend package

FastAPI server for the game and the spoken-turn pipeline, plus the persona engine behind each patient.

```
vip/
├── api/                 HTTP layer
│   ├── main.py          app entry point (uvicorn vip.api.main:app), static frontend
│   ├── schemas.py       request bodies and size limits
│   ├── security.py      allowed-origin check and per-browser device ID
│   └── routes/
│       ├── game.py      /api/game/{start,status,exam,interrupt,finish,statistics}, showcase diagnostics
│       └── turns.py     /api/voice-turn (WAV in, NDJSON out) and /api/text-turn
├── pipeline/            one conversation turn
│   ├── openai_client.py shared client + strict function-call parsing
│   ├── speech.py        transcription and structured voice analysis of the student
│   ├── patient_reply.py the patient model call (persona + patient_view only)
│   ├── tts.py           OpenAI / ElevenLabs speech synthesis with emotion and style
│   ├── turn.py          the full turn as returned to the browser
│   └── prompts/         system prompts and JSON schemas for the model calls
├── patient/             persona engine
│   ├── sampler.py       sample_persona(case, seed): demographics, archetype, Beta-distributed traits
│   ├── epidemiology.py  age/sex weighting by diagnosis inside the case's range
│   ├── voice.py         TTS voice, speed and delivery per persona
│   ├── prompt.py        build_patient_prompt(): static, cache-friendly system prompt
│   └── state.py         SessionState: live mood, openness, afterthoughts, voice cues per turn
├── cases/               load_cases(), record → plan-format conversion, exam/test actions
├── game/                sessions, clue tracking, daily results + streaks, showcase mode
├── feedback/            end-of-game communication grading (LLM, structured)
├── llm/                 OpenAI Realtime helpers (session config, text chat, usage log)
├── tools/               local dev servers: Patient Lab (:8765) and student preview (:8766)
└── paths.py             every on-disk location in one place
```

## Key rule: the patient never sees the answer

A case has two halves. `patient_view` holds the lay-language facts the patient may reveal.
`examiner_view` holds the diagnosis, the checklist, and the exam and test results. `patient/prompt.py`
and `pipeline/patient_reply.py` only ever receive `patient_view`, and tests check this for every case.

## Using the persona engine directly

```python
from vip.cases import load_cases
from vip.patient import SessionState, build_patient_prompt, sample_persona

case = load_cases()["stable_angina"]
persona = sample_persona(case, seed=42)                                # same seed → same patient
system_prompt = build_patient_prompt(persona, case["patient_view"])    # static: cache-friendly
state = SessionState(persona, case["patient_view"])                    # one per conversation
user_message = state.wrap_student_turn("Does it spread anywhere?")     # adds mood + voice cue
```

```bash
python -m vip.patient --case migraine --seeds 1 2   # print two personas for one case
python -m vip.tools.lab                              # Patient Lab: persona, answer key, chat
python -m vip.tools.student                          # the consultation as a student sees it
```

The dev tools use the OpenAI Realtime API in text mode and log token usage to `logs/usage.jsonl`.
