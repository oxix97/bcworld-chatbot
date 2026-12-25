"""검색이 실패해도 제한 시간 안에 빈 결과를 주는지 확인합니다(#235)."""

import json
import socket
from contextlib import contextmanager
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
from embedding_fakes import reply
from rag_fakes import row

from review_chatbot.rag import search
from review_chatbot.rag.cases import Case
from review_chatbot.rag.config import EmbeddingSettings, RagSettings
from review_chatbot.rag.embedder import Embedder, Embedding
from review_chatbot.rag.search import CaseSearch, NoSearch, Reference, create_searcher
from review_chatbot.rag.store import connect, create_tables, replace_cases

ON = EmbeddingSettings(live=True, provider="openai", key="test-only", model="m")
TEXT = "가상 전시장의 안내 순서를 다시 짰습니다."
SELF = ("팀원", "셀프 평가")
CASES = [
    Case.model_validate(row(f"PS-SELF-M-0{number}", content))
    for number, content in enumerate(
        (
            "가상 공방의 접수 기록을 다시 살폈습니다.",
            "가상 온실의 물품 목록을 새로 맞췄습니다.",
            "가상 서고의 대출 장부를 나눠 정리했습니다.",
            "가상 역사의 안내문을 고쳐 붙였습니다.",
        ),
        1,
    )
]
# 검색어의 벡터 [1, 0]에서 3, 1, 2, 4번 순서로 멀어집니다.
VECTORS = [[1.0, 0.5], [1.0, 1.0], [1.0, 0.0], [0.0, 1.0]]


def query_vector(_):
    return reply([(0, [1.0, 0.0])])


def searcher(rag, handler=query_vector):
    sent = []

    def record(request):
        sent.append(request)
        return handler(request)

    return CaseSearch(rag, Embedder(ON, httpx.MockTransport(record))), sent


def index(conn, model="m"):
    replace_cases(conn, "openai", CASES, Embedding(model, 2, VECTORS))


@contextmanager
def locked(rag):
    with connect(rag) as conn:
        conn.execute("LOCK TABLE rag_cases IN ACCESS EXCLUSIVE MODE")
        yield


def test_finds_the_nearest_cases(rag, db, caplog):
    caplog.set_level("DEBUG")
    index(db)
    client, sent = searcher(rag)
    found = client.search(TEXT, *SELF)
    assert [reference.case_id for reference in found] == [CASES[i].id for i in (2, 0, 1)]
    assert found[0] == Reference(CASES[2].id, "문제해결능력", CASES[2].content, 0.0)
    (request,) = sent
    assert json.loads(request.content)["input"] == [TEXT]
    assert "case search status=ok count=3" in caplog.text
    assert not [text for text in (TEXT, *(c.content for c in CASES)) if text in caplog.text]


def test_every_condition_is_needed():
    rag = {"enabled": True, "database_url": "postgresql://127.0.0.1:1/rag"}
    embedding = {"live": True, "provider": "openai", "key": "test-only"}
    everything = create_searcher(RagSettings(**rag), EmbeddingSettings(**embedding))
    assert isinstance(everything, CaseSearch)
    for name in (*rag, *embedding):
        client = create_searcher(
            RagSettings(**{k: v for k, v in rag.items() if k != name}),
            EmbeddingSettings(**{k: v for k, v in embedding.items() if k != name}),
        )
        assert isinstance(client, NoSearch), name
        assert client.search(TEXT, *SELF) == []


def test_nothing_to_find_sends_nothing(rag, caplog):
    caplog.set_level("INFO")
    client, sent = searcher(rag)
    assert client.search(TEXT, *SELF) == []
    assert "status=UndefinedTable" in caplog.text
    with connect(rag) as conn:
        create_tables(conn)
        assert client.search(TEXT, *SELF) == []
        index(conn, model="other")
        assert client.search(TEXT, *SELF) == []
        index(conn)
        assert client.search(TEXT, "직책자", "하향 2차") == []
    assert caplog.text.count("status=none count=0") == 3
    assert not sent


