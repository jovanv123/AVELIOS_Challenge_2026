"""API keys and model choice, read from the environment / the gitignored .env file."""

from __future__ import annotations

import os
from pathlib import Path

from vip.backend.paths import ENV_FILE

DEFAULT_MODEL = "gpt-realtime-2.1"


def load_env(path: Path = ENV_FILE) -> None:
    """Minimal .env loader (KEY=value lines); real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.removeprefix("export ").strip(), value.strip().strip("\"'"))


def model_name() -> str:
    """OPENAI_REALTIME_MODEL from .env (gpt-realtime-2.1-mini for dev), else the demo model."""
    return os.environ.get("OPENAI_REALTIME_MODEL", DEFAULT_MODEL)
