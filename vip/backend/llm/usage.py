"""Token usage: read it off Realtime responses and keep a log in logs/usage.jsonl."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from vip.backend.paths import LOGS_DIR

from .config import model_name

USAGE_LOG = LOGS_DIR / "usage.jsonl"
TOKEN_KEYS = ("input", "cached", "output", "total")
_lock = threading.Lock()


def usage_dict(usage: Any) -> dict[str, int]:
    """Token counts from a Realtime response.done event."""
    if usage is None:
        return dict.fromkeys(TOKEN_KEYS, 0)
    details = getattr(usage, "input_token_details", None)
    return {
        "input": usage.input_tokens or 0,
        "cached": (getattr(details, "cached_tokens", 0) or 0) if details else 0,
        "output": usage.output_tokens or 0,
        "total": usage.total_tokens or 0,
    }


def record_usage(kind: str, usage: dict[str, int]) -> None:
    """Append one call (kind = chat / story / student) to the log."""
    row = {"ts": time.time(), "kind": kind, "model": model_name(), **usage}
    with _lock:
        USAGE_LOG.parent.mkdir(exist_ok=True)
        with USAGE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")


def usage_totals() -> dict[str, int]:
    """Sum of every logged call (all runs of the lab and student apps on this machine)."""
    totals = {"calls": 0, **dict.fromkeys(TOKEN_KEYS, 0)}
    with _lock:
        lines = USAGE_LOG.read_text(encoding="utf-8").splitlines() if USAGE_LOG.exists() else []
    for line in filter(str.strip, lines):
        row = json.loads(line)
        totals["calls"] += 1
        for k in TOKEN_KEYS:
            totals[k] += row.get(k, 0)
    return totals
