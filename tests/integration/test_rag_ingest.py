"""색인 명령을 실제로 실행합니다. 임베딩은 가짜 응답이라 외부 요청이 없습니다(#235)."""

import json

import httpx
import pytest
from embedding_fakes import answer
from psycopg import errors
from psycopg.conninfo import conninfo_to_dict
from rag_fakes import row, write

from review_chatbot.rag import ingest
from review_chatbot.rag.store import connect

CLOSED = "postgresql://hidden-user:hidden-pw@127.0.0.1:1/rag"
ONE = row("PS-SELF-M-01", "가상 공방의 접수 기록을 다시 살폈습니다.")
TWO = row("PS-DOWN-01", "가상 온실의 물품 목록을 새로 맞췄습니다.", role="직책자", stage="하향 1차")
WAITING = row("PS-SELF-M-03", "가상 서고의 대출 장부를 나눠 정리했습니다.", status="미승인")
REJECTED = row("PS-SELF-M-04", "가상 역사의 안내문을 고쳐 붙였습니다.", status="반려")
ALL = (ONE, TWO, WAITING, REJECTED)
KEPT = "이전 색인을 그대로 씁니다."


def revoked(case):
    return {**case, "review": {"status": "미승인"}}


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    """RAG_ENABLED 없이도 실행돼야 하므로 넣지 않습니다."""
    monkeypatch.setenv("RAG_DATABASE_URL", CLOSED)
    monkeypatch.setenv("AI_LIVE", "true")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")


@pytest.fixture
def sent(monkeypatch):
    requests = []

    def handle_request(self, request):
        requests.append(request)
        return answer(request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle_request)
    return requests


@pytest.fixture
def no_database(monkeypatch):
    monkeypatch.setattr(ingest, "connect", lambda *_: pytest.fail("DB에 연결했습니다."))


@pytest.fixture
def target(rag, monkeypatch):
    monkeypatch.setenv("RAG_DATABASE_URL", rag.database_url.get_secret_value())
    return rag


def stored(rag):
    with connect(rag) as conn:
        versions = conn.execute("SELECT count(*) FROM rag_versions").fetchone()[0]
        return versions, conn.execute(
            "SELECT case_id, content FROM rag_cases ORDER BY case_id"
        ).fetchall()


def test_preview_touches_nothing(no_database, sent, tmp_path, capsys):
    assert ingest.main([], write(tmp_path / "cases.jsonl", *ALL)) == 0
    assert not sent
    assert capsys.readouterr().out.splitlines() == [
        "사례 4건: 승인 2, 미승인 1, 반려 1",
        "색인할 사례 2건",
        "  팀원 · 셀프 평가 1건",
        "  직책자 · 하향 1차 1건",
        "임베딩: openai · text-embedding-3-large",
        "미리 보기입니다. 아무것도 보내거나 저장하지 않았습니다. 저장하려면 --apply를 붙이세요.",
    ]


