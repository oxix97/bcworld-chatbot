from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from .config import RagSettings

if TYPE_CHECKING:
    from psycopg import Connection

    from .cases import Case
    from .embedder import Embedding

CONNECT_SECONDS = 2


class StoreError(RuntimeError):
    pass


def connect(settings: RagSettings) -> Connection:
    """검색용 DB에 연결합니다. 부른 쪽에서 with로 닫습니다."""
    if not settings.ready:
        raise StoreError("검색이 꺼져 있습니다.")
    # 꺼진 앱은 라이브러리도 불러오지 않습니다.
    import psycopg

    # 라이브러리가 서버와 사용자 이름을 경고 로그에 남기지 않게 합니다.
    logging.getLogger("psycopg").setLevel(logging.CRITICAL)

    try:
        return psycopg.connect(
            settings.database_url.get_secret_value(), connect_timeout=CONNECT_SECONDS
        )
    except (psycopg.Error, ValueError, OSError) as error:
        kind = type(error).__name__
    # 원래 오류의 문구에는 주소나 비밀번호가 들어 있을 수 있어 except 밖에서 새로 냅니다.
    raise StoreError(f"검색용 DB에 연결하지 못했습니다. ({kind})")


def create_tables(conn: Connection) -> None:
    """표가 없으면 만듭니다. 여러 번 실행해도 결과가 같습니다."""
    schema = Path(__file__).with_name("schema.sql").read_bytes()
    with conn.transaction():
        conn.execute(schema)


def replace_cases(
    conn: Connection, provider: str, cases: list[Case], embedding: Embedding | None
) -> None:
    """색인 전체를 한 번에 바꿉니다. 중간에 실패하면 이전 색인이 그대로 남습니다.

    embedding이 None이면 비우기만 합니다."""
    with conn.transaction():
        # 사용 중인 버전은 하나뿐이라 이전 것을 먼저 지웁니다. 사례도 함께 지워집니다.
        conn.execute("DELETE FROM rag_versions")
        if embedding is None:
            return
        version = conn.execute(
            "INSERT INTO rag_versions (provider, model, dimensions, active)"
            " VALUES (%s, %s, %s, true) RETURNING id",
            (provider, embedding.model, embedding.dimensions),
        ).fetchone()
        assert version
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO rag_cases (version_id, case_id, role, stage, competency, content,"
                " dimensions, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)",
                [
                    (
                        version[0],
                        case.id,
                        case.role,
                        case.stage,
                        case.competency,
                        case.content,
                        embedding.dimensions,
                        str(vector),
                    )
                    for case, vector in zip(cases, embedding.vectors, strict=True)
                ],
            )


def has_cases(conn: Connection, *, provider: str, model: str, role: str, stage: str) -> bool:
    """지금 설정으로 찾을 수 있는 사례가 있는지 봅니다."""
    found = conn.execute(
        "SELECT 1 FROM rag_cases c JOIN rag_versions v ON v.id = c.version_id"
        " WHERE v.active AND v.provider = %s AND v.model = %s AND c.role = %s AND c.stage = %s"
        " LIMIT 1",
        (provider, model, role, stage),
    ).fetchone()
    return found is not None


def nearest_cases(
    conn: Connection, embedding: Embedding, *, provider: str, role: str, stage: str
) -> list[tuple[str, str, str, float]]:
    """(ID, 역량, 본문, 거리)를 가까운 순서로 최대 3건 돌려줍니다."""
    # has_cases 뒤에 색인이 바뀌어도 다른 모델의 벡터와 비교하지 않도록 버전을 다시 봅니다.
    return conn.execute(
        """
        SELECT c.case_id, c.competency, c.content, c.embedding <=> %(vector)s::vector AS distance
        FROM rag_cases c JOIN rag_versions v ON v.id = c.version_id
        WHERE v.active AND v.provider = %(provider)s AND v.model = %(model)s
          AND v.dimensions = %(dimensions)s AND c.role = %(role)s AND c.stage = %(stage)s
        ORDER BY distance, c.case_id
        LIMIT 3
        """,
        {
            "vector": str(embedding.vectors[0]),
            "provider": provider,
            "model": embedding.model,
            "dimensions": embedding.dimensions,
            "role": role,
            "stage": stage,
        },
    ).fetchall()
