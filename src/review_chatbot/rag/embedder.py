"""문장을 벡터로 바꿉니다. 망가진 응답은 일부만 쓰지 않고 전체를 거절합니다(#234)."""

import logging
import math
from dataclasses import dataclass
from time import monotonic

import httpx

from ..ai.config import ProviderError
from ..ai.llm import check_transport, count_daily, real_transport, send
from ..policies.safety import guard
from .config import EmbeddingSettings
from .embedding_providers import EMBEDDING_PROVIDERS, Kind

logger = logging.getLogger(__name__)
# 이 범위를 벗어난 벡터는 DB에서 거리를 계산하지 못합니다.
SHORTEST, LONGEST = 1e-6, 1e6
NO_ANSWER = "임베딩 연결 실패 또는 시간 초과입니다."


class EmbeddingError(ProviderError):
    pass


@dataclass(frozen=True)
class Embedding:
    model: str
    dimensions: int
    vectors: list[list[float]]  # 넣은 글과 같은 순서


def checked(rows: list[tuple[int, list[float]]], count: int) -> list[list[float]]:
    indexes = [index for index, _ in rows]
    if any(type(i) is not int for i in indexes) or sorted(indexes) != list(range(count)):
        raise ValueError("개수나 순서가 맞지 않습니다.")
    vectors = [vector for _, vector in sorted(rows, key=lambda row: row[0])]
    for vector in vectors:
        if len(vector) != len(vectors[0]) or any(type(n) not in (int, float) for n in vector):
            raise ValueError("벡터의 모양이 다릅니다.")
        # NaN과 무한대, 빈 벡터, 영벡터도 여기에서 걸립니다.
        if not SHORTEST <= math.hypot(*vector) <= LONGEST:
            raise ValueError("거리를 계산할 수 없는 벡터입니다.")
    return vectors


class Embedder:
    def __init__(self, settings: EmbeddingSettings, transport: httpx.MockTransport | None = None):
        """transport는 시험의 가짜만 넘깁니다. 없으면 요청마다 진짜를 만듭니다."""
        self.settings = settings
        self.transport = transport
        self.check()

    def check(self) -> None:
        if self.transport or not self.settings.ready:
            check_transport(self.settings.ready, self.transport)

    def embed(self, texts: list[str], kind: Kind, *, timeout: float = 20) -> Embedding:
        """한 번만 보냅니다. 검색은 짧은 시간 안에 끝나야 하고 색인은 다시 실행할 수 있습니다."""
        start = monotonic()
        settings = self.settings
        self.check()
        # 글 하나를 목록 없이 넘기면 글자마다 검사하게 되어 거절합니다.
        if isinstance(texts, str) or not texts or not all(text.strip() for text in texts):
            raise EmbeddingError("벡터로 바꿀 글이 없습니다.")
        if any(guard(text) == "MASK" for text in texts):
            raise EmbeddingError("민감정보가 있어 보내지 않았습니다.")
        provider = EMBEDDING_PROVIDERS[settings.provider]
        call = provider.request(
            model=settings.model,
            key=settings.key.get_secret_value(),
            texts=texts,
            kind=kind,
        )
        # 요청마다 새로 만들고 닫습니다. 함께 쓰면 먼저 끝난 요청이 다른 요청의 연결을 끊고,
        # 닫지 않으면 답을 조금씩 흘리는 서버에 보내는 스레드가 계속 묶입니다.
        transport = self.transport or real_transport(settings.ready)
        with httpx.Client(transport=transport, trust_env=False) as client:
            # 준비하는 동안 시간이 다 됐으면 보내지 않습니다.
            if monotonic() >= start + timeout:
                raise EmbeddingError(NO_ANSWER)
            count_daily(settings.daily_limit)
            status: int | str = "transport_error"
            try:
                response = send(client, call, start + timeout)
                status = response.status_code
                if not response.is_success:
                    raise EmbeddingError("임베딩 서비스에 연결할 수 없습니다.")
                vectors = checked(provider.read(response.json()), len(texts))
            except (httpx.HTTPError, TimeoutError):
                raise EmbeddingError(NO_ANSWER) from None
            except (LookupError, TypeError, ValueError, ArithmeticError, RecursionError):
                raise EmbeddingError("임베딩 응답을 확인할 수 없습니다.") from None
            finally:
                logger.info(
                    "embedding provider=%s model=%s count=%d status=%s elapsed_ms=%d",
                    settings.provider,
                    settings.model,
                    len(texts),
                    status,
                    round((monotonic() - start) * 1000),
                )
        return Embedding(settings.model, len(vectors[0]), vectors)


def create_embedder(settings: EmbeddingSettings) -> Embedder | None:
    """켜는 조건이 하나라도 빠지면 None입니다."""
    if not settings.ready:
        return None
    return Embedder(settings)
