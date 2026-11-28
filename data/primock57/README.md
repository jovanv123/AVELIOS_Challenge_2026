# PriMock57 (derived data)

Source: [babylonhealth/primock57](https://github.com/babylonhealth/primock57) — 57 mock primary-care consultations
(clinicians + actors using case cards). Licence: **CC BY 4.0**. Cite:
Papadopoulos Korfiatis et al., *PriMock57: A Dataset Of Primary Care Mock Consultations*, ACL 2022.

- `conversations/` — doctor + patient transcripts merged into turns, with timestamps and the doctor's note.
  Built by `data_pipeline/primock_conversations.py`. Gold standard for how real patients talk.
- `cases/`, `primock_cases.json` — each consultation turned into our `simple_cases.json` format (+ `evidence` turn numbers).
  Built by `data_pipeline/primock_extract_cases.py` (LLM extraction — spot-check before trusting).
- Audio (1.9 GB) is NOT in this repo: clone the source repo with git-lfs; paths in `conversations/*.json` are relative to it.

Note: the original `presenting_complaint` field is the text typed at booking and often does not match the consultation.
Use the doctor's note / transcript instead.
