"""Every on-disk location the backend uses, in one place."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (vip/backend/paths.py)
DATA_DIR = ROOT / "data"
CASES_DIR = DATA_DIR / "cases"                 # full hand-written cases (Nikola)
SIMPLE_CASES_FILE = DATA_DIR / "simple_cases.json"  # simple medical-record cases (Nikola)
DIST_DIR = DATA_DIR / "distributions"          # persona sampling tables
CONFIG_DIR = DATA_DIR / "config"               # exam costs, voices, pricing
PERSONA_DIR = DATA_DIR / "personas"            # saved personas (gitignored)
LOGS_DIR = ROOT / "logs"                       # token usage log (gitignored)
ENV_FILE = ROOT / ".env"                       # API keys (gitignored)
