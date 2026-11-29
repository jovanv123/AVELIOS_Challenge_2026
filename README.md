<p align="center">
  <img src="docs/media/logo.png" alt="VIP" width="280" />
</p>

<h3 align="center">VIP — Virtual Interview Patient</h3>

<p align="center">
  A voice-first virtual patient that medical students can take a history from.<br />
  Built in 36 hours at <b>hackaTUM 2026</b> for the <b>Avelios</b> challenge.
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white" />
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" />
  <img alt="OpenAI" src="https://img.shields.io/badge/OpenAI-audio%20%C2%B7%20LLM%20%C2%B7%20TTS-412991?logo=openai&logoColor=white" />
  <img alt="Vanilla JS" src="https://img.shields.io/badge/frontend-vanilla%20JS-F7DF1E?logo=javascript&logoColor=black" />
  <img alt="Tests" src="https://img.shields.io/badge/tests-321%20passing-2e7d6b" />
</p>

<p align="center">
  <img src="docs/media/demo.gif" alt="A full consultation: history taking, examination, diagnosis and score" width="800" />
  <br /><sub>A full consultation, sped up 3×. Full-length recording: <a href="docs/media/demo.mp4"><code>docs/media/demo.mp4</code></a>.</sub>
</p>

---

## What it is

The student **talks** to an LLM-driven patient, takes a history, orders examinations and commits to a
diagnosis. Afterwards they get a **score and feedback** on what they found and how they communicated.
It's played like a daily puzzle game: one patient a day, with a streak and statistics.

The patient is built to behave like a real person, not a chatbot:

- **Selective disclosure.** Facts come out only when the right question is asked, in lay language.
  A *downplayer* says "Smoke? Not really…" until pressed, then admits "the odd cigarette still".
- **Medical consistency.** Every clinical fact comes from a hand-reviewed case file. Anything not in
  the case is denied consistently, and answers given early in the conversation are repeated back to
  the model so they don't drift.
- **Distinct personalities.** The same disease plays out differently for each patient: archetype,
  traits, occupation, worries, speech quirks and voice are sampled from distributions for every patient.
- **Live mood.** The patient's mood shifts with how the student talks to them. That mood drives the
  patient's emotion, their voice delivery and how much they open up.
- **No leaks by design.** The diagnosis and checklist live in an `examiner_view` that the patient
  prompt builder never reads, so the patient model cannot reveal them.

## Screenshots

| Consultation | Under the hood (showcase mode) |
|---|---|
| ![Consultation](docs/media/screenshots/consultation.png) | ![Under the hood](docs/media/screenshots/under-the-hood.png) |
| **Examination** — each check costs points | **Start screen** |
| ![Examination](docs/media/screenshots/examination.png) | ![Start screen](docs/media/screenshots/start-screen.png) |

| Result | Daily statistics |
|---|---|
| <img src="docs/media/screenshots/result.png" alt="Result" width="420" /> | <img src="docs/media/screenshots/daily-statistics.png" alt="Daily statistics" width="420" /> |

<p align="center">
  <img src="docs/media/screenshots/mobile-start.png" alt="Mobile start screen" width="230" />
  &nbsp;
  <img src="docs/media/screenshots/mobile-consultation.png" alt="Mobile consultation" width="230" />
  &nbsp;
  <img src="docs/media/screenshots/mobile-dark.png" alt="Mobile dark mode" width="230" />
  <br /><sub>The same responsive web app on a phone, in light and dark mode.</sub>
</p>

## How it works

![Architecture: one voice turn from the student's speech to the patient's spoken answer](docs/media/architecture.png)

One spoken turn:

1. The browser captures the student's turn (push-to-talk or automatic voice detection) as a short WAV file.
2. The server runs **two calls in parallel**: a fast transcription (`gpt-4o-mini-transcribe`) and a
   structured voice analysis (`gpt-audio-1.5`) of tone, pace and warmth.
3. The transcript goes to the **patient model** (`gpt-4.1`, strict function calling) together with
   the persona, the case's `patient_view` and the conversation history. The model returns the reply
   text, an emotion and a voice style, plus which case facts the reply revealed.
4. **TTS** (`gpt-4o-mini-tts`, or ElevenLabs) speaks the reply in the patient's own voice and mood.
5. The voice analysis finishes in the background and moves the patient's mood for the next turn.
6. After the consultation, history and diagnosis are scored locally against the `examiner_view`, and
   `gpt-5.5` grades communication from the transcript.

The response streams as NDJSON, so the student sees their transcript before the patient answers.
Every stage is timed, and the app shows the response latency as p50/p95.

## Tech stack

