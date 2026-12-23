"""No test may call a real AI provider or read the real keys."""

import pytest

from triage import llm, settings


@pytest.fixture(autouse=True)
def no_network_and_no_keys(monkeypatch, tmp_path_factory):
    def refuse(*_):
        raise AssertionError("a test tried to call a real AI provider")
    monkeypatch.setattr(llm, "_client", refuse)
    monkeypatch.setattr(settings, "KEYS", tmp_path_factory.mktemp("keys") / ".env")
    for name in ("OLLAMA_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