@pytest.mark.parametrize(
    "name", ["RAG_DATABASE_URL", "AI_LIVE", "EMBEDDING_PROVIDER", "OPENAI_API_KEY"]
)
def test_preview_names_missing_settings(name, no_database, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(name)
    path = write(tmp_path / "cases.jsonl", *ALL)
    assert ingest.main([], path) == 0
    out = capsys.readouterr().out
    assert f"--apply에 필요한 설정이 없습니다: {name}\n" in out
    assert ("임베딩: 설정 없음" in out) is (name == "EMBEDDING_PROVIDER")
    assert ingest.main(["--apply"], path) == 1
    assert f"필요한 설정이 없습니다: {name}. {KEPT}" in capsys.readouterr().err


def test_preview_warns_before_clearing(no_database, monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("EMBEDDING_PROVIDER")
    assert ingest.main([], write(tmp_path / "cases.jsonl", WAITING)) == 0
    out = capsys.readouterr().out
    assert "승인된 사례가 없습니다. --apply를 붙이면 지금 색인을 비웁니다." in out
    assert "임베딩" not in out and "필요한 설정" not in out


def test_apply_twice_stores_only_approved(target, sent, tmp_path, capsys):
    path = write(tmp_path / "cases.jsonl", *ALL)
    for _ in range(2):
        assert ingest.main(["--apply"], path) == 0
        assert "2건을 색인했습니다. (openai · text-embedding-3-large · 8차원)" in (
            capsys.readouterr().out
        )
    assert stored(target) == (1, [(c["id"], c["content"]) for c in (TWO, ONE)])
    texts = [json.loads(request.content)["input"] for request in sent]
    assert texts == [[ONE["content"], TWO["content"]]] * 2


def test_revoked_case_disappears(target, sent, monkeypatch, tmp_path, capsys):
    path = tmp_path / "cases.jsonl"
    assert ingest.main(["--apply"], write(path, ONE, TWO)) == 0
    assert ingest.main(["--apply"], write(path, ONE, revoked(TWO))) == 0
    assert stored(target) == (1, [(ONE["id"], ONE["content"])])
    sent.clear()
    for name in ("AI_LIVE", "EMBEDDING_PROVIDER", "OPENAI_API_KEY"):
        monkeypatch.delenv(name)
    assert ingest.main(["--apply"], write(path, revoked(ONE), revoked(TWO))) == 0
    assert stored(target) == (0, []) and not sent
    assert "승인된 사례가 없어 색인을 비웠습니다." in capsys.readouterr().out


def test_embedding_failure_keeps_the_index(target, sent, monkeypatch, tmp_path, capsys):
    path = tmp_path / "cases.jsonl"
    assert ingest.main(["--apply"], write(path, ONE)) == 0
    before = stored(target)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda *_: httpx.Response(500, text="비밀")
    )
    assert ingest.main(["--apply"], write(path, TWO)) == 1
    assert stored(target) == before
    shown = capsys.readouterr().err
    assert KEPT in shown and "비밀" not in shown


@pytest.mark.parametrize("case", ["닫힌 포트", "권한 없음"])
def test_database_failure_sends_nothing(
    case, request, sent, monkeypatch, tmp_path, capsys, caplog
):
    caplog.set_level("DEBUG")
    url = CLOSED
    if case == "권한 없음":
        url = request.getfixturevalue("target").database_url.get_secret_value()

        def refuse(conn):
            raise errors.InsufficientPrivilege("비밀")

        monkeypatch.setattr(ingest, "create_tables", refuse)
    assert ingest.main(["--apply"], write(tmp_path / "cases.jsonl", ONE)) == 1
    assert not sent
    out, err = capsys.readouterr()
    kind = "OperationalError" if case == "닫힌 포트" else "DB 오류입니다. (InsufficientPrivilege)"
    assert kind in err and KEPT in err
    parts = conninfo_to_dict(url)
    secrets = ["비밀", *filter(None, (parts.get("user"), parts.get("password")))]
    assert not [word for word in secrets if word in out + err + caplog.text]


def test_broken_case_file_stops_before_connecting(no_database, sent, tmp_path, capsys):
    changed = {**ONE, "content": "승인한 뒤에 몰래 고친 글입니다."}
    assert ingest.main(["--apply"], write(tmp_path / "cases.jsonl", changed)) == 1
    out, err = capsys.readouterr()
    assert "다시 검수하세요." in err and "몰래" not in out + err
    assert not sent


def test_missing_file_and_bad_setting_show_no_values(no_database, monkeypatch, tmp_path, capsys):
    assert ingest.main([], tmp_path / "none.jsonl") == 1
    assert "사례 파일을 읽지 못했습니다. (FileNotFoundError)" in capsys.readouterr().err
    monkeypatch.setenv("EMBEDDING_PROVIDER", "misplaced-secret")
    assert ingest.main([], write(tmp_path / "cases.jsonl", ONE)) == 1
    out, err = capsys.readouterr()
    assert f"설정값을 확인하세요: provider. {KEPT}" in err and "misplaced" not in out + err
