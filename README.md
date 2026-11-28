# VIP – Virtual Interview Patient

A voice-first virtual patient that medical students can take a history from: it has a believable
medical story, a distinct personality and voice, and reveals facts only when asked the right
questions. Built at hackaTUM 2026 for the Avelios challenge.

Team: **Jovan** (patient engine) · **Nikola** (cases & scoring) · **Luka** (app & voice pipeline).
The shared plan and contracts live in [`CLAUDE.md`](CLAUDE.md).

## The voice app

FastAPI serves the browser client and keeps the OpenAI API key on the backend.
For each spoken turn, the server sends the WAV to two OpenAI calls in parallel:
`gpt-4o-mini-transcribe` transcribes it, while `gpt-audio-1.5` returns a
transcript plus structured language and audible-delivery observations. The
transcript is sent to `gpt-4.1-mini` with recent conversation history, the
sampled persona, and `patient_view`; raw audio and `examiner_view` are not sent
to the patient model. The response is structured text plus emotion and
voice-style metadata. `gpt-4o-mini-tts` turns that text into audio by default;
ElevenLabs can be selected as an alternative. Text turns skip transcription
and speech analysis but still use the patient model and TTS.

Speech analysis runs alongside the patient reply: it does not delay or inform
that same reply, but updates the simulated patient's mood and is included in
later conversation history when available. At session end, a separate OpenAI
feedback call grades communication from the transcript; history and diagnosis
points are calculated locally. Downloaded dialogue JSON contains both sides
of the conversation and speech/response metadata, never raw student audio.

The case and persona modules are wired into the game. The patient model gets
only `patient_view`; `examiner_view` stays server-side for scoring. The
teammate-owned personality-file generation integration remains a planned,
replaceable adapter and is not currently called by the app.

### Product direction

The intended product is a daily game built around a virtual patient interview,
with a one-time score/feedback result. The MVP runs locally without accounts or
a remote database. A random browser device ID is stored in local storage; the
backend keeps completed results and each device’s streak in `logs/daily_games.json`.
One completed game is allowed per device per server-local calendar day. This
local data is not cross-device account history. Browsers do not expose a
reliable MAC address, so this ID identifies the browser’s local storage and can
be reset by clearing browser data or switching profiles.
After a game, the Daily statistics view compares its result with other completed
plays for the same case and challenge date on this server. It shows diagnosis
accuracy, turn counts, score rank, communication rubric themes, patient mood,
exam use, and missed diagnoses as aggregate counts. Each browser device counts
once per challenge; this is not account-level user tracking.

The planned personality flow takes a `.txt` personality file and a user prompt
and passes them through the teammate-owned OpenAI PI personality-generation
integration. The app should consume its generated persona through a backend
adapter once that integration's schema is agreed. The file and prompt describe
personality, not medical ground truth; case facts remain separate.

Later daily modes may include Wordle, Connections, and FourByThree. Keep result
records date- and game-mode-keyed so those modes can share the statistics
framework, but they are not part of this MVP.

### Web and mobile

The same responsive web UI is intended for desktop and mobile browsers; it
adapts to narrow screens and touch input without maintaining separate layouts or
game logic. It is not a native iOS/Android app. Browser microphone access on a
deployed site requires HTTPS. For hosted use, set `APP_ALLOWED_ORIGINS` to the
exact site origin and add appropriate access controls and request limits before
exposing the API-key-backed voice-turn and text-turn endpoints publicly.

## Run locally

