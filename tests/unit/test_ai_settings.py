"""제공자와 무관한 AI 설정 이름을 확인합니다. 개발자의 .env는 읽지 않습니다(#228)."""

import os

import pytest
from pydantic import ValidationError

from review_chatbot.ai.config import Settings


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.config.dotenv_values", lambda *a, **k: {})
    for name in list(os.environ):
        if name.startswith(("AI_", "GEMINI_")):
            monkeypatch.delenv(name)


def load(monkeypatch, **env):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings.load()


def test_new_names_are_loaded(monkeypatch):
    settings = load(
        monkeypatch,
        AI_PROVIDER="gemini",
        GEMINI_API_KEY="test-only",
        AI_MODEL="gemini-a",
        AI_FALLBACK_MODEL="gemini-b",
        AI_THINKING_LEVEL="low",
    )
    assert settings.provider == "gemini"
    assert settings.key.get_secret_value() == "test-only"
    assert (settings.model, settings.fallback) == ("gemini-a", "gemini-b")
    assert settings.level == "low"
    assert "test-only" not in repr(settings)


def test_blank_model_uses_provider_default():
    assert Settings(provider="gemini").model == "gemini-3.6-flash"
    assert Settings().model == ""


def test_old_names_are_ignored(monkeypatch):
    settings = load(
        monkeypatch,
        AI_PROVIDER="gemini",
        GEMINI_MODEL="gemini-old",
        GEMINI_THINKING_LEVEL="low",
    )
    assert (settings.model, settings.level) == ("gemini-3.6-flash", "medium")


def test_key_of_unselected_provider_is_not_read(monkeypatch):
    settings = load(monkeypatch, GEMINI_API_KEY="test-only")
    assert settings.provider == "mock"
    assert not settings.key.get_secret_value()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"provider": "gpt"},
        {"provider": "Gemini"},
        {"model": "a/b"},
        {"fallback": "a b"},
    ],
)
def test_invalid_values_are_rejected(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)
