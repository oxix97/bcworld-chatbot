import os
from uuid import uuid4

import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from review_chatbot.rag.config import RagSettings
from review_chatbot.rag.store import connect, create_tables


@pytest.fixture
def rag():
    """임시 스키마를 가리키는 설정입니다. 개발 중인 색인은 건드리지 않습니다."""
    url = os.environ.get("RAG_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RAG_TEST_DATABASE_URL이 없습니다.")
    name = f"test_{uuid4().hex}"
    with connect(RagSettings(enabled=True, database_url=url)) as conn:
        conn.autocommit = True
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            yield RagSettings(
                enabled=True,
                database_url=make_conninfo(url, options=f"-c search_path={name},public"),
            )
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@pytest.fixture
def db(rag):
    with connect(rag) as conn:
        conn.autocommit = True
        create_tables(conn)
        yield conn
