# Status — Nikola (data & scoring)

## Setup
- Kickoff decisions in `CLAUDE.md` (on `main`): Realtime voice · OpenAI `gpt-realtime-2.1` demo / `-mini` dev · score post-session only · backup video deferred.
- OpenAI key works, in `.env` (git-ignored). **Not for data work** — reserved for the app and its tests.
- Python env: conda `samuraji` (3.12). Check data: `pytest eval/`.

## Log
- Angina case in plan format → too detailed too early. Deleted.
- AgentClinic (MIT) → rare exam diseases. Rejected.
- 10 simulated common cases → `data/simple_cases.json` (Jovan built on this format).
- Dataset search: PriMock57 ✅ · ACI-Bench ✅ · MTS-Dialog ✅ · Fareez ❓ (no download found) · MedDialog/iCliniq ❌ copyright · NoteChat ❌ AI-generated · MIMIC ❌ credentialing.
- PriMock57: downloaded all incl. 1.9 GB audio (`../external/primock57`). No case cards → cases rebuilt from transcripts + doctor notes.
- First extraction used the team key → mistake, rule set. Every case then hand-reviewed: lots of invented facts removed, missing ones added, ages fixed.
- One schema for all datasets → `data/case_schema.json` (+ `data/README.md`). Both files converted, tests pass.
- PriMock57 exam/tests empty (video consults) → filled with simulated vitals, findings, tests for all 57; marked in `simulated`. Rule: unlisted exam/test = normal.
- Every case now has one concrete final diagnosis matching its tests (vague doctor impressions replaced, originals kept in `simulated.diagnosis`). Checked by `pytest eval/`.

## Data now
- `data/simple_cases.json` — 10 simulated (templates).
- `data/primock_cases.json` — 57 real (exam + tests mostly simulated — video consults; see `simulated` per case).
- `data/primock57/conversations/` — 57 real conversations = gold standard for personas.

## Parked
- Scoring. Medical record view for the student.

## Next
- Send cases to Jovan one file at a time.