@pytest.mark.parametrize("case", ["닫힌 포트", "답하지 않는 서버"])
def test_broken_server_gives_nothing_in_time(case, caplog):
    caplog.set_level("DEBUG")
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = 1 if case == "닫힌 포트" else server.getsockname()[1]
        url = f"postgresql://hidden-user:hidden-pw@127.0.0.1:{port}/rag"
        client, sent = searcher(RagSettings(enabled=True, database_url=url))
        start = monotonic()
        assert client.search(TEXT, *SELF) == []
        assert monotonic() - start < 2.5
    assert not sent
    (record,) = [r for r in caplog.records if r.name == search.logger.name]
    assert record.levelname == "WARNING"
    assert "hidden" not in caplog.text and TEXT not in caplog.text


def test_locked_table_gives_nothing_in_time(rag, db, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_SECONDS", 0.5)
    index(db)
    client, sent = searcher(rag)
    with locked(rag):
        start = monotonic()
        assert client.search(TEXT, *SELF) == []
        assert monotonic() - start < 1
        # 결과를 준 뒤에도 연결과 스레드가 표를 계속 기다리면 안 됩니다.
        waiting = (
            "SELECT count(*) FROM pg_locks WHERE relation = 'rag_cases'::regclass AND NOT granted"
        )
        while db.execute(waiting).fetchone()[0]:
            assert monotonic() - start < 5
            sleep(0.01)
    assert not sent


def test_late_database_sends_nothing(rag, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_SECONDS", 0.5)
    client, sent = searcher(rag)
    answered, finished = Event(), Event()
    find = client.find

    def late_has_cases(*args, **kwargs):
        answered.wait(3)
        return True

    def watched_find(*args):
        try:
            return find(*args)
        finally:
            finished.set()

    monkeypatch.setattr(search, "has_cases", late_has_cases)
    monkeypatch.setattr(client, "find", watched_find)
    start = monotonic()
    assert client.search(TEXT, *SELF) == []
    assert monotonic() - start < 1
    answered.set()
    assert finished.wait(5)
    assert not sent


def test_unexpected_error_is_hidden(monkeypatch, caplog):
    caplog.set_level("DEBUG")

    def broken(_):
        raise RuntimeError("비밀")

    monkeypatch.setattr(search, "connect", broken)
    client, sent = searcher(RagSettings())
    assert client.search(TEXT, *SELF) == []
    assert "case search status=RuntimeError count=0" in caplog.text
    assert "비밀" not in caplog.text and not sent


def too_slow(request):
    sleep(0.8)
    return query_vector(request)


@pytest.mark.parametrize(
    ("text", "handler", "count"),
    [
        (TEXT, lambda _: httpx.Response(500), 1),
        (TEXT, too_slow, 1),
        (TEXT, lambda _: reply([(0, [1.0, 0.0, 0.0])]), 1),
        ("", query_vector, 0),
        ("연락은 010-0000-0000입니다.", query_vector, 0),
    ],
    ids=["500", "시간 초과", "차원 다름", "빈 글", "민감정보"],
)
def test_failed_embedding_gives_nothing(rag, db, monkeypatch, text, handler, count):
    monkeypatch.setattr(search, "SEARCH_SECONDS", 0.5)
    index(db)
    client, sent = searcher(rag, handler)
    start = monotonic()
    assert client.search(text, *SELF) == []
    assert monotonic() - start < 0.75
    assert len(sent) == count


def test_works_again_after_a_failure(rag, db, monkeypatch):
    monkeypatch.setattr(search, "SEARCH_SECONDS", 0.5)
    index(db)
    client, _ = searcher(rag)
    with locked(rag):
        assert client.search(TEXT, *SELF) == []
    assert len(client.search(TEXT, *SELF)) == 3
