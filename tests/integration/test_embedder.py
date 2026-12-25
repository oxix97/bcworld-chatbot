"""임베딩 요청과 응답 검사를 가짜 전송기로 확인합니다(#234)."""

import json
import math
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Semaphore, Thread

import httpx
import pytest
from embedding_fakes import answer, reply, vector

from review_chatbot.ai import llm
from review_chatbot.ai.config import EXTERNAL_MODEL_BLOCKED, ProviderError
from review_chatbot.rag.config import EmbeddingSettings
from review_chatbot.rag.embedder import Embedder, EmbeddingError, create_embedder
from review_chatbot.rag.embedding_providers import OpenAIEmbedding

# conftest가 시험마다 막아 두므로 바뀌기 전의 것을 챙겨 둡니다.
REAL_REQUEST = httpx.HTTPTransport.handle_request

ON = EmbeddingSettings(live=True, provider="openai", key="test-only")
A, B = "가상 공방의 기록을 살폈습니다.", "가상 온실의 물품을 챙겼습니다."


def embedder(handler, settings=ON):
    sent = []

    def record(request):
        sent.append(request)
        return handler(request)

    return Embedder(settings, httpx.MockTransport(record)), sent


@pytest.mark.parametrize("kind", ["query", "case"])
def test_request_and_result(kind):
    client, sent = embedder(answer)
    result = client.embed([A, B], kind)
    assert (result.model, result.dimensions) == ("text-embedding-3-large", 8)
    assert result.vectors == [vector(A), vector(B)]
    (request,) = sent
    assert str(request.url) == "https://api.openai.com/v1/embeddings"
    assert request.headers["authorization"] == "Bearer test-only"
    assert json.loads(request.content) == {
        "model": "text-embedding-3-large",
        "input": [A, B],
        "encoding_format": "float",
    }


def test_result_follows_the_input_order():
    client, _ = embedder(lambda _: reply([(1, [0.0, 1.0]), (0, [1.0, 0.0])]))
    assert client.embed([A, B], "case").vectors == [[1.0, 0.0], [0.0, 1.0]]


@pytest.mark.parametrize("texts", [[], [""], [A, "  "], "010-0000-0000"])
def test_unusable_input_is_not_sent(texts):
    client, sent = embedder(answer)
    with pytest.raises(EmbeddingError):
        client.embed(texts, "case")
    assert not sent and llm.daily["sent"] == 0


def test_sensitive_text_stops_everything():
    client, sent = embedder(answer)
    with pytest.raises(EmbeddingError, match="민감정보") as caught:
        client.embed([A, "연락은 010-0000-0000입니다."], "query")
    assert not sent and "010" not in str(caught.value)


GOOD = [1.0, 0.0]


@pytest.mark.parametrize(
    "vectors",
    [
        [(0, GOOD)],
        [(0, GOOD), (1, GOOD), (2, GOOD)],
        [(0, GOOD), (0, GOOD)],
        [(1, GOOD), (2, GOOD)],
        [(0, GOOD), (1, [1.0])],
        [(0, []), (1, [])],
        [(0, GOOD), (1, [1.0, math.nan])],
        [(0, GOOD), (1, [1.0, math.inf])],
        [(0, GOOD), (1, [0.0, 0.0])],
        [(0, GOOD), (1, [1e-30, 0.0])],
        [(0, GOOD), (1, [3e38, 3e38])],
        [(0, GOOD), (1, [10**400, 0])],
        [(0, GOOD), (1, ["1", 0.0])],
        [(0, GOOD), (1, [True, 0.0])],
        [(0, GOOD), (1, None)],
        [(0, GOOD), ("1", GOOD)],
        [(0, GOOD), (True, GOOD)],
    ],
    ids=[
        "모자람", "남음", "번호 겹침", "번호 빠짐", "차원 다름", "빈 벡터", "NaN", "무한대",
        "영벡터", "너무 작음", "너무 큼", "표현할 수 없는 수", "글자", "참거짓", "벡터 없음", "번호가 글자", "번호가 참거짓",
    ],
)
def test_broken_vectors_are_refused(vectors):
    client, sent = embedder(lambda _: reply(vectors))
    with pytest.raises(EmbeddingError, match="응답을 확인할 수 없"):
        client.embed([A, B], "case")
    assert len(sent) == 1


