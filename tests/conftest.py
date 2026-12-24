"""Keep regression runs offline even when the developer has enabled external AI."""

import os
from datetime import date

import httpx
import pytest

from review_chatbot import api
from review_chatbot.ai import llm
from review_chatbot.ai.config import Settings
from review_chatbot.ai.providers import PROVIDERS

RAG_NAMES = ("RAG_ENABLED", "RAG_DATABASE_URL")


def refuse_request(*args, **kwargs):
    pytest.fail("테스트가 외부로 요청하려 했습니다.")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.config.dotenv_values", lambda *a, **k: {})
    monkeypatch.setattr("review_chatbot.rag.config.dotenv_values", lambda *a, **k: {})
    keys = {provider.key_env for provider in PROVIDERS.values()}
    for name in list(os.environ):
        if name.startswith("AI_") or name in keys or name in RAG_NAMES:
            monkeypatch.delenv(name)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse_request)
    monkeypatch.setattr(api, "settings", Settings())
    api.sessions.clear()
    llm.daily.update(day=date.min, sent=0)
