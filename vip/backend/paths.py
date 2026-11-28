"""Every on-disk location the backend uses, in one place."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (vip/backend/paths.py)
DATA_DIR = ROOT / "data"
CASES_DIR = DATA_DIR / "cases"                 # full hand-written cases (Nikola)
CASE_SETS_GLOB = "*_cases.json"                # every case set in data/: simple_cases, primock_cases, ...
DIST_DIR = DATA_DIR / "distributions"          # persona sampling tables
CONFIG_DIR = DATA_DIR / "config"               # exam costs, voices, pricing
PERSONA_DIR = DATA_DIR / "personas"            # saved personas (gitignored)
LOGS_DIR = ROOT / "logs"                       # token usage log (gitignored)
DAILY_GAMES_FILE = LOGS_DIR / "daily_games.json"
SHOWCASE_STATISTICS_FILE = CONFIG_DIR / "showcase_statistics.json"
PRACTICE_GAMES_FILE = LOGS_DIR / "practice_games.json"  # practice and showcase runs, apart from the daily game
ENV_FILE = ROOT / ".env"                       # API keys (gitignored)
