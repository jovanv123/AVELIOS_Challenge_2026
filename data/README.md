# data/

Everything the app reads at runtime that is not code: clinical cases, persona sampling tables and
configuration. Locations are defined once in [`src/vip/paths.py`](../src/vip/paths.py).

```
data/
├── cases/
│   ├── case.schema.json        JSON Schema every case set must follow (checked by tests/data)
│   ├── simple_cases.json       10 simulated common cases (templates)
│   ├── primock_cases.json      57 cases rebuilt from real PriMock57 consultations
│   └── handwritten/            full hand-written cases in the original plan format
├── sources/
│   └── primock57/              the real doctor–patient conversations behind primock_cases.json
├── distributions/              persona sampling tables (archetypes, demographics, epidemiology, pools)
├── config/                     voices, exam/test costs, model pricing, showcase script + demo statistics
└── personas/                   saved personas (generated, gitignored)
```

| File | What | Cases |
|---|---|---|
| `cases/case.schema.json` | The case format (JSON Schema). Every `*_cases.json` must follow it — `pytest tests/data` checks. | — |
| `cases/simple_cases.json` | Simulated common cases (templates: age range, sex may allow both). | 10 |
| `cases/primock_cases.json` | Real primary-care cases from PriMock57 (one real person each: `age_range [41, 41]`, one sex). | 57 |
| `cases/handwritten/*.json` | Full hand-written cases with `patient_view` / `examiner_view` split. | 1 |
| `sources/primock57/conversations/` | The real doctor–patient conversations behind `primock_cases.json` — gold standard for how patients talk. | 57 |

## Case format in one minute

```jsonc
{
  "case_id": "primock_day1_consultation01",   // simulated: short name (stable_angina); others: <dataset>_<name>
  "age_range": [41, 41],                      // real person: min == max; template: [55, 68]
  "sex": ["M"],                               // real person: one; template may allow ["M","F"]
  "patient": {                                // ONLY this goes to the patient model
    "chief_complaint": "...",
    "hpi": { "onset", "character", "location", "radiation", "duration", "frequency", "severity",
             "triggers": [], "relief": [], "associated": [] },
    "negatives": [],                          // things the patient denies
    "pmh": [], "medications": [], "allergies": [], "family_history": [],
    "social": { "smoking", "alcohol", "drugs", "occupation", "living", "diet",
                "activity", "sexual_history", "travel", "other": [] }
  },
  "exam": { "vitals": {}, "findings": [] },   // examiner only
  "tests": {},                                // examiner only
  "diagnosis": "...",                         // examiner only
  "notes": "..."                              // examiner only, optional
}
```

**Rules**
1. Missing or empty field = not known → patient answers "no / not that I've noticed".
2. Anything in `negatives` = a clear "no".
3. `exam`, `tests`, `diagnosis`, `notes` never reach the patient model.
4. Fields are only ever added, never renamed.
5. New dataset → convert into this format, new `cases/<name>_cases.json`, run `pytest tests/data`.
6. **Every case has full vitals (`temp_c`, `hr`, `bp`, `rr`, `spo2`), exam findings and tests.**
   Exam or test not listed → the examiner answers **"normal / unremarkable"**, never invents an abnormal result.
7. `simulated` lists values we invented (PriMock57 were video consults, so most exam/test data is simulated,
   chosen to fit the diagnosis). `simple_cases.json` is fully simulated.

## How the case data was built

- **Simulated cases** (`simple_cases.json`) were written first as templates for the persona engine.
- **PriMock57** ([babylonhealth/primock57](https://github.com/babylonhealth/primock57), CC BY 4.0) was
  chosen after reviewing several public datasets: ACI-Bench and MTS-Dialog were also usable;
  MedDialog/iCliniq (copyright), NoteChat (AI-generated) and MIMIC (credentialed access) were ruled out.
- PriMock57 ships no case cards, so each case was rebuilt from the transcript and the doctor's note, then
  **hand-reviewed** against the transcript: invented facts removed, missing ones added, ages fixed.
- The consultations were video calls, so exam findings and test results were simulated to fit the
  diagnosis and marked in each case's `simulated` field. Every case has one concrete final diagnosis that
  matches its tests (the doctor's original impression is kept in `simulated.diagnosis`).
