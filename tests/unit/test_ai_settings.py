"""제공자와 무관한 AI 설정 이름을 확인합니다. 개발자의 .env는 읽지 않습니다(#228)."""

from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from review_chatbot.ai.config import Settings
from review_chatbot.ai.providers import PROVIDERS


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
    "name,key,model",
    [
        ("gemini", "fake-gemini-key", "gemini-3.6-flash"),
        ("openai", "fake-openai-key", "gpt-6.1-terra"),
        ("other", "fake-other-key", "other-model"),
    ],
)
def test_selected_provider_decides_key_and_model(monkeypatch, name, key, model):
    other = SimpleNamespace(
        name="other", key_env="OTHER_API_KEY", default_model="other-model"
    )
    monkeypatch.setitem(PROVIDERS, "other", other)
    settings = load(
        monkeypatch,
        AI_PROVIDER=name,
        GEMINI_API_KEY="fake-gemini-key",
        OPENAI_API_KEY="fake-openai-key",
        OTHER_API_KEY="fake-other-key",
    )
    assert settings.key.get_secret_value() == key
    assert settings.model == model


@pytest.mark.parametrize(
    "kwargs",
    [
        {"provider": "unknown"},
        {"provider": "Gemini"},
        {"model": "a/b"},
        {"fallback": "a b"},
    ],
)
def test_invalid_values_are_rejected(kwargs):
    with pytest.raises(ValidationError):
        Settings(**kwargs)


@pytest.mark.parametrize("live", ["true", ""])
@pytest.mark.parametrize("provider", ["gemini", ""])
@pytest.mark.parametrize("key", ["test-only", ""])
def test_live_needs_all_three(monkeypatch, live, provider, key):
    settings = load(
        monkeypatch, AI_LIVE=live, AI_PROVIDER=provider, GEMINI_API_KEY=key
    )
    assert settings.live_ready is bool(live and provider and key)


def test_missing_names_only(monkeypatch):
    assert load(monkeypatch, AI_LIVE="true").missing == ["AI_PROVIDER"]
    assert load(monkeypatch, AI_PROVIDER="gemini").missing == ["GEMINI_API_KEY"]
    assert load(monkeypatch, GEMINI_API_KEY="test-only").missing == []
    assert load(monkeypatch, AI_PROVIDER="openai").missing == ["OPENAI_API_KEY"]


def test_limits_and_total_time_defaults(monkeypatch):
    settings = Settings()
    assert (settings.timeout, settings.session_limit, settings.daily_limit) == (
        20,
        40,
        500,
    )
    settings = load(
        monkeypatch,
        AI_TIMEOUT_SECONDS="5",
        AI_SESSION_LIMIT="3",
        AI_DAILY_LIMIT="7",
    )
    assert (settings.timeout, settings.session_limit, settings.daily_limit) == (5, 3, 7)


@pytest.mark.parametrize("name", ["AI_SESSION_LIMIT", "AI_DAILY_LIMIT"])
def test_zero_limit_is_rejected(monkeypatch, name):
    with pytest.raises(ValidationError):
        load(monkeypatch, **{name: "0"})


def test_blank_values_use_defaults(monkeypatch):
    settings = load(
        monkeypatch,
        AI_LIVE="   ",
        AI_PROVIDER="gemini",
        AI_TIMEOUT_SECONDS="   ",
        GEMINI_API_KEY="   ",
    )
    assert settings.timeout == 20
    assert not settings.key.get_secret_value()
    assert settings.live_ready is False


@pytest.mark.parametrize(
    "name",
    [
        "AI_MODEL",
        "AI_FALLBACK_MODEL",
        "AI_PROVIDER",
        "AI_LIVE",
        "AI_THINKING_LEVEL",
        "AI_TIMEOUT_SECONDS",
    ],
)
def test_misplaced_key_is_rejected_without_showing_it(monkeypatch, name):
    with pytest.raises(ValidationError) as error:
        load(monkeypatch, **{name: "AIzaFakeKeyFakeKey0123"})
    assert "AIzaFakeKeyFakeKey0123" not in str(error.value)


@pytest.mark.parametrize("extra", ["\u200b", " ", "\n", "\r\n", "\t", "가"])
def test_key_with_uncopyable_character_is_rejected(monkeypatch, extra):
    with pytest.raises(ValidationError, match="API 키") as error:
        load(
            monkeypatch,
            AI_PROVIDER="gemini",
            GEMINI_API_KEY=f"AIzaFake{extra}Key0123",
        )
    assert "AIzaFake" not in str(error.value) and "Key0123" not in str(error.value)


def test_environment_wins_over_file(monkeypatch):
    monkeypatch.setattr(
        "review_chatbot.ai.config.dotenv_values",
        lambda *a, **k: {"AI_MODEL": "from-file"},
    )
    assert Settings.load().model == "from-file"
    assert load(monkeypatch, AI_MODEL="from-env").model == "from-env"


def test_offline_guard_is_active():
    with pytest.raises(pytest.fail.Exception, match="외부로 요청"):
        httpx.HTTPTransport().handle_request(
            httpx.Request("GET", "https://example.invalid")
        )
