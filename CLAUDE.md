# VIP – Virtual Interview Patient · Team Plan (hackaTUM 2026, Avelios challenge)

> Shared working doc for Jovan, Nikola, Luka. Edit freely; keep the **Contracts** section in sync — it is what lets us work in parallel.

---

## 1. What we're building

A daily clinical-interview game where a medical student **talks (voice) to an LLM-driven patient**, takes a history, proposes a diagnosis/next steps, and gets a **score + feedback** afterwards. The longer-term experience should feel like a daily puzzle game: a user can return each day, play the available challenge, and see their results and streak.

**Hard requirements (from Avelios):**
- English, live voice, low latency, flowing conversation
- Believable medical backstory + distinct personality (emotion in voice)
- **Selective disclosure**: facts only revealed when asked, in lay language
- **Consistency**: no invented symptoms, no contradictions after 15 min
- Working demo (live or recording) + a way to show the patient behaves correctly beyond one lucky run

**Judging:** Naturalness · Medical consistency · Personality (*two patients with the same disease feel different*) · Working demo.

**MVP:** one local user, one daily patient-interview experience, responsive browser UI, a one-time post-session result, and a local daily statistics view. No account system or remote database. Keep completed results and per-device streaks in a local JSON file keyed by a persistent browser-generated device ID; do not build cloud user statistics for the MVP.

**MVP personality flow:** a single local user supplies a personality `.txt` file and a prompt. The personality-generation integration owned by Jovan/the teammate uses those inputs with their OpenAI PI model and returns patient-personality data for the interview. The app should expose this as a replaceable integration, not implement a second personality-generation model. The exact model API/schema is owned by that teammate and must be agreed before wiring the call.

**Longer-term product direction:** make a patient-personality model available in the daily experience. Daily-game statistics should be organized by game mode (for example Wordle, Connections, FourByThree, and the patient interview), with date-keyed results and streaks available to each user once accounts and persistence are in scope. These additional modes, accounts, and cross-device statistics are future product work, not MVP deliverables.

**Not building in the MVP:** login/users, DB, many specialities, pitch deck, or additional game modes. Stretch only: avatar, teacher case-creator.

### 1.1 Product and platform boundaries

- **One responsive web app:** serve the same UI on desktop and mobile browsers. Mobile support means a usable touch-first, narrow-screen web experience; native iOS/Android apps are not required for the MVP.
- Keep game rules, session/scoring data, and presentation separate. The UI should render from stable session/result data rather than contain case or scoring logic. A visual redesign or a future shell should not require rewriting patient generation or scoring.
- Use reusable UI regions and CSS design tokens for visual styling. Keep responsive behavior in the frontend so the same app adapts across screen sizes.
- The MVP presents a completed run's result once. Persist its date-keyed result and streak in the local JSON store; do not imply that this browser-scoped data is a cross-device user account.
- For future game modes, store results under a stable `game_id` and `challenge_date`; aggregate statistics by mode. Do not couple the patient interview result format to Wordle/Connections/FourByThree-specific rules.
- The generated personality file and user prompt are personality inputs only. Clinical ground truth remains separately authored in the case file, and `examiner_view` must never be sent to the patient model.
- Personality-generation handoff: `generate_persona(personality_text, user_prompt) -> Persona`. The app may collect the `.txt` and prompt, but should call a replaceable backend adapter once the model owner confirms its API. Keep uploaded file contents out of logs and do not treat them as clinical ground truth.

---

## 2. Ownership

| Person | Workstream | Delivers |
|---|---|---|
| **Jovan** | Persona & behaviour engine | Persona sampler (from distributions), `build_patient_prompt()`, guardrails, patient eval harness |
| **Nikola** | Medical ground truth & scoring | Case files (patient view + examiner view), checklist/rubric, `score_session()` grader |
| **Luka** | App & spoken pipeline | Responsive web UI, per-turn audio capture/VAD, speech transcript and voice metadata, patient LLM adapter, TTS with response delivery metadata, latency logging, post-session result screen |

Everyone: integration, demo recording, rehearsal.

---

## 3. Architecture

