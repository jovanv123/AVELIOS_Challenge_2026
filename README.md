# Virtual Interview Patient

The first app slice uses FastAPI to serve a browser client that connects to the
OpenAI Realtime API over WebRTC. The API key remains on the backend. Voice input
and output are handled by Realtime; text input is available as a fallback. The
session transcript can be downloaded as JSON, and the score panel is reserved
for the post-session grading integration.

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
exposing the API-key-backed session endpoint publicly.

## Run locally

1. Create a Python 3.12 virtual environment under your local AppData directory
   and install dependencies:

   ```powershell
   $venv = Join-Path $env:LOCALAPPDATA 'venvs\samuraji2026-py312'
   New-Item -ItemType Directory -Force -Path (Split-Path -Parent $venv) | Out-Null
   py -3.12 -m venv $venv
   & "$venv\Scripts\python.exe" -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set `OPENAI_API_KEY` in `.env`.
   The development model defaults to `gpt-realtime-2.1-mini`; use
   `gpt-realtime-2.1` for the demo.

3. Start the server:

   ```powershell
   & "$venv\Scripts\python.exe" -m uvicorn vip.backend.app.main:app --reload --host 127.0.0.1 --port 8000 --env-file .env
   ```

4. Open <http://localhost:8000> and choose a voice or text session.

Microphone access is available on localhost in current browsers. The transcript
download includes per-turn timestamps and any latency measurements observed by
the browser.

## Tests

```powershell
& "$venv\Scripts\python.exe" -m pytest
```