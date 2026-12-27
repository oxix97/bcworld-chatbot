"""임베딩 제공자가 맡는 일: 요청을 만들고 응답을 읽습니다. 전송과 검사는 embedder.py가 맡습니다."""

from typing import Literal, Protocol

from ..ai.providers.base import Call

Kind = Literal["query", "case"]


class EmbeddingProvider(Protocol):
    name: str
    key_env: str

    def request(self, *, model: str, key: str, texts: list[str], kind: Kind) -> Call:
        """검색어와 사례에 다른 앞말이 필요한 제공자는 여기에서만 붙입니다."""
        ...

    def read(self, data: dict) -> list[tuple[int, list[float]]]:
        """(보낸 순서, 벡터) 목록을 돌려줍니다."""
        ...


class OpenAIEmbedding:
    name = "openai"
    key_env = "OPENAI_API_KEY"

    def request(self, *, model: str, key: str, texts: list[str], kind: Kind) -> Call:
        return Call(
            url="https://api.openai.com/v1/embeddings",
            headers={"Authorization": f"Bearer {key}"},
            body={"model": model, "input": texts, "encoding_format": "float"},
        )

    def read(self, data: dict) -> list[tuple[int, list[float]]]:
        return [(item["index"], item["embedding"]) for item in data["data"]]


EMBEDDING_PROVIDERS: dict[str, EmbeddingProvider] = {
    p.name: p for p in (OpenAIEmbedding(),)
}