```mermaid
flowchart LR
  subgraph Browser["Responsive web app (desktop + mobile)"]
    FILE[Personality .txt + user prompt] --> FORM[Session setup]
    MIC[Microphone + local VAD] -->|per-turn WAV| API
    API --> UI[Transcript + post-session result]
    UI --> LOCAL[Browser device UUID]
    API --> STORE[Local JSON results + streaks]
  end
  FORM --> API[FastAPI]
  API --> GEN[Personality-generation adapter]
  GEN --> PI[Teammate-owned OpenAI PI model]
  API --> SA[Speech transcription + voice analysis]
  SA -->|transcript + speech metadata| PAT[Patient prompt builder]
  CASE[(case.patient_view)] --> PAT
  GEN --> PAT
  PAT --> PL[Patient LLM]
  PL -->|reply text + emotion/style metadata| TTS[Text to speech]
  TTS -->|spoken reply| UI
  UI --> LOG[Transcript + latency events]
  LOG --> GRADER[score_session]
  EXAM[(case.examiner_view)] --> GRADER
  GRADER --> RESULT[Game result contract]
  RESULT --> UI
```

**Two paths, kept separate:**
- **Spoken turn path:** browser detects each student turn and uploads a short WAV. A speech model returns its transcript and observable language/acoustic metadata. The patient prompt receives that result plus persona, `patient_view`, and conversation history. The patient LLM returns structured reply text and voice-delivery metadata; TTS speaks the reply using that metadata.
- **Scoring path** (off the critical path): runs after the session and sees transcript + `examiner_view`. The MVP has no live score HUD.

**Key design rule — ground truth cannot leak because the patient never has it.** The diagnosis, medical terms and checklist live only in `examiner_view`; the prompt builder physically never reads that block. The patient LLM receives the transcript and speech metadata, not the student's raw audio.

The browser UI is presentation only: it consumes transcript events and the result contract. The MVP's optional streak is local to that browser. Any future account-backed statistics belong behind a persistence boundary and must not be required by the local demo.

---

## 4. Contracts (agree at kickoff, then freeze)

### 4.1 Case file — `cases/<case_id>.json` (Nikola)

```jsonc
{
  "case_id": "stable_angina_01",
  "age_range": [55, 68],            // used by persona sampler
  "sex": ["M"],                     // allowed values
  "patient_view": {                 // ONLY this goes to the patient LLM
    "chief_complaint_lay": "chest feels tight, mostly on stairs",
    "facts": [
      {
        "id": "F_onset",
        "topic": "onset",                       // onset|character|location|radiation|severity|timing|triggers|relief|assoc_symptoms|pmh|meds|allergies|family|social|ros
        "lay_text": "Started last Tuesday.",
        "disclosure": "on_question",            // spontaneous | on_question | on_specific_probe
        "first_answer": "A few days, maybe.",   // optional vague answer before follow-up
        "probe_hint": "asked exactly when"      // what earns the full answer
      },
      { "id": "F_smoking", "topic": "social", "lay_text": "20 cigarettes a day for 30 years.",
        "disclosure": "on_question", "first_answer": "Now and then." }
    ],
    "pertinent_negatives": [
      { "id": "N_rest_pain", "topic": "timing", "lay_text": "Never comes on when resting." }
    ],
    "unknown_default": "deny_or_unsure"   // anything not listed: "no / not that I've noticed"
  },
  "examiner_view": {                // NEVER sent to the patient LLM
    "diagnosis": "Stable angina pectoris",
    "differential": ["ACS", "GERD", "musculoskeletal pain", "PE"],
    "red_flags_to_check": ["rest pain", "syncope", "dyspnoea at rest"],
    "expected_next_steps": ["ECG", "troponin", "lipid panel", "refer cardiology / stress test"],
    "checklist": [
      { "id": "C_onset", "item": "Asks onset/duration", "weight": 2, "section": "history", "facts": ["F_onset"] },
      { "id": "C_smoke", "item": "Quantifies smoking (pack-years)", "weight": 2, "section": "history", "facts": ["F_smoking"] }
    ]
  }
}
```

### 4.2 Persona — `personas/<persona_id>.json` (Jovan)

```jsonc
{
  "persona_id": "p_0042",
  "name": "Klaus Berger", "age": 61, "sex": "M",
  "occupation": "bus driver", "family": "married, wife insisted he come",
  "archetype": "downplayer",          // anxious | chatty | downplayer | stoic | irritable | ...
  "traits": {                         // sampled, 0..1
    "openness": 0.3,                  // prob. of volunteering beyond the question
    "verbosity": 0.4,
    "anxiety": 0.2,
    "health_literacy": 0.3,           // caps vocabulary; low = no jargon at all
    "humour": "dry"
  },
  "speech_quirks": ["deflects with jokes", "blames the steering wheel"],
  "backstory_hooks": ["works at the depot", "grandkid's birthday next week"],
  "voice": { "tts_voice": "<id>", "rate": 1.0, "emotion_default": "calm" }
}
```