UNREADABLE = "응답을 확인할 수 없"
REFUSED = "서비스에 연결할 수 없"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(200, text="비밀 본문"), UNREADABLE),
        (httpx.Response(200, text="[" * 200_000 + "]" * 200_000), UNREADABLE),
        (httpx.Response(200, json=[]), UNREADABLE),
        (httpx.Response(200, json={"error": "비밀 본문"}), UNREADABLE),
        (httpx.Response(401, text="비밀 본문 test-only"), REFUSED),
        (httpx.Response(429), REFUSED),
        (httpx.Response(500), REFUSED),
        (httpx.Response(307, headers={"Location": "https://other.invalid/"}), REFUSED),
    ],
    ids=["JSON 아님", "깊은 중첩", "목록", "오류 본문", "401", "429", "500", "다른 주소"],
)
def test_failure_is_sent_once_and_shows_nothing(response, message, caplog):
    caplog.set_level("DEBUG")
    client, sent = embedder(lambda _: response)
    with pytest.raises(EmbeddingError, match=message) as caught:
        client.embed([A], "query")
    assert len(sent) == 1
    shown = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert not [word for word in ("비밀", "test-only", A) if word in shown]


def test_success_log_has_no_text(caplog):
    caplog.set_level("DEBUG")
    client, _ = embedder(answer)
    client.embed([A, B], "case")
    assert "embedding provider=openai model=text-embedding-3-large count=2 status=200" in caplog.text
    assert "test-only" not in caplog.text and A not in caplog.text


def test_slow_answer_is_cut_off():
    def slow(request):
        time.sleep(1)
        return answer(request)

    client, _ = embedder(slow)
    start = time.monotonic()
    with pytest.raises(EmbeddingError, match="시간 초과"):
        client.embed([A], "query", timeout=0.1)
    assert time.monotonic() - start < 0.8


@pytest.mark.parametrize("timeout", [0, -1])
def test_no_time_left_is_not_sent(timeout):
    client, sent = embedder(answer)
    with pytest.raises(EmbeddingError, match="시간 초과"):
        client.embed([A], "query", timeout=timeout)
    assert not sent and llm.daily["sent"] == 0


def test_connection_failure():
    def fail(request):
        raise httpx.ConnectError("test-only")

    client, _ = embedder(fail)
    with pytest.raises(EmbeddingError, match="연결 실패"):
        client.embed([A], "query")


def test_daily_limit_is_shared_with_writing():
    client, sent = embedder(answer, ON.model_copy(update={"daily_limit": 1}))
    client.embed([A, B], "case")
    assert llm.daily["sent"] == 1
    with pytest.raises(ProviderError, match="오늘"):
        client.embed([A], "query")
    assert len(sent) == 1


def test_daily_limit_holds_for_requests_at_the_same_time(monkeypatch):
    class SlowDict(dict):
        def __getitem__(self, key):
            value = super().__getitem__(key)
            time.sleep(0.001)
            return value

    monkeypatch.setattr(llm, "daily", SlowDict(llm.daily))
    client, sent = embedder(answer, ON.model_copy(update={"daily_limit": 5}))

    def ask(_):
        try:
            return client.embed([A], "query")
        except ProviderError:
            return None

    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(ask, range(20)))
    assert len(sent) == 5 == sum(r is not None for r in results)


