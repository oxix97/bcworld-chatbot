from typing import Literal

from pydantic import BaseModel, Field


class Draft(BaseModel):
    body: str = Field(min_length=1)
    title: str = ""
    achievement: str = ""
    reason: str = ""


class CompetencyNote(BaseModel):
    reason: str = ""
    comment: str = ""


class Analysis(BaseModel):
    situation: str
    task: str
    team_action: str = ""
    action: str
    result: str
    conflict: bool
    multiple: bool
    reject: bool
    competencies: dict[str, CompetencyNote]
    title: str
    achievement: str
    comment: str
    feedback: str
    goal: str = ""
    actual: str = ""
    unit: str = ""
    cause: str = ""
    response: str = ""
    empty_response: bool = False
    plan: str = ""
    contribution: str = ""


class WorkItem(BaseModel):
    """원문 단위 하나에서 정리한 세부 실적입니다(#289)."""

    number: int
    action: str
    result: str
    team_action: str
    achievement: str
    comment: str
    unfinished: bool


class GoalAnalysis(BaseModel):
    """목표 하나의 원문을 번호마다 정리한 AI의 답입니다(#289)."""

    items: list[WorkItem]
    situation: str
    short_number: int  # 목표 미달을 적은 원문 번호입니다. 없으면 0입니다.
    goal: str
    actual: str
    unit: str
    cause: str
    response: str
    empty_response: bool
    plan: str
    contribution: str
    title: str
    competencies: dict[str, CompetencyNote]
    feedback: str
    conflict: bool
    reject: bool


class ActualValue(BaseModel):
    """목표가 재는 값으로 보이는 실적 하나입니다. 어느 값을 쓸지는 앱과 사용자가 정합니다(#306)."""

    number: int  # 읽은 줄 번호입니다. 답에서 읽었으면 0입니다.
    value: str
    unit: str
    kind: str
    # 무엇을 센 값인지입니다. 이룬 값이 아니면 실적이 맞는지 사용자에게 묻습니다.
    of: Literal["이룬 값", "목표나 계획", "대상이나 정원", "다른 기간", "다른 사람이나 팀"]
    quote: str  # value를 읽은 표현을 그 줄에서 그대로 옮긴 것입니다.


class CardAnalysis(BaseModel):
    """목표 카드의 줄을 번호마다 정리한 AI의 답입니다. 목표값과 판정은 앱이 정합니다(#306)."""

    items: list[WorkItem]
    actuals: list[ActualValue]
    situation: str
    cause: str
    response: str
    empty_response: bool
    plan: str
    contribution: str
    title: str
    competencies: dict[str, CompetencyNote]
    feedback: str
    conflict: bool
    reject: bool


class Message(BaseModel):
    body: str = Field(min_length=1)


class Revision(Message):
    reason: str


class SplitCase(BaseModel):
    title: str = ""
    situation: str = ""
    task: str = ""
    team_action: str = ""
    action: str = ""
    result: str = ""
    goal: str = ""
    actual: str = ""
    unit: str = ""
    cause: str = ""
    response: str = ""
    plan: str = ""
    source_quote: str = ""
    goal_name: str = ""


class SplitResult(BaseModel):
    cases: list[SplitCase]
    reject: bool = False


class GoalDraft(BaseModel):
    """목표 한 줄을 칸으로 나눈 AI의 답입니다(#306)."""

    number: int
    name: str
    baseline: str
    target: str
    unit: str
    quote: str  # target을 읽은 표현을 원문에서 그대로 옮긴 것입니다.
    direction: str
    kind: str
    due: str


class GoalDrafts(BaseModel):
    goals: list[GoalDraft]
    reject: bool


class LinePlace(BaseModel):
    number: int
    # 1부터 목표 번호, 0은 목표 외 업무, -1은 모르겠음입니다.
    goal: int


class LinePlaces(BaseModel):
    """한 일을 줄마다 어느 목표의 일인지 고른 AI의 답입니다(#306)."""

    places: list[LinePlace]


class MemoUnit(BaseModel):
    """메모에서 한 목표 아래에 적은 실적 하나입니다(#289)."""

    name: str = ""  # 미달 문장에 쓸 업무명입니다.
    quote: str  # 사용자가 적은 그대로입니다. 맨 앞 글머리표만 뺍니다.