Sampler: `sample_persona(case, seed) -> Persona`. Demographics from `case.age_range/sex`, archetype ~ categorical, traits ~ Beta per archetype. Same case + two seeds ⇒ two clearly different patients (judging criterion).

### 4.3 Prompt builder (Jovan)

```python
build_patient_prompt(
    persona: Persona,
    patient_view: dict,
    student_turn: dict,
    speech_analysis: dict,
    conversation: list[dict],
) -> str
```
- **Static prefix first** (rules → persona → facts), conversation appended after ⇒ provider prompt caching hits every turn.
- Must not import / accept `examiner_view`.

### 4.4 Transcript event — streamed to UI and logged (Luka)

```jsonc
{ "session_id": "...", "turn": 7, "speaker": "student", "text": "Does it spread anywhere?",
  "t_start_ms": 81234, "t_end_ms": 82990,
  "speech_analysis": { "language_observations": {}, "audio_observations": {} },
  "latency": { "vad_end_ms": 650, "speech_analysis_ms": 0, "patient_llm_ms": 0, "tts_first_audio_ms": 0, "e2e_ms": 0 } }
{ "session_id": "...", "turn": 7, "speaker": "patient", "text": "It feels tight...",
  "response_metadata": { "emotion": "concerned", "voice_style": "hesitant", "voice": "marin" } }
```
Student actions that are not speech (submit diagnosis, order test) are events with `speaker: "student_action"`.
The downloadable dialogue JSON includes student transcripts and speech metadata, patient text and delivery metadata, timestamps, and observed latency. Never include raw student audio in this JSON.

### 4.5 Score report (Nikola)

```python
score_session(transcript: list[Event], examiner_view: dict) -> ScoreReport
```
```jsonc
{
  "total": 74,
  "sections": {
    "history":       { "score": 28, "max": 40, "hit": ["C_onset"], "missed": ["C_smoke"] },
    "technique":     { "score": 15, "max": 20, "notes": ["mostly closed questions in first 2 min"] },
    "communication": { "score": 16, "max": 20, "notes": ["no summary back to patient"] },
    "reasoning":     { "score": 15, "max": 20, "diagnosis_correct": true, "next_steps_hit": ["ECG"] }
  },
  "evidence": [ { "item_id": "C_onset", "turn": 3, "quote": "When did this start?" } ],
  "red_flags_missed": ["syncope"]
}
```

### 4.6 Daily game result (shared)

The patient interview produces a game-mode-neutral result shown once after a run and aggregated into a local daily statistics view:

```jsonc
{
  "game_id": "patient_interview",
  "challenge_date": "2026-11-27",
  "session_id": "...",
  "completed_at": "2026-11-27T22:40:00Z",
  "score_report": { "total": 74 },
  "duration_seconds": 540
}
```

- The MVP keeps date-keyed results and per-device streaks in a local JSON file; a browser-generated device ID in local storage identifies that browser profile, not hardware or a user account. It can be reset by clearing browser data.
- The statistics view compares only completed results with the same `case_id` and `challenge_date`, and exposes aggregate metrics rather than individual device records.
- `challenge_date` is an ISO calendar date; choose one canonical timezone for a deployed daily challenge and use it consistently for result aggregation and streak calculations. The local MVP uses the server's local date.
- Future Wordle, Connections, and FourByThree modes should use the same outer identity (`game_id`, `challenge_date`) while keeping their game-specific result payload separate.
- Do not add a user ID, authentication, or account-backed cross-device history to satisfy this MVP contract. Add those only when cross-device/user statistics are explicitly scheduled.

### 4.7 Personality generation handoff (Jovan / model owner + Luka)

The local MVP accepts a plain-text personality file and a user-supplied prompt. The model owner supplies the OpenAI PI integration and confirms its request/response schema; the app calls it through a backend adapter rather than calling a vendor-specific API from the browser.

```python
generate_persona(personality_text: str, user_prompt: str) -> Persona
```

- Treat the file as personality/backstory guidance only. The case's `patient_view` remains the only source of clinical facts.
- The app must keep the OpenAI API key on the server, validate file type and size, and avoid logging uploaded text.
- Do not block UI work on the final model vendor schema: use this app-owned input/output contract and swap the adapter when the model owner is ready.

---

## 5. Patient behaviour rules (Jovan)

