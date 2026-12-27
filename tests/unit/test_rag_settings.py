"""검색용 DB 설정과 연결 오류입니다. 주소와 비밀번호는 모두 지어낸 값입니다(#232)."""

import logging
import socket
import traceback

import pytest

from review_chatbot.rag.config import RagSettings
from review_chatbot.rag.store import StoreError, connect

SECRETS = ("fakepw", "fakeuser", "fakehost.invalid", "127.0.0.1")


def test_search_is_off_by_default():
    assert not RagSettings.load().ready


@pytest.mark.parametrize(
    ("enabled", "url", "ready"),
    [
        ("true", "postgresql://localhost/x", True),
        ("true", "  ", False),
        ("false", "postgresql://localhost/x", False),
        ("", "postgresql://localhost/x", False),
    ],
)
def test_both_settings_are_needed(monkeypatch, enabled, url, ready):
    monkeypatch.setenv("RAG_ENABLED", enabled)
    monkeypatch.setenv("RAG_DATABASE_URL", url)
    assert RagSettings.load().ready is ready


def test_settings_never_show_the_address():
    settings = RagSettings(enabled=True, database_url="postgresql://fakeuser:fakepw@h/x")
    assert "fake" not in f"{settings!r} {settings.model_dump_json()}"


@pytest.mark.parametrize("settings", [RagSettings(), RagSettings(enabled=True)])
def test_connect_refuses_when_not_ready(settings):
    with pytest.raises(StoreError, match="꺼져"):
        connect(settings)


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://fakeuser:fakepw@127.0.0.1:{port}/x",
        # 라이브러리가 주소를 오류 문구에 그대로 넣는 모양입니다.
        "postgresql://fakeuser:fake pw fakepw@fakehost.invalid/x",
        "fakepw",
        "postgresql://fakeuser:fakepw@fakehost.invalid/x?fakepw=1",
    ],
)
def test_failed_connection_hides_the_address(url, caplog):
    caplog.set_level(logging.INFO)
    settings = RagSettings(enabled=True, database_url=url.replace("{port}", str(closed_port())))
    with pytest.raises(StoreError, match="연결하지 못했습니다") as caught:
        connect(settings)
    error = caught.value
    assert error.__cause__ is None and error.__context__ is None
    # 소스 줄은 이 파일의 글자일 뿐이라 오류 문구와 로그만 봅니다.
    assert not [word for word in SECRETS if word in str(error) + caplog.text]
    shown = "".join(traceback.format_exception(error, chain=True)) + caplog.text
    assert "fakepw@" not in shown
