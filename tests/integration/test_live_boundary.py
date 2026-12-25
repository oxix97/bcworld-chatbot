"""세 조건이 모두 맞을 때만 실제 전송기를 쓰는지, 실패해도 내용을 지키는지 확인합니다(#229).

실제 전송기의 handle_request를 가짜 함수로 바꾸므로 외부 요청은 없습니다."""

import os
import ssl
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import OpenAIFake
from pydantic import ValidationError

from review_chatbot import api
from review_chatbot.ai import llm
from review_chatbot.ai.config import EXTERNAL_MODEL_BLOCKED, ProviderError, Settings
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import Message
from review_chatbot.domain.models import P

SRC = Path(api.__file__).resolve().parent
URL = "/api/review"
LIVE = {"AI_LIVE": "true", "AI_PROVIDER": "openai", "OPENAI_API_KEY": "test-only"}
TEXT = "결산 때 제가 원인을 분석해서 누락을 발견했습니다."
ANALYSIS = {
    "situation": "결산",
    "task": "",
    "action": "원인을 분석했습니다.",
    "result": "누락을 발견했습니다.",
    "conflict": False,
    "multiple": False,
    "reject": False,
    "competencies": [],
    "title": "결산 오류 분석",
    "achievement": "누락을 발견했습니다.",
    "comment": "원인을 분석했습니다. 누락을 발견했습니다.",
    "feedback": "개인 행동이 명확합니다.",
}


def turn_on(monkeypatch, **extra):
    for name, value in {**LIVE, **extra}.items():
        monkeypatch.setenv(name, value)


