"""실제 PostgreSQL로 표의 제약을 확인합니다. RAG_TEST_DATABASE_URL이 있을 때만 돕니다(#232)."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors, sql

from review_chatbot.rag.config import RagSettings
from review_chatbot.rag.store import StoreError, connect, create_tables

URL = os.environ.get("RAG_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not URL, reason="RAG_TEST_DATABASE_URL이 없습니다.")


def test_ci_always_has_a_database():
    """CI에서 설정이 빠져 아래 시험이 조용히 건너뛰어지는 일을 막습니다."""
    in_ci = bool(os.environ.get("CI"))
    assert URL or not in_ci


@pytest.fixture
def db():
    """임시 스키마 안에서만 표를 만들고 지웁니다. 개발 중인 색인은 건드리지 않습니다."""
    name = sql.Identifier(f"test_{uuid4().hex}")
    with connect(RagSettings(enabled=True, database_url=URL)) as conn:
        conn.autocommit = True
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        conn.execute(sql.SQL("SET search_path TO {}, public").format(name))
        try:
            create_tables(conn)
            yield conn
        finally:
            conn.rollback()
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


def add_version(db, dimensions=3, active=False):
    return db.execute(
        "INSERT INTO rag_versions (provider, model, dimensions, active)"
        " VALUES ('fake', 'fake-1', %s, %s) RETURNING id",
        (dimensions, active),
    ).fetchone()[0]


def add_case(db, version, case_id="A-1", content="가상 사례입니다.", vector="[1,0,0]", dimensions=3):
    db.execute(
        "INSERT INTO rag_cases VALUES (%s, %s, '팀원', '셀프 평가', '도전성', %s, %s, %s)",
        (version, case_id, content, dimensions, vector),
    )


def count(db):
    return db.execute("SELECT count(*) FROM rag_cases").fetchone()[0]


def shape(db):
    return db.execute(
        "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE connamespace = current_schema()::regnamespace"
        " UNION ALL SELECT tablename, indexname, indexdef FROM pg_indexes"
        " WHERE schemaname = current_schema()"
        " UNION ALL SELECT table_name, column_name, data_type FROM information_schema.columns"
        " WHERE table_schema = current_schema() ORDER BY 1, 2, 3"
    ).fetchall()


@needs_db
def test_creating_tables_twice_changes_nothing(db):
    add_case(db, add_version(db))
    before = shape(db)
    create_tables(db)
    assert before and shape(db) == before
    assert count(db) == 1


@needs_db
@pytest.mark.parametrize(
    ("changed", "error"),
    [
        ({"content": "다른 가상 사례입니다."}, errors.UniqueViolation),
        ({"case_id": "A-2"}, errors.UniqueViolation),
        ({"case_id": "A-2", "content": "둘", "vector": "[1,0]"}, errors.CheckViolation),
        (
            {"case_id": "A-2", "content": "둘", "vector": "[1,0]", "dimensions": 2},
            errors.ForeignKeyViolation,
        ),
        ({"case_id": "A-2", "content": "둘", "vector": "[0,0,0]"}, errors.CheckViolation),
        ({"case_id": "A-2", "content": ""}, errors.CheckViolation),
        ({"case_id": "A-2", "content": "둘", "vector": None}, errors.NotNullViolation),
    ],
    ids=["같은 ID", "같은 본문", "차원 다름", "차원 값을 속임", "영벡터", "빈 본문", "벡터 없음"],
)
def test_bad_case_is_refused(db, changed, error):
    version = add_version(db)
    add_case(db, version)
    with pytest.raises(error):
        add_case(db, version, **changed)
    assert count(db) == 1


@needs_db
def test_versions_keep_their_own_dimensions(db):
    add_case(db, add_version(db, 3))
    add_case(db, add_version(db, 2), vector="[1,0]", dimensions=2)
    assert count(db) == 2


@needs_db
def test_only_one_version_is_active(db):
    add_version(db, active=True)
    add_version(db)
    with pytest.raises(errors.UniqueViolation):
        add_version(db, active=True)


@needs_db
def test_deleting_a_version_removes_its_cases(db):
    version = add_version(db)
    add_case(db, version)
    db.execute("DELETE FROM rag_versions WHERE id = %s", (version,))
    assert count(db) == 0


@needs_db
def test_failed_query_does_not_log_the_server(db, caplog):
    with db.transaction(force_rollback=True):
        with pytest.raises(errors.SyntaxError):
            db.execute("잘못된 SQL")
        # 라이브러리가 연결 정보를 경고로 남기는 모양입니다.
        with pytest.raises(errors.InFailedSqlTransaction):
            create_tables(db)
    assert not [r for r in caplog.records if r.name.startswith("psycopg")]


@needs_db
def test_wrong_password_is_hidden():
    parts = psycopg.conninfo.conninfo_to_dict(URL)
    if str(parts.get("host", "")).startswith("/"):
        pytest.skip("소켓 접속은 비밀번호를 묻지 않습니다.")
    url = psycopg.conninfo.make_conninfo(URL, password="fakepw")
    with pytest.raises(StoreError) as caught:
        connect(RagSettings(enabled=True, database_url=url))
    assert "fakepw" not in str(caught.value) and str(parts["user"]) not in str(caught.value)
