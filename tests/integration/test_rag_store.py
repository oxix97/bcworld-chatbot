"""실제 PostgreSQL로 표의 제약을 확인합니다. RAG_TEST_DATABASE_URL이 있을 때만 돕니다(#232)."""

import os
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep

import psycopg
import pytest
from psycopg import errors
from rag_fakes import row

from review_chatbot.rag.cases import Case
from review_chatbot.rag.config import RagSettings
from review_chatbot.rag.embedder import Embedding
from review_chatbot.rag.store import (
    StoreError,
    connect,
    create_tables,
    has_cases,
    nearest_cases,
    replace_cases,
)

URL = os.environ.get("RAG_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(not URL, reason="RAG_TEST_DATABASE_URL이 없습니다.")


def test_ci_always_has_a_database():
    """CI에서 설정이 빠져 아래 시험이 조용히 건너뛰어지는 일을 막습니다."""
    in_ci = bool(os.environ.get("CI"))
    assert URL or not in_ci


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


def test_creating_tables_twice_changes_nothing(db):
    add_case(db, add_version(db))
    before = shape(db)
    create_tables(db)
    assert before and shape(db) == before
    assert count(db) == 1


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


def test_versions_keep_their_own_dimensions(db):
    add_case(db, add_version(db, 3))
    add_case(db, add_version(db, 2), vector="[1,0]", dimensions=2)
    assert count(db) == 2


def test_only_one_version_is_active(db):
    add_version(db, active=True)
    add_version(db)
    with pytest.raises(errors.UniqueViolation):
        add_version(db, active=True)


def test_deleting_a_version_removes_its_cases(db):
    version = add_version(db)
    add_case(db, version)
    db.execute("DELETE FROM rag_versions WHERE id = %s", (version,))
    assert count(db) == 0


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


NEAR, MIDDLE, FAR = [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]
ONE = row("PS-SELF-M-01", "가상 공방의 접수 기록을 다시 살폈습니다.")
TWO = row("PS-SELF-M-02", "가상 온실의 물품 목록을 새로 맞췄습니다.")
THREE = row("PS-SELF-M-03", "가상 서고의 대출 장부를 나눠 정리했습니다.")
FOUR = row("PS-SELF-M-04", "가상 역사의 안내문을 고쳐 붙였습니다.")


def replace(conn, *pairs, provider="openai", model="m"):
    """(사례, 벡터)를 넣습니다."""
    cases = [Case.model_validate(case) for case, _ in pairs]
    vectors = [vector for _, vector in pairs]
    replace_cases(conn, provider, cases, Embedding(model, len(vectors[0]), vectors))


def found(db, vector, role="팀원", stage="셀프 평가", provider="openai", model="m"):
    query = Embedding(model, len(vector), [vector])
    return [r[0] for r in nearest_cases(db, query, provider=provider, role=role, stage=stage)]


def sizes(db):
    return db.execute(
        "SELECT (SELECT count(*) FROM rag_versions), (SELECT count(*) FROM rag_cases)"
    ).fetchone()


def has(db, provider="openai", model="m", role="팀원", stage="셀프 평가"):
    return has_cases(db, provider=provider, model=model, role=role, stage=stage)


def test_replacing_twice_keeps_one_version(db):
    for _ in range(2):
        replace(db, (ONE, NEAR), (TWO, FAR))
    assert sizes(db) == (1, 2)
    assert has(db)


def test_failed_replace_keeps_the_old_version(db):
    replace(db, (ONE, NEAR), (TWO, FAR))
    same = row("PS-SELF-M-04", THREE["content"])
    with pytest.raises(errors.UniqueViolation):
        replace(db, (THREE, NEAR), (same, FAR))
    assert found(db, NEAR) == [ONE["id"], TWO["id"]]


def test_replacing_with_nothing_clears_the_index(db):
    replace(db, (ONE, NEAR))
    replace_cases(db, "", [], None)
    assert sizes(db) == (0, 0)


def test_readers_see_the_old_version_until_the_end(rag, db):
    replace(db, (ONE, NEAR))
    with connect(rag) as reader:
        reader.autocommit = True
        with db.transaction(force_rollback=True):
            replace(db, (TWO, NEAR))
            assert found(db, NEAR) == [TWO["id"]]
            assert found(reader, NEAR) == [ONE["id"]]


def test_second_of_two_replaces_fails(rag, db):
    replace(db, (ONE, NEAR))
    with connect(rag) as other, ThreadPoolExecutor(1) as pool:
        with db.transaction():
            replace(db, (TWO, NEAR))
            second = pool.submit(replace, other, (THREE, NEAR))
            # 두 번째가 실제로 기다리기 시작한 뒤에 첫 번째를 끝냅니다.
            waiting = "SELECT count(*) FROM pg_locks WHERE pid = %s AND NOT granted"
            deadline = monotonic() + 5
            while not db.execute(waiting, (other.info.backend_pid,)).fetchone()[0]:
                assert monotonic() < deadline
                sleep(0.01)
        with pytest.raises(errors.UniqueViolation):
            second.result(timeout=5)
    assert found(db, NEAR) == [TWO["id"]]
    assert sizes(db) == (1, 1)


def test_nearest_three_and_ties_by_id(db):
    replace(db, (FOUR, FAR), (TWO, NEAR), (THREE, MIDDLE), (ONE, NEAR))
    assert found(db, NEAR) == [ONE["id"], TWO["id"], THREE["id"]]
    query = Embedding("m", 2, [NEAR])
    case_id, competency, content, distance = nearest_cases(
        db, query, provider="openai", role="팀원", stage="셀프 평가"
    )[2]
    assert (case_id, competency, content) == (THREE["id"], "문제해결능력", THREE["content"])
    assert distance == pytest.approx(1 - 2**-0.5)
    # 같은 거리가 둘뿐이면 정렬에 ID가 없어도 우연히 맞아, 네 건으로도 봅니다.
    replace(db, (FOUR, NEAR), (THREE, NEAR), (TWO, NEAR), (ONE, NEAR))
    assert found(db, NEAR) == [ONE["id"], TWO["id"], THREE["id"]]


def test_inactive_version_is_never_found(db):
    add_case(db, add_version(db, 2), vector="[1,0]", dimensions=2)
    fake = {"provider": "fake", "model": "fake-1"}
    assert found(db, NEAR, **fake) == []
    assert not has(db, **fake)
    db.execute("UPDATE rag_versions SET active = true")
    assert found(db, NEAR, **fake) == ["A-1"]


def test_other_role_or_stage_is_never_found(db):
    replace(
        db,
        (row("PS-SELF-L-01", ONE["content"], role="직책자"), NEAR),
        (row("PS-DOWN-01", TWO["content"], role="직책자", stage="하향 1차"), NEAR),
    )
    for role, stage in (("팀원", "셀프 평가"), ("직책자", "하향 2차")):
        assert found(db, NEAR, role, stage) == []
        assert not has(db, role=role, stage=stage)
    assert found(db, NEAR, "직책자", "하향 1차") == ["PS-DOWN-01"]


def test_other_model_or_dimensions_are_not_compared(db):
    replace(db, (ONE, NEAR))
    assert found(db, NEAR, provider="other") == []
    assert found(db, NEAR, model="other") == []
    assert found(db, [1.0, 0.0, 0.0]) == []
    assert not has(db, provider="other")
    assert not has(db, model="other")