def answer_with(monkeypatch, handler):
    """실제 전송기가 받은 요청을 handler로 넘기고 모아 둡니다."""
    sent = []

    def handle_request(self, request):
        sent.append(request)
        return handler(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return sent


def chat(client, text=TEXT):
    return client.post(URL, json={"key": P[0], "op": "chat", "text": text})


def chat_after_open(client):
    client.get(URL)
    return chat(client)


@pytest.mark.parametrize("left_out", [None, *LIVE])
def test_server_start_decides_client(monkeypatch, left_out):
    for name, value in LIVE.items():
        if name != left_out:
            monkeypatch.setenv(name, value)
    with TestClient(api.app) as client:
        provider = client.get(URL).json()["provider"]
    assert provider == ("mock" if left_out else "openai")


def test_import_alone_stays_mock():
    """conftest.py가 api.settings를 되돌리므로 별도 프로세스에서 확인합니다."""
    code = """
from review_chatbot.ai import config
config.dotenv_values = lambda *args, **kwargs: {}  # .env를 읽지 않게 먼저 막습니다.
from review_chatbot import api
print(api.settings.live_ready, config.Settings.load().live_ready)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, **LIVE},
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.split() == ["False", "True"]


def test_start_log_names_missing_setting_only(monkeypatch, caplog):
    caplog.set_level("INFO", logger="uvicorn.error")

    def start_log():
        caplog.clear()
        with TestClient(api.app):
            pass
        (record,) = [r for r in caplog.records if r.name == "uvicorn.error"]
        return record.levelname, record.getMessage()

    level, message = start_log()
    assert level == "INFO" and "Mock" in message

    monkeypatch.setenv("AI_LIVE", "true")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    level, message = start_log()
    assert level == "WARNING" and "OPENAI_API_KEY" in message and "Mock" in message

    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    level, message = start_log()
    assert level == "INFO"
    assert all(word in message for word in ("OpenAI", "gpt-6.1-terra", "medium"))
    assert "test-only" not in message


def test_misplaced_key_stops_server_without_showing_it(monkeypatch):
    turn_on(monkeypatch, AI_MODEL="AIzaFakeKeyFakeKey0123")
    with pytest.raises(ValidationError) as error, TestClient(api.app):
        pass
    assert "AIzaFakeKeyFakeKey0123" not in str(error.value)


def test_key_travels_only_in_header(monkeypatch, caplog):
    caplog.set_level("DEBUG")
    turn_on(monkeypatch)
    sent = answer_with(monkeypatch, lambda _: OpenAIFake().answer(ANALYSIS))
    with TestClient(api.app) as client:
        response = chat_after_open(client)
    assert response.status_code == 200
    (request,) = sent
    headers = dict(request.headers)
    assert headers.pop("authorization") == "Bearer test-only"
    assert request.url.host == "api.openai.com"
    for place in (
        str(headers),
        str(request.url),
        request.content.decode(),
        caplog.text,
        response.text,
    ):
        assert "test-only" not in place
    # 입력과 답변도 로그에 남기지 않습니다.
    assert TEXT not in caplog.text and ANALYSIS["title"] not in caplog.text


def offline(_):
    raise httpx.ConnectError("test")


FAILURES = {
    "깨진 JSON": (lambda _: httpx.Response(200, content=b"{"), {}, "기존 내용을 유지"),
    "글 없는 답변": (
        lambda _: httpx.Response(200, json={"status": "completed", "output": []}),
        {},
        "기존 내용을 유지",
    ),
    "잘린 답변": (lambda _: OpenAIFake().cut_off(), {}, "중단됐습니다"),
    "401": (lambda _: httpx.Response(401), {}, "연결할 수 없습니다"),
    "연결 실패": (offline, {}, "시간 초과"),
    "세션 한도": (None, {"AI_SESSION_LIMIT": "1"}, "이 리뷰에서 쓸 수 있는"),
    "하루 한도": (None, {"AI_DAILY_LIMIT": "1"}, "오늘 쓸 수 있는"),
}


@pytest.mark.parametrize("failure", FAILURES)
def test_failure_keeps_review_and_never_uses_mock(monkeypatch, failure):
    handler, extra, message = FAILURES[failure]
    turn_on(monkeypatch, **extra)
    monkeypatch.setattr(llm, "sleep", lambda _: None)
    monkeypatch.setattr(
        MockAIClient,
        "extract_evidence",
        lambda *a, **k: pytest.fail("Mock 결과로 바꾸면 안 됩니다."),
    )
    answer_with(monkeypatch, lambda _: OpenAIFake().answer(ANALYSIS))
    with TestClient(api.app) as client:
        assert chat_after_open(client).status_code == 200
        before = client.get(URL).json()["review"]
        assert before["entries"][P[0]]["body"]
        sent = answer_with(
            monkeypatch, handler or (lambda _: pytest.fail("보내면 안 됩니다."))
        )
        response = chat(client, "가상 전표의 대조 기준도 제가 정리했습니다.")
        assert response.status_code == 503
        assert message in response.json()["detail"]
        assert bool(sent) is bool(handler)
        assert client.get(URL).json()["review"] == before


def test_redirect_is_not_followed(monkeypatch):
    """따라가면 다른 주소로 키가 전달됩니다."""
    location = {"Location": "https://other.invalid/"}
    sent = answer_with(monkeypatch, lambda _: httpx.Response(307, headers=location))
    client = llm.create_client(Settings(live=True, provider="openai", key="test-only"))
    with pytest.raises(ProviderError):
        client.ask("test", {}, Message)
    assert len(sent) == 1


def test_health_reveals_nothing(monkeypatch):
    turn_on(monkeypatch)
    with TestClient(api.app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_one_place_creates_real_transport():
    places = [
        path.relative_to(SRC).as_posix()
        for path in SRC.rglob("*.py")
        for _ in range(path.read_text(encoding="utf-8").count("HTTPTransport("))
    ]
    assert places == ["ai/llm.py"]


@pytest.fixture
def fresh_certificates():
    """앞선 시험이 기억해 둔 인증서 묶음을 쓰지 않게 합니다."""
    llm.ssl_context.cache_clear()
    yield
    llm.ssl_context.cache_clear()


def test_transports_share_only_the_certificates(fresh_certificates, monkeypatch):
    """인증서 묶음을 요청마다 읽으면 겹친 요청이 서로 기다립니다(#235)."""
    made, given = [], []
    create, transport = httpx.create_ssl_context, httpx.HTTPTransport

    def record_context(*args, **kwargs):
        made.append(create(*args, **kwargs))
        return made[-1]

    def record_transport(**kwargs):
        given.append(kwargs)
        return transport(**kwargs)

    monkeypatch.setattr(httpx, "create_ssl_context", record_context)
    monkeypatch.setattr(httpx, "HTTPTransport", record_transport)
    first, second = llm.real_transport(True), llm.real_transport(True)
    assert first is not second
    (context,) = made
    assert [list(kwargs) for kwargs in given] == [["verify"]] * 2
    assert all(kwargs["verify"] is context for kwargs in given)
    assert context.verify_mode is ssl.CERT_REQUIRED and context.check_hostname


def test_off_does_not_read_certificates(fresh_certificates, monkeypatch):
    """Mock으로 쓰는 앱은 인증서 설정이 잘못돼도 켜져야 합니다."""
    monkeypatch.setattr(
        httpx, "create_ssl_context", lambda *a, **k: pytest.fail("인증서를 읽었습니다.")
    )
    with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
        llm.real_transport(False)


def test_live_client_requires_transport():
    ready = Settings(live=True, provider="openai", key="test-only")
    with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
        llm.LLMClient(ready, None)


def test_conditions_are_checked_again_before_sending():
    ready = Settings(live=True, provider="openai", key="test-only")
    client = llm.create_client(ready)
    client.config = Settings(provider="openai", key="test-only")
    with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
        client.ask("test", {}, Message)
    assert client.usage["attempts"] == 0


def test_only_selected_provider_gets_its_key(monkeypatch, caplog):
    """쓰지 않는 GEMINI_API_KEY가 남아 있어도 어디에도 나오지 않습니다(#249)."""
    caplog.set_level("DEBUG")
    turn_on(monkeypatch, GEMINI_API_KEY="test-gemini", OPENAI_API_KEY="test-openai")
    sent = answer_with(monkeypatch, lambda _: OpenAIFake().answer(ANALYSIS))
    with TestClient(api.app) as client:
        response = chat_after_open(client)
    assert response.status_code == 200
    assert response.json()["provider_name"] == "OpenAI"
    (request,) = sent
    headers = dict(request.headers)
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert headers.pop("authorization") == "Bearer test-openai"
    seen = " ".join(
        (str(headers), request.content.decode(), caplog.text, response.text)
    )
    assert "test-gemini" not in seen and "test-openai" not in seen
    assert TEXT not in caplog.text and ANALYSIS["title"] not in caplog.text


def test_removed_provider_stops_server_without_showing_key(monkeypatch):
    """Mock으로 몰래 바꾸지 않습니다(#249)."""
    turn_on(monkeypatch, AI_PROVIDER="gemini", GEMINI_API_KEY="test-gemini")
    with (
        pytest.raises(ValidationError, match="등록되지 않은") as error,
        TestClient(api.app),
    ):
        pass
    assert "test-gemini" not in str(error.value)
    assert "test-only" not in str(error.value)


def test_key_of_other_provider_does_not_turn_on(monkeypatch):
    monkeypatch.setenv("AI_LIVE", "true")
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    with TestClient(api.app) as client:
        assert client.get(URL).json()["provider"] == "mock"


def test_config(monkeypatch):
    assert llm.create_client(Settings()).__class__.__name__ == "MockAIClient"
    monkeypatch.setattr(api, "settings", Settings(provider="openai"))
    result = TestClient(api.app).get("/api/review")
    assert result.status_code == 200
    assert result.json()["provider"] == "mock"
    assert result.json()["model"] == "Mock AI"
    assert result.json()["level"] is None
