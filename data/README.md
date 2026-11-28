# data/

| File | What | Cases |
|---|---|---|
| `case_schema.json` | The case format (JSON Schema). Every `*_cases.json` must follow it — `pytest eval/` checks. | — |
| `simple_cases.json` | Simulated common cases (templates: age range, sex may allow both). | 10 |
| `primock_cases.json` | Real primary-care cases from PriMock57 (one real person each: `age_range [41, 41]`, one sex). | 57 |
| `primock57/conversations/` | The real doctor–patient conversations behind `primock_cases.json` — gold standard for how patients talk. | 57 |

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
5. New dataset → convert into this format, new `<name>_cases.json`, run `pytest eval/`.
6. **Every case has full vitals (`temp_c`, `hr`, `bp`, `rr`, `spo2`), exam findings and tests.**
   Exam or test not listed → the examiner answers **"normal / unremarkable"**, never invents an abnormal result.
7. `simulated` lists values we invented (PriMock57 were video consults, so most exam/test data is simulated,
   chosen to fit the diagnosis). `simple_cases.json` is fully simulated.
