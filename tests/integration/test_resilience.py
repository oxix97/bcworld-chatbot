from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.domain.models import P
from review_chatbot.examples import EXAMPLES

URL = "/api/review"


def send(c, op, text=""):
    return c.post(URL, json={"key": P[1], "op": op, "text": text})


def prepared():
    c = TestClient(api.app)
    c.get(URL)
    assert send(c, "chat", EXAMPLES[1][0]).status_code == 200
    assert send(c, "edit", "전표를 대조해 중복 2건을 확인했습니다.").status_code == 200
    assert send(c, "confirm").status_code == 200
    return c, api.sessions[c.cookies["bc_review"]][1]


def inject(s, handler, monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", lambda _: None)
    cfg = Settings(
        provider="gemini",
        model="gemini-3.5-flash-lite",
        fallback="gemini-3.1-flash-lite",
        retries=2,
    )
    s.ai = LLMClient(cfg, httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "error,n", [(429, 2), (503, 3), ("timeout", 3), ("offline", 3), ("json", 1)]
)
def test_preserve_confirmed_edit(error, n, monkeypatch):
    c, s = prepared()
    prior = s.r.model_copy(deep=True)
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if error == "timeout":
            raise httpx.ReadTimeout("test")
        if error == "offline":
            raise httpx.ConnectError("test")
        if error == "json":
            return httpx.Response(200, content=b"invalid")
        return httpx.Response(error)

    inject(s, handler, monkeypatch)
    assert send(c, "feedback").status_code == 503
    assert len(calls) == n
    if error == 429:
        assert "3.5" in calls[0] and "3.1" in calls[1]
    assert s.r == prior and c.cookies["bc_review"] not in api.pending
    assert send(c, "grade", "A").status_code == 200


def test_duplicate_inflight(monkeypatch):
    c, s = prepared()
    started, release = Event(), Event()

    def handler(req):
        started.set()
        assert release.wait(5)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [{"text": '{"body":"전표 대조가 명확합니다."}'}]
                        },
                    }
                ]
            },
        )

    inject(s, handler, monkeypatch)
    count = len(s.r.entries[P[1]].turns)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(send, c, "feedback")
        try:
            assert started.wait(3)
            assert send(c, "feedback").status_code == 409
        finally:
            release.set()
        assert first.result().status_code == 200
    assert len(s.r.entries[P[1]].turns) == count + 1 and s.ai.usage["attempts"] == 1


@pytest.mark.parametrize("restart", [True, False])
def test_lost_session(restart):
    c, s = prepared()
    sid = c.cookies["bc_review"]
    if restart:
        api.sessions.clear()
    else:
        api.sessions[sid] = (api.monotonic() - 3601, s)
    assert send(c, "feedback").status_code == 409
    fresh = c.get(URL).json()["review"]
    assert fresh["id"] != s.r.id and not fresh["experiences"]
