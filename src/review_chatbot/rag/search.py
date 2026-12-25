"""사용자의 글과 비슷한 사례를 찾습니다. 실패해도 작성을 막지 않고 빈 결과를 줍니다(#235)."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from .config import EmbeddingSettings, RagSettings
from .embedder import Embedder, create_embedder
from .store import connect, has_cases, nearest_cases

logger = logging.getLogger(__name__)
SEARCH_SECONDS = 2
# DB가 멈추면 스레드가 묶이므로 글을 보내는 스레드(ai/llm.py)와 나눕니다.
SEARCHERS = ThreadPoolExecutor(max_workers=8)


@dataclass(frozen=True)
class Reference:
    case_id: str
    competency: str
    content: str
    distance: float  # 작을수록 가깝습니다.


class Searcher(Protocol):
    def search(self, text: str, role: str, stage: str) -> list[Reference]: ...


class NoSearch:
    def search(self, text: str, role: str, stage: str) -> list[Reference]:
        return []


class CaseSearch:
    def __init__(self, rag: RagSettings, embedder: Embedder):
        self.rag = rag
        self.embedder = embedder

    def search(self, text: str, role: str, stage: str) -> list[Reference]:
        start = monotonic()
        deadline = start + SEARCH_SECONDS
        found: list[Reference] = []
        level = logging.INFO
        try:
            # 연결과 쿼리의 제한 시간은 DB가 얼어붙으면 듣지 않아 밖에서 잽니다.
            future = SEARCHERS.submit(self.find, text, role, stage, deadline)
            try:
                found = future.result(timeout=deadline - monotonic())
            finally:
                future.cancel()
            status = "ok" if found else "none"
        # 검색의 어떤 잘못으로도 작성이 멈추면 안 됩니다.
        except Exception as error:  # noqa: BLE001
            level = logging.WARNING
            status = type(error).__name__
        logger.log(
            level,
            "case search status=%s count=%d elapsed_ms=%d",
            status,
            len(found),
            round((monotonic() - start) * 1000),
        )
        return found

    def find(self, text: str, role: str, stage: str, deadline: float) -> list[Reference]:
        settings = self.embedder.settings
        with connect(self.rag) as conn:
            # 임베딩을 기다리는 동안 트랜잭션을 열어 두지 않습니다.
            conn.autocommit = True
            conn.execute(
                "SELECT set_config('statement_timeout', %s, false)",
                (str(round(SEARCH_SECONDS * 1000)),),
            )
            # 찾을 사례가 없으면 사용자의 글을 보내지 않습니다.
            if not has_cases(
                conn, provider=settings.provider, model=settings.model, role=role, stage=stage
            ):
                return []
            query = self.embedder.embed([text], "query", timeout=deadline - monotonic())
            rows = nearest_cases(conn, query, provider=settings.provider, role=role, stage=stage)
        return [Reference(*row) for row in rows]


def create_searcher(rag: RagSettings, embedding: EmbeddingSettings) -> Searcher:
    """켜는 조건이 하나라도 빠지면 아무것도 찾지 않습니다."""
    embedder = create_embedder(embedding)
    if not rag.ready or embedder is None:
        return NoSearch()
    return CaseSearch(rag, embedder)
