# PriMock57 (derived data)

Source: [babylonhealth/primock57](https://github.com/babylonhealth/primock57) — 57 mock primary-care consultations
(clinicians + actors using case cards). Licence: **CC BY 4.0**. Cite:
Papadopoulos Korfiatis et al., *PriMock57: A Dataset Of Primary Care Mock Consultations*, ACL 2022.

- `conversations/<id>.json` — doctor + patient transcripts merged into turns, with timestamps and the doctor's note.
  Built by `scripts/data/primock_conversations.py <path-to-primock57-clone>`.
- The matching case is `primock_<id>` in `../../cases/primock_cases.json`.
- Audio (1.9 GB) is not in this repo: clone the source repo with git-lfs; `audio` paths in the conversation files are relative to it.

How the cases were made: first-pass extraction, then every case hand-reviewed against its transcript.

Known source issues:
- `presenting_complaint` is the text typed at booking and often doesn't match the consultation — ignore it.
- `day5_consultation09`'s doctor_note has consultation 10's note appended; only the first part applies.
