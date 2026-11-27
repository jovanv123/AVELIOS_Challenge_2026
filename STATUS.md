# Status — Nikola (data & scoring)

## Done
- Plan lives in `CLAUDE.md`. Kickoff decisions recorded there (pushed to `main`): Realtime voice · OpenAI `gpt-realtime-2.1` demo / `-mini` dev · score post-session only · backup video deferred.
- OpenAI key works (Realtime access confirmed). Stored in `.env`, git-ignored (`.gitignore` on `main`).
- Python env: conda `samuraji` (3.12) — `conda activate samuraji`.
- Branch `nikola/cases-grading`: draft angina case (`data/cases/stable_angina_01.json`) + case-file test. Sketch only, not final data.

## Parked
- Grading / scoring system — after data is solid.
- Medical record view for the student — idea accepted, later.

## Data plan
- **Dataset 1 — structured cases** → input for building patients/personas.
- **Dataset 2 — real doctor–patient conversations** → gold standard to check personas sound real.
- Each case has 3 layers: patient knowledge · medical record (later) · examiner (exam findings, tests, diagnosis).

## Dataset 1 — AgentClinic (tried)
- MIT licence → OK to use. Downloaded to `../external/AgentClinic` (outside repo).
- 107 cases (215 extended). Layout matches ours: patient / exam / tests / diagnosis.
- Problems: USMLE-style rare diseases (1 per disease), almost no common GP cases (no angina, no MI), patient text short and in medical language, no disclosure levels, no personality.
- Skip the NEJM files (journal content, copyright unclear).

## Starter data (for Jovan, temporary)
- AgentClinic rejected for now (rare diseases).
- `data/simple_cases.json`: 10 simulated common cases as simple medical-record JSON — angina, pneumonia, GERD, migraine, cystitis, new T2DM, asthma, appendicitis, iron-deficiency anaemia, low back pain.
- Layers: `patient` → patient model · `exam` / `tests` / `diagnosis` → examiner only.

## Next
- Find quality data for Dataset 1 (common presentations).
- Dataset 2: check MTS-Dialog, ACI-Bench (licence + fit).
