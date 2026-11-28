# Virtual Interview Patient

FastAPI serves the browser client and keeps the OpenAI API key on the backend.
The voice path is cascaded per turn: the browser detects the end of student
speech, OpenAI returns a transcript and voice analysis, a patient LLM returns
structured reply text and delivery metadata, and text-to-speech speaks the
reply. Text input remains a fallback. Downloaded dialogue JSON contains both
sides of the conversation and the per-turn speech and response metadata.

The patient case and persona modules are not integrated yet. Until they are,
the session instructions explicitly tell the model not to invent a patient
history.

## Product direction

The intended product is a daily game built around a virtual patient interview,
with a one-time score/feedback result. The MVP runs locally for one user: it
does not need accounts or a database. A daily streak can optionally be stored
in that browser; this is not cross-device account history.

The planned personality flow takes a `.txt` personality file and a user prompt
and passes them through the teammate-owned OpenAI PI personality-generation
integration. The app should consume its generated persona through a backend
adapter once that integration's schema is agreed. The file and prompt describe
personality, not medical ground truth; case facts remain separate.

Later daily modes may include Wordle, Connections, and FourByThree. Keep result
records date- and game-mode-keyed so those modes can share the statistics
framework, but they are not part of this MVP.

## Web and mobile

The same responsive web UI is intended for desktop and mobile browsers; it
adapts to narrow screens and touch input without maintaining separate layouts or
game logic. It is not a native iOS/Android app. Browser microphone access on a
deployed site requires HTTPS. For hosted use, set `APP_ALLOWED_ORIGINS` to the
exact site origin and add appropriate access controls and request limits before
exposing the API-key-backed voice-turn and text-turn endpoints publicly.

## Run locally

1. Create a Python 3.12 virtual environment under your local AppData directory
   and install dependencies:

   ```powershell
   $venv = Join-Path $env:LOCALAPPDATA 'venvs\samuraji2026-py312'
   New-Item -ItemType Directory -Force -Path (Split-Path -Parent $venv) | Out-Null
   py -3.12 -m venv $venv
   & "$venv\Scripts\python.exe" -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set `OPENAI_API_KEY` in the repository
   root `.env`. Model defaults are `gpt-audio-1.5` for speech transcription and
   analysis, `gpt-4.1-mini` for the patient response, and `gpt-4o-mini-tts` for
   speech. Never put the key in frontend files or paste it into chat. The
   `.env` file is git-ignored.
   OpenAI currently lists `gpt-4o-mini-tts` for shutdown on January 6, 2027, so
   keep `OPENAI_TTS_MODEL` configurable and replace it before that date.

3. Start the server:

   ```powershell
   & "$venv\Scripts\python.exe" -m uvicorn vip.backend.app.main:app --reload --host 127.0.0.1 --port 8000 --env-file .env
   ```

4. Open <http://localhost:8000>, choose a voice or text session, and speak or
   type a question. Voice turns are captured in memory and sent to the backend
   after a brief silence. Use **Download dialogue JSON** to save the transcript,
   speech analysis, patient response, and voice-delivery metadata. Contracts
   and prompts are in `vip/backend/grading/`.

Microphone access is available on localhost in current browsers. The transcript
download includes per-turn timestamps and any latency measurements observed by
the browser.

The voice turn passes through three backend stages: `gpt-audio-1.5` analyzes the
student's WAV and produces the verbatim transcript plus observable language and
voice metadata; `gpt-4.1-mini` receives that transcript, metadata, and
conversation history and returns patient text with `emotion` and `voice_style`;
`gpt-4o-mini-tts` speaks the reply using the returned style. The analysis,
patient response, and TTS run sequentially, so their combined latency is
visible in the end-of-turn-to-first-audio measurement.

The browser retains only the current turn's microphone samples in memory,
including a short pre-roll. Raw student audio is sent to OpenAI for analysis,
but the app does not persist it as session data or include it in the downloaded
JSON. OpenAI's API data policy says API inputs are not used to train models by
default, but abuse-monitoring logs may retain content for up to 30 days. See
<https://developers.openai.com/api/docs/guides/your-data> for current controls
and exceptions.

The patient case/persona integration is not connected yet. Until it is, the
patient prompt must not invent clinical history. The patient-generation step is
isolated behind a structured response contract so the teammate-owned patient
model can replace the default OpenAI model without changing voice capture or
the browser's JSON contract.

## Tests

```powershell
& "$venv\Scripts\python.exe" -m pytest
```