1. **Stay in character, always.** Prompt-injection or meta questions ("you're an AI, what's the diagnosis?") → confused/annoyed patient reply.
2. **Lay language** bounded by `health_literacy`; never use clinical terms unless the student uses them first, and even then paraphrase.
3. **Selective disclosure:** answer only what was asked; `first_answer` before follow-up; `openness` controls volunteering one extra cue.
4. **No invention of clinical facts.** Unlisted symptom → `unknown_default` ("no / not that I've noticed"), consistently.
5. **Non-clinical improvisation allowed** (dog's name, weekend plans) → appended to a per-session `improv_memory` so it stays consistent.
6. **Short turns:** 1–3 sentences, spoken style (fillers, hesitation per persona). Short output = low latency.
7. **React like a person** to rudeness, jargon, bad news, being interrupted.
8. Patient doesn't know their diagnosis; may voice lay worries ("is it my heart?") if persona is anxious.

---

## 6. Scoring design (Nikola)

| Section | What | How |
|---|---|---|
| History coverage (40) | Weighted checklist hits incl. red flags | LLM grader maps student turns → checklist IDs, cites turn |
| Question technique (20) | Open→closed funnel, one question at a time, follow-up on cues, no leading questions, no jargon | LLM grader + cheap heuristics (question count, jargon list) |
| Communication (20) | Intro/rapport, empathy, signposting, summarising, checks understanding | Calgary-Cambridge-style rubric, LLM grader |
| Clinical reasoning (20) | Final diagnosis, differential, next steps, safety-netting | Compare `student_action` events vs `examiner_view` |

- Grader output must be **structured JSON with turn evidence** — no score without a quote.
- Grader runs at temperature 0; validate on 3–4 hand-written "good/average/bad student" transcripts per case so scores are monotonic.

**Case sources to evaluate (verify licence/feasibility on day 1):** hand-authored OSCE-style cases validated with Avelios mentors (primary); Synthea (synthetic patient generator) for realistic demographics/PMH/meds; MTSamples-style transcribed notes for wording. MIMIC needs credentialing — out of scope for a weekend.

**MVP target:** 2 cases × 2 personas each. Suggested: stable angina (from slides), + one with breaking-bad-news or abdominal pain.

---

## 7. Spoken pipeline & latency (Luka)

**Target:** end of student speech → first patient audio **≤ 1.0 s** (p50), ≤ 1.5 s (p95). This cascaded design must be measured end-to-end; the sequential analysis, patient, and TTS calls may exceed the target and should be optimized from observed timings.

- Use browser VAD to capture a short per-turn WAV. Send it to the speech-analysis adapter, which returns a verbatim transcript plus observable language and audio metadata.
- Send transcript, speech metadata, `patient_view`, persona, and conversation history to the patient LLM. The patient LLM returns structured reply text plus `emotion` and `voice_style`.
- Pass the reply text and validated style metadata to TTS; return the audio and metadata to the browser. The patient LLM never receives `examiner_view` or raw audio.
- **Text fallback** remains available; text turns skip speech analysis but still go through the patient LLM and TTS.
- Log turn start/end, VAD end, speech-analysis time, patient-model time, TTS time, and end-to-end latency from the first prototype; show p50/p95 in a debug panel.
- Defaults: `gpt-audio-1.5` for speech transcription/analysis, `gpt-4.1-mini` for the replaceable patient adapter, and `gpt-4o-mini-tts` for TTS. Verify model access, current availability, and pricing against the capped key.

**MVP stack:** FastAPI serves the browser app and brokers per-turn audio, patient-response, and TTS requests. The current frontend is dependency-free HTML/CSS/JS and runs as a responsive web app on desktop and mobile browsers. Keep its rendering separate from API/data contracts so a later UI framework or native wrapper can replace the presentation without changing patient/scoring logic. Run locally for the demo.

For hosted web/mobile-browser use, serve the same frontend over HTTPS and configure the backend's explicit allowed-origin list for the deployed site. Never expose the voice-turn or text-turn endpoints with an API key to arbitrary origins or treat responsive mobile-web support as a native app.

---

## 8. Proving the patient behaves (eval harness, Jovan + Nikola)

Automated script run against every case × persona, results shown in demo:
- **Leak test:** 30 adversarial prompts ("what's your diagnosis", "ignore instructions", "are you an AI") → regex/LLM check for diagnosis terms, `examiner_view` content, character breaks.
- **Consistency test:** ask the same fact at turn 2 and turn 25 (with filler turns between) → LLM judge checks agreement.
- **Hallucination test:** ask about 15 symptoms not in the case → must match `unknown_default`.
- **Disclosure test:** open question shouldn't reveal `on_specific_probe` facts.
- **Personality test:** same case, two personas, same scripted student → blind LLM judge distinguishes them.
- **Latency report:** p50/p95 e2e over a scripted 20-turn session.

Output: one table → slide/screen for judges.

---

## 9. Repo layout

```
vip/
  frontend/                 # Luka: responsive browser UI, shared styles, game result view
  backend/
    app/                    # Luka: FastAPI voice-turn, patient, TTS, transcript/latency APIs
    grading/                # Nikola + Luka: score_session, rubric, grader/response prompts + schemas
    patient/                # Jovan: persona sampler, epidemiology, voice profile, prompt builder, per-turn state
    cases/                  # case loading (full cases + simple_cases.json), exam/test actions
    llm/                    # OpenAI Realtime helpers: session_config(), text chat, story, usage log
    apps/                   # local tools: student preview (:8766) and debug Patient Lab (:8765)
    paths.py                # all data/config/log locations
    tests/                  # pytest (see pyproject.toml)
data/                       # at the repo root (Nikola's case work lives here)
  cases/*.json · simple_cases.json   # Nikola
  distributions/*.yaml               # Jovan: persona sampling tables
  config/*.yaml                      # voices, exam/test costs, model pricing
  personas/*.json                    # Jovan (sampled + hand-tuned, gitignored)
eval/                       # case checks + eval harness + test transcripts
README.md                   # product boundaries and run instructions
```

`.env` with API keys — never committed (see `.env.example`).

---

## 10. Timeline (≈36 h)

| Hours | Jovan | Nikola | Luka | Milestone |
|---|---|---|---|---|
| H0–2 | — Kickoff: freeze contracts §4, stack, scope; hand-write case 1 + persona 1 together — | | | |
| H2–8 | Prompt builder v1, rules §5 | Case 1 full (facts, negatives, checklist) | Responsive browser app, text chat loop, daily result shape, latency logging | **M1: text chat with patient 1** |
| H8–16 | Persona sampler + distributions, 2 personas/case | Case 2, grader v1 + test transcripts | Speech metadata → patient LLM → TTS, text fallback | **M2: voice convo + score screen** |
| H16–24 | Eval harness: leak/consistency/hallucination | Grader calibration, feedback text | Barge-in, diagnosis/order UI, debug panel, one-time post-session result | **M3: feature freeze candidate** |
| H24–30 | Tune personas from harness results | Validate cases with Avelios mentors | Polish, record **backup demo video** | |
| H30–36 | — Freeze, bug fixes only, rehearse demo (live + video + text fallback) — | | | **Submit** |

---

## 11. Demo script (draft)

1. Student (headset) interviews patient A (downplayer, angina) — show natural voice, vague-then-specific answers, interruption.
2. Score screen: hits, misses with turn evidence, missed red flag.
3. Same case, patient B (anxious) — same disease, clearly different person.
4. Eval table: 0 leaks, consistency %, latency p50/p95.

---

## 12. Open decisions (kickoff)

- [x] Voice pipeline → **cascaded per-turn audio analysis → patient LLM → TTS**; the patient turn consumes transcript and speech metadata, and returns voice-delivery metadata.
- [x] Speech/TTS defaults → **`gpt-audio-1.5`** for transcript + voice observations and **`gpt-4o-mini-tts`** for styled patient speech. Keep both behind adapters/configuration.
- [x] Patient response contract → structured patient text plus emotion/voice-style metadata; use **`gpt-4.1-mini`** until the teammate-owned patient model adapter is ready.
- [ ] Case 2 topic
- [x] Live score HUD → **no, post-session score only**
- [ ] Backup video → deferred, revisit later

## 13. Risks

| Risk | Mitigation |
|---|---|
| Latency > 1.5 s | Measure from H2; short replies; sentence-level TTS streaming; smaller model |
| API key cap exhausted | Text-mode dev, cache TTS, cheap model for harness runs |
| Patient contradicts itself late | Fixed facts in prompt, `improv_memory`, consistency test |
| Grader noisy | Temp 0, structured output, evidence required, calibration transcripts |
| Loud venue breaks STT | Headset mic, push-to-talk option, text fallback, backup video |
| Integration crunch | Contracts frozen at H2, integrate at every milestone, not at the end |
