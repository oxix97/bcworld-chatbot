"""Keep regression runs offline even when the developer has enabled Gemini."""

import pytest

from review_chatbot import api
from review_chatbot.ai.config import Settings


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(api, "settings", Settings())
    api.sessions.clear()
