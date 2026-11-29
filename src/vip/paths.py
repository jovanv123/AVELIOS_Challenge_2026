"""Every on-disk location the app uses, in one place."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]     # repo root (src/vip/paths.py)
FRONTEND_DIR = ROOT / "frontend"               # static browser app served at /static
DATA_DIR = ROOT / "data"
CASES_DIR = DATA_DIR / "cases"
HANDWRITTEN_CASES_DIR = CASES_DIR / "handwritten"  # full hand-written cases (§4.1 format)
CASE_SETS_GLOB = "*_cases.json"                # case sets in data/cases/: simple_cases, primock_cases, ...
CASE_SCHEMA_FILE = CASES_DIR / "case.schema.json"
DIST_DIR = DATA_DIR / "distributions"          # persona sampling tables
CONFIG_DIR = DATA_DIR / "config"               # exam costs, voices, pricing, showcase script
PERSONA_DIR = DATA_DIR / "personas"            # saved personas (gitignored)
LOGS_DIR = ROOT / "logs"                       # runtime logs and local game results (gitignored)
DAILY_GAMES_FILE = LOGS_DIR / "daily_games.json"
PRACTICE_GAMES_FILE = LOGS_DIR / "practice_games.json"  # practice and showcase runs, apart from the daily game
SHOWCASE_STATISTICS_FILE = CONFIG_DIR / "showcase_statistics.json"
ENV_FILE = ROOT / ".env"                       # API keys (gitignored)