| Layer | Tech |
|---|---|
| Backend | Python 3.11+, FastAPI, Pydantic, Uvicorn |
| AI | OpenAI chat completions with strict tool calls, audio input, transcription and TTS; optional ElevenLabs voices; Realtime API for the dev tools |
| Frontend | Dependency-free HTML/CSS/JS, AudioWorklet microphone capture, responsive for desktop and mobile |
| Data | JSON case sets validated by JSON Schema, YAML sampling tables, local JSON store for results and streaks |
| Quality | 321 pytest tests: API, persona sampling, disclosure rules, scoring, data validation |

## Repository layout

```
.
├── src/vip/            Python package (backend)            → src/vip/README.md
│   ├── api/            FastAPI app and HTTP routes
│   ├── pipeline/       spoken-turn pipeline: speech → patient reply → TTS (+ prompts/schemas)
│   ├── patient/        persona engine: sampling, voice, prompt builder, per-turn mood state
│   ├── cases/          case loading and examination/test actions
│   ├── game/           sessions, clues, daily results and streaks, showcase mode
│   ├── feedback/       end-of-game communication feedback
│   ├── llm/            OpenAI Realtime helpers (used by the dev tools)
│   └── tools/          Patient Lab and student preview (local dev servers)
├── frontend/           browser app: HTML, css/, js/, assets/  → frontend/README.md
├── data/               cases, persona distributions, config   → data/README.md
├── tests/              pytest suite, grouped by area          → tests/README.md
├── launch/             app launchers (run.sh / run.cmd)       → launch/README.md
├── scripts/            data pipeline                          → scripts/README.md
├── docs/               team plan, architecture, media         → docs/README.md
└── pyproject.toml      package metadata, dependencies, pytest config
```

## Getting started

**Requirements:** Python 3.11+ and an OpenAI API key.

```bash
git clone https://github.com/jovanv123/samuraji2026.git
cd samuraji2026
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env          # then set OPENAI_API_KEY in .env
launch/run.sh game            # → http://127.0.0.1:8000
```

<details>
<summary>Windows (PowerShell)</summary>

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
copy .env.example .env        # then set OPENAI_API_KEY in .env
launch\run game
```
</details>

| Command | What it does |
|---|---|
| `launch/run.sh game` | The normal daily game |
| `launch/run.sh showcase` | Demo mode: adds the **Under the hood** panel (persona, live mood, hidden thoughts, secrets) |
| `launch/run.sh android [--wifi] [--showcase]` | Phone-sized preview, a phone on USB (`adb`), or a phone on Wi-Fi over HTTPS |
| `PORT=8010 launch/run.sh game` | Use another port |
| `.venv/bin/python -m pytest` | Run the test suite |

Or start the server directly:
`uvicorn vip.api.main:app --app-dir src --env-file .env`.

### Configuration

All settings live in `.env`; [`.env.example`](.env.example) documents each one.

- **Models** can be swapped via `OPENAI_PATIENT_MODEL`, `OPENAI_TRANSCRIBE_MODEL`,
  `OPENAI_AUDIO_ANALYSIS_MODEL`, `OPENAI_FEEDBACK_MODEL` and `OPENAI_TTS_MODEL`.
- **ElevenLabs voices:** set `TTS_PROVIDER=elevenlabs`, `ELEVENLABS_API_KEY` and one voice ID per
  sex and age band (`ELEVENLABS_VOICE_ID_M_OLDER`, …). Speech analysis and the patient reply still use OpenAI.
- **Hosting:** microphone access needs HTTPS outside `localhost`. Set `APP_ALLOWED_ORIGINS` to the
  site's exact origin, and add access control and rate limits before exposing the API-key-backed
  endpoints publicly.

### Privacy

The API key stays on the server. Raw student audio is held in memory for one turn only, sent to
OpenAI for analysis, and never stored or included in the downloadable transcript. Results and streaks
are kept in a local JSON file, keyed by a random per-browser ID. There are no accounts.

## Team

Built by a team of three at hackaTUM 2026:

| | Workstream |
|---|---|
| **Jovan** | Persona and behaviour engine: persona sampler, prompt builder, mood state, guardrails |
| **Nikola** | Medical ground truth and scoring: case files, PriMock57 conversion, scoring rubric |
| **Luka** | App and voice pipeline: web UI, audio capture, speech/LLM/TTS chain, latency, result screens |

The original planning document, with the contracts, behaviour rules and timeline, is in
[`docs/team-plan.md`](docs/team-plan.md).

## Acknowledgements

- Case data derived from [PriMock57](https://github.com/babylonhealth/primock57) (CC BY 4.0):
  Papadopoulos Korfiatis et al., *PriMock57: A Dataset Of Primary Care Mock Consultations*, ACL 2022.
- Challenge by [Avelios Medical](https://www.avelios.com/) at [hackaTUM 2026](https://hack.tum.de/).
