"""Loaders for the YAML tables the persona engine samples from."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from vip.backend.paths import CONFIG_DIR, DIST_DIR


@lru_cache(maxsize=None)
def load_distributions(dist_dir: Path = DIST_DIR) -> dict[str, Any]:
    """All of data/distributions/*.yaml merged into one dict (archetypes, pools, epidemiology...)."""
    merged: dict[str, Any] = {}
    for path in sorted(dist_dir.glob("*.yaml")):
        merged.update(yaml.safe_load(path.read_text(encoding="utf-8")))
    return merged


@lru_cache(maxsize=None)
def load_config(name: str) -> dict[str, Any]:
    """One file from data/config/, e.g. load_config("voices")."""
    return yaml.safe_load((CONFIG_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
