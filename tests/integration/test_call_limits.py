"""재시도를 포함한 전체 제한 시간과 호출 한도를 가짜 전송기로 확인합니다(#229)."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import httpx
import pytest
from provider_fakes import OpenAIFake

from review_chatbot.ai import llm
from review_chatbot.ai.config import ProviderError, Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import Message

SESSION_MESSAGE = "이 리뷰에서 쓸 수 있는 AI 호출을 모두 사용했습니다. 작성한 내용은 그대로이며 직접 편집할 수 있습니다."
DAILY_MESSAGE = "오늘 쓸 수 있는 AI 호출을 모두 사용했습니다. 작성한 내용은 그대로입니다. 내일 다시 시도하세요."


def silent(request):
    time.sleep(1.5)
    return httpx.Response(200, json={})


def trickle(request):
    def body():
        for _ in range(15):
            time.sleep(0.1)
            yield b" "

    return httpx.Response(200, content=body())


def client_for(handler, **settings):
    return LLMClient(
        Settings(provider="openai", **settings), httpx.MockTransport(handler)
    )


def recorder(*statuses):
    """statuses를 차례로 돌려준 뒤에는 정상 답변을 보내고, 받은 요청을 모읍니다."""
    sent = []
    queue = list(statuses)

    def handler(request):
        sent.append(request)
        if queue:
            return httpx.Response(queue.pop(0))
        return OpenAIFake().answer({"body": "확인했습니다."})

    return sent, handler


def refused(ai):
    with pytest.raises(ProviderError) as error:
        ai.ask("test", {}, Message)
    return str(error.value)


@pytest.mark.parametrize(
    "handler", [silent, trickle, lambda request: httpx.Response(503)]
)
def test_whole_call_ends_within_limit(handler):
    ai = client_for(handler, timeout=0.6)
    started = time.monotonic()
    with pytest.raises(ProviderError):
        ai.ask("test", {}, Message)
    assert time.monotonic() - started < 0.9


def test_timed_out_call_shows_connection_message():
    ai = client_for(silent, timeout=0.3)
    assert refused(ai) == (
        "AI 연결 실패 또는 시간 초과로 작성하지 못했습니다. 잠시 후 다시 시도하세요."
    )
    assert ai.usage["attempts"] == 1


def test_whole_limit_is_passed_to_transport():
    """빠지면 httpx 기본값인 5초가 적용돼 느린 정상 답변도 실패합니다."""
    sent, handler = recorder()
    client_for(handler).ask("test", {}, Message)
    assert sent[0].extensions["timeout"]["read"] == pytest.approx(20, abs=1)


def test_no_retry_when_wait_exceeds_remaining_time(monkeypatch):
    monkeypatch.setattr(llm, "sleep", lambda _: pytest.fail("기다리면 안 됩니다."))
    sent, handler = recorder(503, 503)
    assert "연결할 수 없습니다" in refused(client_for(handler, timeout=0.4))
    assert len(sent) == 1


def test_session_limit_counts_retries(monkeypatch):
    monkeypatch.setattr(llm, "sleep", lambda _: None)
    sent, handler = recorder(503, 503)
    assert refused(client_for(handler, session_limit=2)) == SESSION_MESSAGE
    assert len(sent) == 2


def test_limit_is_checked_before_sending():
    sent, handler = recorder()
    ai = client_for(handler, session_limit=1)
    ai.ask("test", {}, Message)
    assert refused(ai) == SESSION_MESSAGE
    assert len(sent) == ai.usage["attempts"] == 1


def test_default_session_limit_allows_forty_calls():
    sent, handler = recorder()
    ai = client_for(handler)
    for _ in range(40):
        ai.ask("test", {}, Message)
    assert refused(ai) == SESSION_MESSAGE
    assert len(sent) == 40


def test_daily_limit_is_shared_by_sessions():
    sent, handler = recorder()
    for _ in range(2):
        client_for(handler, daily_limit=2).ask("test", {}, Message)
    assert refused(client_for(handler, daily_limit=2)) == DAILY_MESSAGE
    assert len(sent) == 2


def test_session_refusal_does_not_use_daily_count():
    _, handler = recorder()
    ai = client_for(handler, session_limit=1)
    ai.ask("test", {}, Message)
    refused(ai)
    assert llm.daily["sent"] == 1


def test_masked_input_is_not_counted():
    sent, handler = recorder()
    with pytest.raises(ValueError, match="민감정보"):
        client_for(handler).ask("test", {"input": "가상계좌"}, Message)
    assert not sent and llm.daily["sent"] == 0


def test_daily_count_restarts_next_day(monkeypatch):
    sent, handler = recorder()
    ai = client_for(handler, daily_limit=1)
    monkeypatch.setattr(llm, "today", lambda: date(2026, 12, 23))
    ai.ask("test", {}, Message)
    assert refused(ai) == DAILY_MESSAGE
    monkeypatch.setattr(llm, "today", lambda: date(2026, 12, 24))
    ai.ask("test", {}, Message)
    assert len(sent) == 2


@pytest.mark.parametrize(
    "now,day",
    [
        ("2026-12-23T14:59:00+00:00", date(2026, 12, 23)),
        ("2026-12-23T15:00:00+00:00", date(2026, 12, 24)),
    ],
)
def test_day_changes_at_korean_midnight(monkeypatch, now, day):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(now).astimezone(tz)

    monkeypatch.setattr(llm, "datetime", Clock)
    assert llm.today() == day


class SlowDict(dict):
    """읽기와 쓰기 사이를 벌려, 잠금이 없으면 한도를 넘게 합니다."""

    def __getitem__(self, key):
        value = super().__getitem__(key)
        time.sleep(0.005)
        return value


def test_parallel_sessions_never_exceed_daily_limit(monkeypatch):
    monkeypatch.setattr(llm, "daily", SlowDict(llm.daily))
    sent, handler = recorder()

    def call(_):
        try:
            client_for(handler, daily_limit=5).ask("test", {}, Message)
            return "sent"
        except ProviderError as error:
            return str(error)

    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(call, range(20)))
    assert len(sent) == results.count("sent") == 5
    assert results.count(DAILY_MESSAGE) == 15


def test_failed_attempts_are_visible_in_log(caplog):
    caplog.set_level("INFO", logger="review_chatbot.ai.llm")
    _, handler = recorder(401)
    ai = client_for(handler)
    refused(ai)
    ai.ask("test", {}, Message)
    failed, succeeded = [
        r for r in caplog.records if r.name == "review_chatbot.ai.llm"
    ]
    assert failed.levelname == "WARNING" and "status=401" in failed.getMessage()
    assert succeeded.levelname == "INFO" and "status=200" in succeeded.getMessage()


def test_unreadable_answer_is_visible_in_log(caplog):
    refused(client_for(lambda request: httpx.Response(200, content=b"invalid")))
    assert [r.levelname for r in caplog.records if "status=200" in r.getMessage()] == [
        "WARNING"
    ]
