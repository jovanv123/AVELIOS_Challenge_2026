# VIP – Virtual Interview Patient · Team Plan (hackaTUM 2026, Avelios challenge)

> Shared working doc for Jovan, Nikola, Luka. Edit freely; keep the **Contracts** section in sync — it is what lets us work in parallel.

---

## 1. What we're building

A web game where a medical student **talks (voice) to an LLM-driven patient**, takes a history, proposes a diagnosis/next steps, and gets a **score + feedback** afterwards.

**Hard requirements (from Avelios):**
- English, live voice, low latency, flowing conversation
- Believable medical backstory + distinct personality (emotion in voice)
- **Selective disclosure**: facts only revealed when asked, in lay language
- **Consistency**: no invented symptoms, no contradictions after 15 min
- Working demo (live or recording) + a way to show the patient behaves correctly beyond one lucky run

**Judging:** Naturalness · Medical consistency · Personality (*two patients with the same disease feel different*) · Working demo.

**Not building:** login/users, DB, polished UI, many specialities, pitch deck. Stretch only: avatar, teacher case-creator.

---

## 2. Ownership

| Person | Workstream | Delivers |
|---|---|---|
| **Jovan** | Persona & behaviour engine | Persona sampler (from distributions), `build_patient_prompt()`, guardrails, patient eval harness |
| **Nikola** | Medical ground truth & scoring | Case files (patient view + examiner view), checklist/rubric, `score_session()` grader |
| **Luka** | App & realtime pipeline | Web UI, STT → LLM → TTS streaming, turn-taking/barge-in, latency logging, score screen |

Everyone: integration, demo recording, rehearsal.

---

## 3. Architecture

```mermaid
flowchart LR
  subgraph Browser
    MIC[Mic + VAD] --> WS
    WS --> SPK[Audio playback]
    UI[Chat transcript / Score screen]
  end
  WS[WebSocket] <--> SRV[Backend session]
  SRV --> STT[Streaming STT]
  STT --> LLM[Patient LLM - streaming]
  LLM -->|sentence chunks| TTS[Streaming TTS]
  TTS --> SRV
  CASE[(case.patient_view)] --> PB[build_patient_prompt]
  PERS[(persona)] --> PB
  PB --> LLM
  SRV --> LOG[(transcript + latency log)]
  LOG --> GRADER[score_session]
  EXAM[(case.examiner_view)] --> GRADER
  GRADER --> UI
```

**Two paths, kept separate:**
- **Realtime path** (latency-critical): one streaming LLM call per turn. Sees only persona + `patient_view`.
- **Scoring path** (off the critical path): runs after the session (optionally async per turn for a live HUD). Sees transcript + `examiner_view`.

**Key design rule — ground truth cannot leak because the patient never has it.** The diagnosis, medical terms and checklist live only in `examiner_view`; the prompt builder physically never reads that block.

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
build_patient_prompt(persona: Persona, patient_view: dict) -> str
```
- **Static prefix first** (rules → persona → facts), conversation appended after ⇒ provider prompt caching hits every turn.
- Must not import / accept `examiner_view`.

### 4.4 Transcript event — streamed to UI and logged (Luka)

```jsonc
{ "session_id": "...", "turn": 7, "speaker": "student", "text": "Does it spread anywhere?",
  "t_start_ms": 81234, "t_end_ms": 82990,
  "latency": { "vad_end_ms": 0, "stt_final_ms": 180, "llm_ttft_ms": 410, "tts_first_audio_ms": 220, "e2e_ms": 810 } }
```
Student actions that are not speech (submit diagnosis, order test) are events with `speaker: "student_action"`.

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

## 7. Realtime pipeline & latency (Luka)

**Target:** end of student speech → first patient audio **≤ 1.0 s** (p50), ≤ 1.5 s (p95).

| Stage | Budget | Tricks |
|---|---|---|
| VAD end-of-turn | 300–500 ms | Tune silence threshold; don't cut thinking-aloud pauses too early |
| STT final | ≤ 200 ms | Streaming STT, partials already flowing |
| LLM first token | ≤ 400 ms | Small/fast model, cached static prefix, short history window + summary |
| TTS first audio | ≤ 250 ms | Stream LLM → TTS by sentence/clause, not full reply |

- **Barge-in:** student speech during playback → stop TTS, cancel LLM stream, truncate patient turn in history to what was actually spoken.
- **Text fallback** always available (loud room, Avelios recommends it). Browser Web Speech API is a free STT fallback.
- Log every stage per turn from the **first prototype** (contract 4.4); show p50/p95 in a debug panel.
- **Kickoff decision:** cascaded STT→LLM→TTS (more control, per-stage timing, swap parts) **vs** OpenAI Realtime speech-to-speech (lowest latency, built-in VAD/barge-in, less control). Proposal: start cascaded + text-first, benchmark Realtime around H8, keep the winner. Check current model names, limits and pricing against the capped key.
- Cache: identical TTS clips (greetings, fillers), case/persona prompt prefix.

**Proposed stack (confirm at kickoff):** Vite/React frontend · Python FastAPI + WebSocket backend (Nikola's/Jovan's code drops in as Python modules) · run locally on a laptop for the demo.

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
backend/
  paths.py                  # all data/config/log paths
  app/                      # Luka: ws server, session, audio, latency log
  patient/                  # Jovan: sampler, epidemiology, voice, prompt builder, per-turn state
  cases/                    # case loading (full + simple_cases.json), exam/test actions
  llm/                      # OpenAI Realtime: session_config() hand-off, chat, story, usage log
  grading/                  # Nikola: score_session, rubric, grader prompts
  apps/student/ · apps/lab/ # local student preview (8766) and debug Patient Lab (8765)
data/
  cases/*.json · simple_cases.json   # Nikola
  distributions/*.yaml               # Jovan: persona sampling tables
  config/*.yaml                      # voices, exam costs, pricing
tests/                      # unit tests (pytest, see pyproject.toml)
eval/                       # case checks + eval harness + test transcripts
README.md                   # run instructions
```

`.env` with API keys — never committed (see `.env.example`).

---

## 10. Timeline (≈36 h)

| Hours | Jovan | Nikola | Luka | Milestone |
|---|---|---|---|---|
| H0–2 | — Kickoff: freeze contracts §4, stack, scope; hand-write case 1 + persona 1 together — | | | |
| H2–8 | Prompt builder v1, rules §5 | Case 1 full (facts, negatives, checklist) | Text chat loop end-to-end, latency logging | **M1: text chat with patient 1** |
| H8–16 | Persona sampler + distributions, 2 personas/case | Case 2, grader v1 + test transcripts | Voice in/out streaming, Realtime benchmark | **M2: voice convo + score screen** |
| H16–24 | Eval harness: leak/consistency/hallucination | Grader calibration, feedback text | Barge-in, diagnosis/order UI, debug panel | **M3: feature freeze candidate** |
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

- [x] Cascaded vs Realtime voice pipeline → **Realtime speech-to-speech** (OpenAI Realtime API)
- [x] STT / TTS providers → built into Realtime; one voice per persona. Student transcript comes from Realtime's input transcription (grader reads it — check accuracy)
- [x] Patient LLM model → **`gpt-realtime-2.1`** for the demo, **`gpt-realtime-2.1-mini`** for dev + eval harness runs (≈$0.05 vs ≈$0.015 per conversation-minute, Nov 2026). Fallback if budget is tight: Gemini 3.8 Live (~$0.012/min, free tier, but ~10 min connections need session resumption). Grader model still open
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
