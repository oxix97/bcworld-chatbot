from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from .config import RagSettings

if TYPE_CHECKING:
    from psycopg import Connection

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
