"""화면이 서버가 알려 준 제공자 이름을 보여 주는지 소스로 확인합니다(#228)."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from review_chatbot import api

WEB = Path(__file__).resolve().parents[2] / "web" / "src"
MAIN = (WEB / "main.tsx").read_text(encoding="utf-8")
API = (WEB / "api.ts").read_text(encoding="utf-8")


def test_api_returns_mock_name():
    data = TestClient(api.app).get("/api/review").json()
    assert data["provider_name"] == "Mock"


def test_web_does_not_fix_provider_name():
    assert "gemini" not in (MAIN + API).lower()


def test_web_shows_name_from_server():
    source = re.sub(r"\s+", " ", MAIN)
    assert (
        "{data.provider_name || data.provider}에 전송됩니다. 가상 사례만 입력하세요."
        in source
    )
    assert source.count('data.provider !== "mock" && (') == 2


def test_web_accepts_missing_provider_name():
    assert "provider: string;" in API
    assert "provider_name?: string;" in API