@pytest.mark.parametrize("off", [{"live": False}, {"provider": ""}, {"key": ""}])
def test_off_means_no_embedder(off):
    settings = EmbeddingSettings(**{"live": True, "provider": "openai", "key": "test-only", **off})
    assert create_embedder(settings) is None
    for transport in (None, httpx.HTTPTransport()):
        with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
            Embedder(settings, transport)


def test_real_transport_needs_every_condition(monkeypatch):
    sent = []
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, r: sent.append(r) or answer(r)
    )
    client = create_embedder(ON)
    assert client.embed([A], "query").vectors == [vector(A)]
    client.settings = ON.model_copy(update={"live": False})
    with pytest.raises(ProviderError, match=EXTERNAL_MODEL_BLOCKED):
        client.embed([A], "query")
    assert len(sent) == 1 == llm.daily["sent"]


@pytest.mark.parametrize("slow", ["guard", "real_transport"])
def test_slow_preparation_is_not_sent(monkeypatch, slow):
    sent = []
    fakes = {
        "guard": lambda _: None,
        "real_transport": lambda _: httpx.MockTransport(lambda r: sent.append(r) or answer(r)),
    }

    def late(argument):
        time.sleep(0.2)
        return fakes[slow](argument)

    for name, fake in {**fakes, slow: late}.items():
        monkeypatch.setattr(f"review_chatbot.rag.embedder.{name}", fake)
    with pytest.raises(EmbeddingError, match="시간 초과"):
        create_embedder(ON).embed([A], "query", timeout=0.1)
    assert not sent and llm.daily["sent"] == 0


@contextmanager
def local_server(monkeypatch, respond):
    """임베딩 주소를 이 컴퓨터의 가짜 서버로 바꿉니다. MockTransport로는 연결이 끊기는 일을 볼 수 없습니다."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            (text,) = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["input"]
            with suppress(OSError):  # 받는 쪽이 먼저 끊을 수 있습니다.
                respond(self, text)

        def start(self, length):
            self.send_response(200)
            self.send_header("Content-Length", str(length))
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = False  # 닫을 때 답하던 스레드까지 기다립니다.
    thread = Thread(target=server.serve_forever)
    thread.start()
    request = OpenAIEmbedding.request
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(
        OpenAIEmbedding, "request", lambda self, **kwargs: replace(request(self, **kwargs), url=url)
    )
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", REAL_REQUEST)
    try:
        yield
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_overlapping_requests_do_not_cut_each_other(monkeypatch):
    arrived, answers = Semaphore(0), {A: Event(), B: Event()}

    def respond(handler, text):
        arrived.release()
        answers[text].wait(10)
        body = reply([(0, vector(text))]).content
        handler.start(len(body))
        handler.wfile.write(body)

    with local_server(monkeypatch, respond), ThreadPoolExecutor(2) as pool:
        client = create_embedder(ON)
        first, second = (pool.submit(client.embed, [t], "query", timeout=5) for t in (A, B))
        try:
            assert arrived.acquire(timeout=5) and arrived.acquire(timeout=5)
            answers[A].set()
            assert first.result().vectors == [vector(A)]
            answers[B].set()
            assert second.result().vectors == [vector(B)]
        finally:
            for event in answers.values():
                event.set()


def test_dripping_answer_frees_the_sender(monkeypatch):
    """httpx의 제한 시간은 조각마다 다시 세어, 연결을 닫아야 글 작성과 함께 쓰는 스레드가 풀립니다."""
    dripping, stop = Event(), Event()

    def respond(handler, _):
        handler.start(1_000_000)
        while not stop.wait(0.05):
            handler.wfile.write(b" ")
            dripping.set()

    with ThreadPoolExecutor(1) as senders, local_server(monkeypatch, respond):
        monkeypatch.setattr(llm, "SENDERS", senders)
        try:
            with pytest.raises(EmbeddingError, match="시간 초과"):
                create_embedder(ON).embed([A], "query", timeout=0.5)
            assert dripping.is_set()
            senders.submit(lambda: None).result(timeout=3)
        finally:
            stop.set()
