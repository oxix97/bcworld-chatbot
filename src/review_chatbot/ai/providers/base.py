"""제공자 파일이 맡는 일: 요청을 만들고 응답을 읽습니다. 전송과 안내 문구는 공통 클라이언트가 맡습니다."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Call:
    url: str
    headers: dict[str, str]
    body: dict[str, object]


@dataclass(frozen=True)
class Reply:
    text: str
    complete: bool  # 잘리거나 거절되면 False
    input_tokens: int = 0
    output_tokens: int = 0  # 추론을 뺀 값
    thinking_tokens: int = 0


class Provider(Protocol):
    name: str
    label: str
    key_env: str
    default_model: str

    def request(
        self,
        *,
        model: str,
        level: str,
        key: str,
        system: str,
        text: str,
        schema_name: str,
        schema: dict[str, object],
    ) -> Call: ...

    def read(self, data: dict) -> Reply: ...
