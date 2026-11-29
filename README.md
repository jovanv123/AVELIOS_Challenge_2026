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

## In the app

| A consultation in showcase mode | The result |
|---|---|
| <img src="docs/media/screenshots/under-the-hood.png" alt="Consultation with the Under the hood panel open" /> | <img src="docs/media/screenshots/result.png" alt="Result screen: correct diagnosis, 62/100" /> |
| On the left, the examination panel: each check costs points, and results stay visible. In the centre, the live conversation, with the clue the reply revealed highlighted. On the right, the *Under the hood* panel shows the sampled persona, live mood, the patient's unspoken thought, and which of the five hidden facts were uncovered. | After the student commits to a diagnosis, the score breaks down into history taking (clues found), diagnosis, communication (graded by an LLM from the transcript) and examination cost. |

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

## The patient engine

Every patient is generated from a case in a fixed order. The case supplies the medical facts; every
other layer is sampled.

```mermaid
flowchart LR
    C[("Case<br/>patient_view")] --> D["Age + sex<br/><sub>P(age | diagnosis)<br/>inside the case range</sub>"]
    D --> L["Life<br/><sub>job, family, name</sub>"]
    L --> P["Personality<br/><sub>archetype +<br/>Beta-sampled traits</sub>"]
    P --> X["Extras<br/><sub>worries, quirks,<br/>reason for visit</sub>"]
    X --> V["Voice<br/><sub>TTS voice, speed,<br/>delivery</sub>"]
    V --> PR["System prompt<br/><sub>rules → persona → facts<br/>(static, cache-friendly)</sub>"]
    PR --> S["Per-turn state<br/><sub>mood, openness roll,<br/>voice cue</sub>"]
    E[("examiner_view<br/>diagnosis, checklist")] -. never read .-x PR
    style E stroke-dasharray: 4 4
```

Each archetype draws its traits from its own Beta distribution. Two patients with the same disease
can therefore differ a lot: a *downplayer* rarely volunteers anything, while an *anxious* patient
talks a lot and worries out loud.

<p align="center">
  <img src="docs/media/persona-traits.svg" alt="Mean and 10th–90th percentile of openness, verbosity and anxiety for each of the seven archetypes" width="900" />
  <br /><sub>Generated from <code>data/distributions/archetypes.yaml</code> by <code>scripts/docs/persona_traits_chart.py</code>.</sub>
</p>

Here is the same jargon-heavy question, *"Have you had any dyspnoea?"*, answered by each archetype
(style lines from the persona tables):

| Archetype | Reply |
|---|---|
| downplayer | "Any what? No idea what that is, doc." |
| anxious | "I— sorry, I don't know what that is. Is that bad?" |
| chatty | "Dis-what now? You'll have to say that in normal words for me." |
| stoic | "I don't know that word. Can you put it plainly?" |
| irritable | "Dys-what? Speak plain English, please." |
| embarrassed | "Sorry, I don't... what does that mean?" |
| researcher | "Dyspnoea... that's breathlessness, right? I saw that word on a forum." |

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
├── scripts/            data pipeline, README chart generator  → scripts/README.md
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
