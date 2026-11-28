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

## Dataset 2 — gold-standard conversations (checked)
- ✅ PriMock57 — CC BY 4.0, 57 primary-care mock consults (actors), audio + transcripts + notes. Best fit.
- ✅ ACI-Bench — CC BY 4.0, ~200 role-played visits, text.
- ✅ MTS-Dialog — CC BY 4.0, 1.7k short dialogue snippets, text.
- ❓ Fareez 2022 (OSCE respiratory, audio) — paper CC BY, data download not found yet.
- ❌ MedDialog — copyright belongs to source sites, would need scraping.
- ❌ NoteChat — LLM-generated, useless as gold standard.
- ❌ MIMIC — credentialing, no conversations. ❌ YouTube OSCE videos — copyright.

## PriMock57 — done
- Downloaded all (incl. 1.9 GB audio, separate doctor/patient tracks) to `../external/primock57`.
- Case cards not published → rebuilt cases from transcript + doctor's note.
- `data/primock57/conversations/` — 57 merged conversations (~9 min each, timestamped). Gold standard.
- `data/primock57/primock_cases.json` — 57 cases in simple_cases format, extracted by `gpt-5.4-mini`, with evidence turns.
- Gotcha: source `presenting_complaint` field is wrong for many → ignored.
- Many cases repeat with different actors (e.g. gastroenteritis ×6) → same disease, different people.

- All 57 cases hand-reviewed vs transcripts (no API): ~130 invented/note-only facts removed, ~90 misplaced items moved, ~150 missing facts added, ages fixed (~22), evidence turns fixed everywhere.
- Rule: team OpenAI key is NOT for data work.

## Next
- Hand to Jovan: `data/primock57/primock_cases.json` (cases) + `conversations/` (gold standard).