1. Create a Python 3.12 virtual environment and install dependencies.

   Linux / macOS:

   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

   Windows (PowerShell), with the environment under your local AppData directory:

   ```powershell
   $venv = Join-Path $env:LOCALAPPDATA 'venvs\samuraji2026-py312'
   New-Item -ItemType Directory -Force -Path (Split-Path -Parent $venv) | Out-Null
   py -3.12 -m venv $venv
   & "$venv\Scripts\python.exe" -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set `OPENAI_API_KEY` in the repository
   root `.env`. Model defaults are `gpt-audio-1.5` for speech transcription and
   analysis, `gpt-4.1` for the patient response (`gpt-5.5` for the end-of-game feedback), and `gpt-4o-mini-tts` for
   speech. Never put the key in frontend files or paste it into chat. The
   `.env` file is git-ignored. Save `.env` and any edited case, configuration,
   or persona files as UTF-8, including on Windows.
   To use ElevenLabs for patient speech instead, set `TTS_PROVIDER=elevenlabs`,
   add `ELEVENLABS_API_KEY`, and configure the voice IDs described below.
   OpenAI currently lists `gpt-4o-mini-tts` for shutdown on January 6, 2027, so
   keep `OPENAI_TTS_MODEL` configurable and replace it before that date.

3. Start the voice app:

   ```bash
   .venv/bin/python -m uvicorn vip.backend.app.main:app --reload --host 127.0.0.1 --port 8000 --env-file .env
   ```

   ```powershell
   & "$venv\Scripts\python.exe" -m uvicorn vip.backend.app.main:app --reload --host 127.0.0.1 --port 8000 --env-file .env
   ```

4. Open <http://localhost:8000>, choose a voice or text session, and speak or
   type a question. Voice turns are push-to-talk: hold the Talk button (or
   Space) while speaking; the turn is captured in memory and sent on release. Use **Download dialogue JSON** to save the transcript,
   speech analysis, patient response, and voice-delivery metadata. Contracts
   and prompts are in `vip/backend/grading/`.

Microphone access is available on localhost in current browsers. The transcript
download includes per-turn timestamps and any latency measurements observed by
the browser.

The voice turn passes through three backend stages: `gpt-audio-1.5` analyzes the
student's WAV and produces the verbatim transcript plus observable language and
voice metadata; `gpt-4.1` receives that transcript, metadata, and
conversation history and returns patient text with `emotion` and `voice_style`;
the configured TTS provider speaks the reply using the returned style. With
the default `TTS_PROVIDER=openai`, this is `gpt-4o-mini-tts`. The analysis,
patient response, and TTS run sequentially, so their combined latency is
visible in the end-of-turn-to-first-audio measurement.

### ElevenLabs patient voice output

Set `TTS_PROVIDER=elevenlabs` and `ELEVENLABS_API_KEY` in the root `.env`.
ElevenLabs voice IDs come from your account's voice library; the app does not
guess IDs from a voice's name or metadata. Configure
`ELEVENLABS_VOICE_ID_M_YOUNGER`, `ELEVENLABS_VOICE_ID_M_OLDER`,
`ELEVENLABS_VOICE_ID_F_YOUNGER`, and `ELEVENLABS_VOICE_ID_F_OLDER` to select
voices for game patients (the age-band boundary is 55). `ELEVENLABS_VOICE_ID`
is the fallback for an unconfigured demographic bucket and for non-game
sessions. The selected ID stays fixed for that patient session.

Patient archetypes influence ElevenLabs' style setting, the LLM's per-turn
`voice_style` controls stability/style, and the sampled persona speaking rate
controls speed. Speech analysis and patient response generation still use
OpenAI; only the audio synthesis provider changes.

The browser retains only the current turn's microphone samples in memory,
including a short pre-roll. Raw student audio is sent to OpenAI for analysis,
but the app does not persist it as session data or include it in the downloaded
JSON. OpenAI's API data policy says API inputs are not used to train models by
default, but abuse-monitoring logs may retain content for up to 30 days. See
<https://developers.openai.com/api/docs/guides/your-data> for current controls
and exceptions.

### Launch scripts

The launch scripts live in `scripts/`, with one entry point in the repo root for each system:

| | macOS / Linux | Windows (Command Prompt or PowerShell) |
|---|---|---|
| Normal game | `./run.sh game` | `run game` (PowerShell: `.\run game`) |
| Pitch version | `./run.sh showcase` | `run showcase` |
| Phone preview | `./run.sh android [--wifi] [--showcase]` | `run android [-Wifi] [-Showcase]` |
| Another port | `PORT=8010 ./run.sh game` | `run game -Port 8010` |

On Windows, `android -Wifi` needs `openssl`, which comes with Git for Windows.

### On Android

`scripts/android.sh` opens the app in an Android-phone-sized preview in your browser (Pixel 8, Galaxy S24 or a
small phone, with rotate). With a phone connected over USB (USB debugging on, `adb` installed) it opens
the app on that phone instead, via `adb reverse`, so the microphone works. `scripts/android.sh --wifi` serves
it over HTTPS to a phone on the same Wi-Fi (self-signed certificate; it exposes the server to that whole
network, so only on a trusted one). Add `--showcase` for the Under the hood panel. `scripts/game.sh` runs the
normal game on this computer.

### Showcase mode (for the pitch)

`scripts/showcase.sh` (Windows: `run showcase`) starts the app with
`VIP_SHOWCASE=1` and opens the browser. Next to the normal game, a dark **Under the hood** panel shows
the sampled personality, live mood (and what moved it), the patient's unspoken thought each reply, which
facts they revealed or are holding back, and the hidden direction sent to the model. It shows case facts
in the browser, so use it for demos only. `PORT=8010 scripts/showcase.sh` picks another port.
The first patient of each run is scripted in `data/config/showcase.yaml` (by default a smoker who denies it
until asked again); every later patient is generated normally. The scripted stable-angina/downplayer
patient's statistics compare against synthetic demo games from `data/config/showcase_statistics.json`,
assigned the current challenge date at runtime. These records are never added to the real daily-game log.

## The patient engine

`vip/backend/patient` turns one of Nikola's cases into a believable, distinct patient:

```
case (Nikola) ──► age + sex ──► life ──► personality ──► extras ──► voice ──► prompt ──► per-turn state
                  P(age|dx)     job,      archetype +     worries,    voice,     rules,      mood, openness
                  inside the    family,   Beta traits     sleep/mood, speed,     persona,    dice, voice cue
                  case range    name                      quirks      delivery   case facts
