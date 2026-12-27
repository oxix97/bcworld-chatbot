"""임베딩을 켜는 조건입니다. 글 작성과 제공자를 따로 고릅니다(#234)."""

import pytest
from pydantic import ValidationError

from review_chatbot.rag.config import EmbeddingSettings

ON = {
    "AI_LIVE": "true",
    "EMBEDDING_PROVIDER": "openai",
    "OPENAI_API_KEY": "test-only",
}


@pytest.mark.parametrize("left_out", [None, *ON])
def test_all_three_settings_are_needed(monkeypatch, left_out):
    for name, value in ON.items():
        if name != left_out:
            monkeypatch.setenv(name, value)
    assert EmbeddingSettings.load().ready is (left_out is None)


def test_writing_provider_does_not_turn_on_embedding(monkeypatch):
    monkeypatch.setenv("AI_LIVE", "true")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    assert not EmbeddingSettings.load().ready


def test_model_and_limit(monkeypatch):
    for name, value in ON.items():
        monkeypatch.setenv(name, value)
    assert EmbeddingSettings.load().model == "text-embedding-3-large"
    assert EmbeddingSettings.load().daily_limit == 500
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("AI_DAILY_LIMIT", "7")
    settings = EmbeddingSettings.load()
    assert (settings.model, settings.daily_limit) == ("text-embedding-3-small", 7)


@pytest.mark.parametrize(
    "changed",
    [
        {"EMBEDDING_PROVIDER": "test-Secret"},
        {"EMBEDDING_MODEL": "test-Secret"},
        {"OPENAI_API_KEY": "test-Secret 한글"},
        {"AI_LIVE": "test-Secret"},
    ],
)
def test_wrong_value_is_refused_without_showing_it(monkeypatch, changed):
    for name, value in {**ON, **changed}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError) as caught:
        EmbeddingSettings.load()
    assert "Secret" not in str(caught.value)


def test_key_is_never_shown():
    settings = EmbeddingSettings(live=True, provider="openai", key="test-only")
    assert settings.ready and "test-only" not in f"{settings!r} {settings.model_dump_json()}"
