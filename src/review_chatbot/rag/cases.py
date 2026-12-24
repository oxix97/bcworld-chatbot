"""AI가 표현을 참고할 가상 사례입니다. 사람이 승인한 것만 씁니다(#233)."""

import datetime as dt
import hashlib
import re
from pathlib import Path
from typing import Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from ..domain.models import DATA, LEAD_ROLE, SELF_STAGE, C

CASES = DATA / "rag" / "cases.jsonl"


class CaseError(ValueError):
    pass


def fingerprint(id: str, role: str, stage: str, competency: str, content: str) -> str:
    """승인한 사례가 그 뒤에 바뀌었는지 알아보는 값입니다."""
    text = f"{id}\n{role}\n{stage}\n{competency}\n{content}"
    return hashlib.sha256(text.encode()).hexdigest()


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["미승인", "승인", "반려"]
    # 실명은 적지 않습니다.
    reviewer: Literal["사용자", "PM", "인사 담당"] | None = None
    date: dt.date | None = None
    sha256: str | None = None

    @field_validator("date", mode="before")
    @classmethod
    def written_date(cls, value: object) -> object:
        if value is not None and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", str(value)):
            raise ValueError("검수일은 YYYY-MM-DD로 적으세요.")
        return value

    @field_validator("date")
    @classmethod
    def past_date(cls, value: dt.date | None) -> dt.date | None:
        # 시간대가 다른 CI에서 오늘 날짜를 거절하지 않도록 하루를 더 봅니다.
        if value and value > dt.date.today() + dt.timedelta(days=1):
            raise ValueError("검수일이 오늘보다 뒤입니다.")
        return value


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Z]{2}-(SELF-[ML]|DOWN)-[0-9]{2}$")
    role: Literal["팀원", "직책자"]
    stage: Literal["셀프 평가", "하향 1차"]
    competency: str
    content: str = Field(pattern=r"\w")
    review: Review

    @model_validator(mode="after")
    def check(self) -> "Case":
        review = self.review
        if self.competency not in C:
            raise ValueError("앱에 없는 역량입니다.")
        if self.stage != SELF_STAGE and self.role != LEAD_ROLE:
            raise ValueError("하향 평가는 직책자만 씁니다.")
        if review.status == "미승인" and (review.reviewer or review.date or review.sha256):
            raise ValueError("미승인 사례에 검수 기록이 있습니다.")
        if review.status != "미승인" and not (review.reviewer and review.date):
            raise ValueError("검수자 구분과 검수일이 필요합니다.")
        if review.status == "승인" and review.sha256 != fingerprint(
            self.id, self.role, self.stage, self.competency, self.content
        ):
            raise ValueError("승인한 뒤 사례가 바뀌었습니다. 다시 검수하세요.")
        return self


def load_cases(path: Path = CASES) -> list[Case]:
    """하나라도 잘못되면 전체를 거절합니다. 오류에 본문은 싣지 않습니다."""
    cases: list[Case] = []
    seen: set[str] = set()
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            case = Case.model_validate_json(line)
        except ValidationError as error:
            first = error.errors(include_input=False, include_url=False)[0]
            field = ".".join(str(part) for part in first["loc"]) or "내용"
            reason = "형식이 잘못됐습니다."
            if first["type"] == "value_error":
                reason = str(first["ctx"]["error"])
            elif first["type"] == "extra_forbidden":
                # 칸 이름 자리에 글이 잘못 들어갔을 수 있어 이름을 보여 주지 않습니다.
                field = "내용"
                reason = "모르는 칸이 있습니다."
            raise CaseError(f"{number}번째 줄의 {field}: {reason}") from None
        keys = {case.id, re.sub(r"[\W_]", "", normalize("NFC", case.content))}
        if keys & seen:
            raise CaseError(f"{number}번째 줄({case.id})의 ID나 본문이 앞의 사례와 겹칩니다.")
        seen |= keys
        cases.append(case)
    return cases


def approved(cases: list[Case]) -> list[Case]:
    return [case for case in cases if case.review.status == "승인"]
