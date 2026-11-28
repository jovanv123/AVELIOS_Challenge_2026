# PriMock57 (derived data)

Source: [babylonhealth/primock57](https://github.com/babylonhealth/primock57) — 57 mock primary-care consultations
(clinicians + actors using case cards). Licence: **CC BY 4.0**. Cite:
Papadopoulos Korfiatis et al., *PriMock57: A Dataset Of Primary Care Mock Consultations*, ACL 2022.

- `conversations/` — doctor + patient transcripts merged into turns, with timestamps and the doctor's note.
  Built by `data_pipeline/primock_conversations.py`. Gold standard for how real patients talk.
- `cases/`, `primock_cases.json` — each consultation turned into our `simple_cases.json` format (+ `evidence` turn numbers).
  Built by `data_pipeline/primock_extract_cases.py` (LLM extraction — spot-check before trusting).
  ⚠️ Already done — do NOT re-run it: it spends the team's capped OpenAI key, which is reserved for the app and its tests.
- Audio (1.9 GB) is NOT in this repo: clone the source repo with git-lfs; paths in `conversations/*.json` are relative to it.

Note: the original `presenting_complaint` field is the text typed at booking and often does not match the consultation.
Use the doctor's note / transcript instead.

Review: every case was hand-checked against its transcript (no API) — removed invented/note-only facts, moved
misplaced denials, added missing facts, fixed ages from DOB and all evidence turns. See `source.review_notes` per case.
Known source issue: `day5_consultation09` doctor_note has the note of consultation 10 appended; only the first part applies.
