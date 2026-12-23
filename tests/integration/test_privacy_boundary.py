import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import FAKES

from review_chatbot import api
from review_chatbot.ai.config import ProviderError, Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.providers import PROVIDERS
from review_chatbot.ai.schemas import Message

EXTERNAL_MODEL_BLOCKED = "합성 출처가 확인되지 않아 외부 모델 전송이 차단되었습니다."


def forbidden(*args, **kwargs):
    pytest.fail("외부 모델 클라이언트, 설정 또는 입력을 읽으면 안 됩니다.")


@pytest.fixture(params=FAKES, ids=lambda fake: fake.provider.name)
def provider(request, monkeypatch):
    provider = request.param.provider
    monkeypatch.setitem(PROVIDERS, provider.name, provider)
    return provider.name


def test_config_and_free_text_cannot_enable_external_model(provider, monkeypatch):
    monkeypatch.setattr(api, "settings", Settings(provider=provider, key="test-only"))
    monkeypatch.setattr(LLMClient, "__init__", forbidden)
    client = TestClient(api.app)
    path = "/api/review"
    initial = client.get(path)
    assert initial.status_code == 200
    assert initial.json()["provider"] == "mock"
    initial_id = initial.json()["review"]["id"]
    text = "가상 점검으로 제가 기준을 대조했습니다."
    for op, value in (("chat", text), ("feedback", ""), ("grade", "A")):
        response = client.post(path, json={"key": "성과 1", "op": op, "text": value})
        assert response.status_code == 200
        assert response.json()["provider"] == "mock"
        assert not response.json()["usage"]
        assert "test-only" not in response.text
    review = client.get(path).json()["review"]
    assert review["id"] == initial_id
    assert review["entries"]["성과 1"]["turns"][0]["message"] == text
    assert review["entries"]["성과 1"]["grade"] == "A"


def test_direct_client_denies_unverified_transport_before_payload(provider, monkeypatch):
    monkeypatch.setattr(httpx, "Client", forbidden)
    cfg = Settings(provider=provider, key="test-only")
    for transport in (None, object()):
        with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
            LLMClient(cfg, transport)
    client = LLMClient(cfg, httpx.MockTransport(forbidden))
    client.transport = None
    with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
        client.ask("test", object(), Message)
    assert client.usage["attempts"] == 0


def test_live_eval_options_fail_before_config_or_dataset(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from evals import compare, runner

    monkeypatch.setattr(Settings, "load", forbidden)
    monkeypatch.setattr(Path, "read_bytes", forbidden)
    with pytest.raises(SystemExit, match=EXTERNAL_MODEL_BLOCKED):
        runner.evaluate("development", live=True)
    monkeypatch.setattr(sys, "argv", ["compare", "--live", "--split", "development"])
    with pytest.raises(SystemExit, match=EXTERNAL_MODEL_BLOCKED):
        compare.main()
