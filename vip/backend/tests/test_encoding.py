import os
from pathlib import Path

import pytest

from vip.backend import game
from vip.backend.cases import load_cases
from vip.backend.cases.actions import costs
from vip.backend.llm import config, usage
from vip.backend.patient import distributions
from vip.backend.patient.sampler import load_persona, save_persona


@pytest.fixture
def windows_text_defaults(monkeypatch):
    """Simulate a Windows code page when file operations omit an encoding."""
    read_text = Path.read_text
    write_text = Path.write_text
    open_file = Path.open

    def read(self, encoding=None, errors=None):
        return read_text(self, encoding=encoding or "cp1252", errors=errors)

    def write(self, data, encoding=None, errors=None, newline=None):
        return write_text(self, data, encoding=encoding or "cp1252", errors=errors, newline=newline)

    def open_path(self, mode="r", buffering=-1, encoding=None, errors=None, newline=None):
        if "b" not in mode and encoding is None:
            encoding = "cp1252"
        return open_file(self, mode, buffering, encoding, errors, newline)

    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(Path, "write_text", write)
    monkeypatch.setattr(Path, "open", open_path)


def test_game_loads_utf8_data_with_windows_defaults(windows_text_defaults):
    distributions.load_distributions.cache_clear()
    costs.cache_clear()
    try:
        cases = load_cases()
        assert "\u2248" in cases["stable_angina_01"]["examiner_view"]["author_notes"]
        dists = distributions.load_distributions()
        assert "G\u00fcnter" in dists["first_names"]["M"]
        session = game.start("stable_angina", seed=42)
        assert session.case_id == "stable_angina"
        assert session.actions
    finally:
        distributions.load_distributions.cache_clear()
        costs.cache_clear()


def test_utf8_persona_config_and_env_with_windows_defaults(windows_text_defaults, tmp_path, monkeypatch):
    persona = {"persona_id": "encoding", "name": "J\u00fcrgen \u6771"}
    path = save_persona(persona, tmp_path)
    assert load_persona(path) == persona
    assert "\u6771" in path.read_text(encoding="utf-8")

    (tmp_path / "example.yaml").write_text("name: caf\u00e9\n", encoding="utf-8")
    monkeypatch.setattr(distributions, "CONFIG_DIR", tmp_path)
    distributions.load_config.cache_clear()
    try:
        assert distributions.load_config("example") == {"name": "caf\u00e9"}
    finally:
        distributions.load_config.cache_clear()

    env_file = tmp_path / ".env"
    env_file.write_text("VIP_ENCODING_TEST=caf\u00e9\n", encoding="utf-8")
    monkeypatch.delenv("VIP_ENCODING_TEST", raising=False)
    config.load_env(env_file)
    assert os.environ["VIP_ENCODING_TEST"] == "caf\u00e9"


def test_usage_log_with_windows_defaults(windows_text_defaults, tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "USAGE_LOG", tmp_path / "usage.jsonl")
    usage.record_usage("chat", {"input": 1, "cached": 0, "output": 2, "total": 3})
    assert usage.usage_totals() == {"calls": 1, "input": 1, "cached": 0, "output": 2, "total": 3}
