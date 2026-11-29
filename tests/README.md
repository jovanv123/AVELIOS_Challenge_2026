# tests/

```bash
.venv/bin/python -m pytest              # everything (321 tests, ~10 s, no network)
.venv/bin/python -m pytest tests/data   # just the case-data checks
```

| Folder | Covers |
|---|---|
| `api/` | HTTP endpoints end-to-end with mocked OpenAI/ElevenLabs (`fakes.py`): voice and text turns, game flow, feedback, afterthoughts |
| `patient/` | persona sampling, prompt building, mood state, voices, no diagnosis leaks |
| `cases/` | case loading and conversion, exam/test actions, UTF-8 handling |
| `game/` | daily results store, streaks and statistics |
| `tools/` | the student preview server |
| `data/` | every case set against `data/cases/case.schema.json`, plus completeness rules |

No test calls a paid API. If something on your machine sets `PYTHONPATH` (e.g. ROS), run
`env -u PYTHONPATH .venv/bin/python -m pytest`.