```

- **The case owns every medical fact** (symptoms, history, medication, smoking, alcohol). The
  **persona owns personality**: why they came, worries, sleep/mood, speech habits, voice.
- The diagnosis is only used offline (to weight age and pick audible cues such as breathlessness);
  it never reaches the patient prompt. Tests check this for every case.
- Same case + same seed = same patient; different seeds = clearly different people.

### Local tools

```bash
.venv/bin/python -m vip.backend.apps.student   # the consultation as a student sees it → http://127.0.0.1:8766
.venv/bin/python -m vip.backend.apps.lab       # Patient Lab: persona, script, answer key, chat → http://127.0.0.1:8765
.venv/bin/python -m vip.backend.patient --case migraine --seeds 1 2   # personas in the terminal
```

These use the OpenAI Realtime API in text mode. Set `OPENAI_REALTIME_MODEL=gpt-realtime-2.1-mini`
in `.env` while developing (about 3× cheaper). Every call's tokens are logged to `logs/usage.jsonl`.

### Plugging a patient into the voice app

```python
from vip.backend.cases import load_cases
from vip.backend.patient import SessionState, build_patient_prompt, sample_persona

case = load_cases()["stable_angina_01"]
persona = sample_persona(case, seed=42)
system_prompt = build_patient_prompt(persona, case["patient_view"])   # static: cache-friendly
state = SessionState(persona, case["patient_view"])                    # one per conversation
# each student turn:  state.wrap_student_turn(transcript)  → the user message (adds mood + voice cue)
# TTS:                persona["voice"]["tts_voice"] (marin, cedar, ...) and, as delivery instructions,
#                     persona["voice"]["delivery"] + ["presentation"] + this turn's voice cue
```

For a Realtime session, `vip.backend.llm.session_config(persona, patient_view)` returns the
complete session (instructions, voice and speed).

## Repository layout

```
vip/
  frontend/              Luka: responsive browser UI
  backend/
    app/                 Luka: FastAPI voice-turn, patient, TTS, transcript/latency APIs
    grading/             response and speech-analysis prompts + schemas; scoring goes here
    patient/             persona engine: sampler, epidemiology, voice, prompt, per-turn state
    cases/               case loading (full + simple_cases.json), exam/test actions
    llm/                 OpenAI Realtime helpers: session_config, text chat, story, usage log
    apps/                student preview and Patient Lab
    paths.py             all data/config/log locations
    tests/               pytest
data/
  cases/*.json           full hand-written cases (Nikola)
  simple_cases.json      simple medical-record cases (Nikola), converted on load
  distributions/*.yaml   persona sampling tables
  config/*.yaml          voices, exam/test costs, model pricing
eval/                    case-file checks; eval harness goes here
docs/                    challenge material (gitignored)
```

## Tests

```bash
.venv/bin/python -m pytest
```

```powershell
& "$venv\Scripts\python.exe" -m pytest
```

If something on your machine sets `PYTHONPATH` (e.g. ROS), run `env -u PYTHONPATH .venv/bin/python -m pytest`.
