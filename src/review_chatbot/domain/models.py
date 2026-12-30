import json
from pathlib import Path
from typing import Literal, get_args
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..ai.schemas import ActualValue, Analysis, MemoUnit, WorkItem
from .enums import Action, Direction, EvidenceSource, GoalKind, Quality, Status

DATA = Path(__file__).resolve().parents[3] / "data"
criteria = json.loads((DATA / "competencies.json").read_text(encoding="utf-8"))
GRADES = json.loads((DATA / "grades.json").read_text(encoding="utf-8"))
P = ["성과 1", "성과 2"]
C = list(criteria["active"])
O = "종합평가"
LEAD_ROLE = "직책자"
WRITING_ROLES = ("팀원", LEAD_ROLE)
Stage = Literal["셀프 평가", "하향 1차", "하향 2차"]
STAGES: tuple[Stage, ...] = get_args(Stage)
SELF_STAGE = STAGES[0]
SECOND_STAGE = STAGES[2]
DOWNWARD_STAGES: tuple[Stage, ...] = STAGES[1:]
UNUSED_SLOT = "사용 안 함"
IMPORT_SLOTS = (*P, UNUSED_SLOT)
# link_all 요청의 key입니다. 특정 항목이 아니라 활성 역량 전체를 대상으로 합니다(#39).
ALL_COMPETENCIES = "역량 전체"
# goal 요청의 source입니다. 연초 목표에 없던 업무라는 표시입니다(#242).
OFF_GOAL = "목표 외 업무"
GOAL_NAME_MAX = 100
GOAL_TEXT_MAX = 200
MAX_GOALS = 5
# 어느 목표의 일인지 사용자가 골라야 하는 줄의 자리입니다(#306).
ASK_PLACE = "확인"
ID_MAX = 100
LINE_TEXT_MAX = 1000
# 한 성과에 묶을 수 있는 업무 수입니다(대표 업무 포함, #242).
WORKS_MAX = 3


def grade_label(key: str, code: str | None, *, fallback: str = "미선택") -> str:
    if key in C and code == "D":
        return "개선필요"
    return GRADES.get(code, fallback)


class Model(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="forbid")


class UserContext(Model):
    department: str
    role: str
    # 평가 단계입니다. 하향 단계의 사례는 평가자가 관찰한 피평가자의 업무로 다루며,
    # 피평가자는 "피평가자"로만 부르고 이름·사번 같은 식별정보 필드는 두지 않습니다.
    evaluation_type: Stage


class Listed(Model):
    """화면이 목록 전체를 보내는 항목입니다. id가 비었으면 새 항목입니다(#306)."""

    # 화면에서 공백만 남긴 칸은 빈 칸입니다.
    model_config = ConfigDict(str_strip_whitespace=True)

    id: str = Field(default="", max_length=ID_MAX, validate_default=True)

    @field_validator("id")
    @classmethod
    def _new_id(cls, value: str) -> str:
        return value or uuid4().hex


class Goal(Listed):
    """목표 하나입니다. 업무(Experience)와 섞지 않고, 목표는 업무를 모릅니다(#306)."""

    text: str = Field(default="", max_length=GOAL_TEXT_MAX)
    name: str = Field(max_length=GOAL_NAME_MAX)
    baseline: str = Field(default="", max_length=GOAL_TEXT_MAX)
    target: str = Field(default="", max_length=GOAL_TEXT_MAX)
    unit: str = Field(default="", max_length=GOAL_TEXT_MAX)
    direction: Direction = "이상"
    # 원문에 방향이 없어 앱이 짐작했습니다.
    guessed: bool = False
    kind: GoalKind = "도달할 값"
    due: str = Field(default="", max_length=GOAL_TEXT_MAX)


class WorkLine(Listed):
    """사용자가 적은 한 일 한 줄입니다(#306)."""

    text: str = Field(min_length=1, max_length=LINE_TEXT_MAX)
    # 목표 id, OFF_GOAL, UNUSED_SLOT, ASK_PLACE 가운데 하나입니다.
    place: str = Field(max_length=ID_MAX)
    periods: str = Field(default="", max_length=GOAL_TEXT_MAX)


class Experience(Model):
    id: str = Field(default_factory=lambda: uuid4().hex)
    title: str = ""
    situation: str = ""
    task: str = ""
    team_action: str = ""
    action: str = ""
    result: str = ""
    goal: str = ""
    actual: str = ""
    unit: str = ""
    # 비어 있으면 높을수록 좋은 목표로 봅니다(#305).
    direction: Direction | Literal[""] = ""
    cause: str = ""
    response: str = ""
    empty_response: bool = False
    plan: str = ""
    # 연결 목표의 이름입니다. 목표 수치는 goal에 둡니다. 이름은 문안의 근거로 쓰지 않습니다(#242).
    goal_name: str = ""
    off_goal: bool = False
    # 목표 목록에서 만든 업무의 목표 id나 OFF_GOAL입니다. 다른 업무는 비어 있습니다(#306).
    goal_id: str = ""
    contribution: str = ""
    source_quote: str = ""
    asked: list[str] = Field(default_factory=list, max_length=3)
    revision: int = 0
    conflict: bool = False
    evidence_sources: dict[str, EvidenceSource] = Field(default_factory=dict)
    analysis: Analysis | None = Field(default=None, exclude=True)
    # AI가 쓴 글과 대조할 사용자의 글입니다. unread는 받았지만 초안에 반영하지 못한 답입니다.
    # 응답과 로그에 넣지 않습니다(#231).
    said: list[str] = Field(default_factory=list, exclude=True)
    unread: list[str] = Field(default_factory=list, exclude=True)
    # 메모의 목표 아래에 적은 원문입니다. 비어 있지 않으면 목표 단위 성과입니다(#289).
    # 이때 said는 [*원문 단위(번호 순서), 기간, *답]입니다.
    memo_units: list[MemoUnit] = Field(default_factory=list, exclude=True)
    # AI가 준 번호 그대로입니다. 읽을 때는 goal_items.used를 씁니다.
    items: list[WorkItem] = Field(default_factory=list, exclude=True)
    # 목표 미달을 적은 원문 번호입니다. 없으면 0입니다. 목표 카드에서는 실적을 읽은 줄 번호입니다.
    short_number: int = Field(default=0, exclude=True)
    # 목표 카드의 칸입니다(#306). 목표값은 목표 목록에서 채우고 AI의 답으로 바꾸지 않습니다.
    goal_kind: GoalKind = Field(default="도달할 값", exclude=True)
    # 원문에 있는 것을 확인한 실적 후보입니다. 하나일 때만 actual에 채웁니다.
    actuals: list[ActualValue] = Field(default_factory=list, exclude=True)
    actual_by_user: bool = Field(default=False, exclude=True)
    # 사용자의 확인을 기다리는 값입니다. 하나라도 참이면 판정하지 않습니다.
    goal_guessed: bool = Field(default=False, exclude=True)
    actual_guessed: bool = Field(default=False, exclude=True)
    # 사용자가 적은 '목표 달성'을 초안에서 뺐습니다.
    claim_dropped: bool = Field(default=False, exclude=True)
    # Mock이 읽은 본인의 맡은 업무 문장입니다. 값은 목표 미달 문장의 업무 이름으로 쓰는지입니다(#268).
    duties: dict[str, bool] = Field(default_factory=dict, exclude=True)

    @property
    def facts(self):
        parts = [
            part.strip()
            for part in (
                self.team_action,
                self.action,
                self.result,
                self.cause,
                self.response,
                self.plan,
            )
            if part.strip()
        ]
        return " ".join(
            part if part[-1] in ".!?" else f"{part}." for part in parts
        )


class Feedback(Model):
    evidence: str = ""
    suggestion: str = ""


class Turn(Model):
    message: str
    action: Action
    reply: str
    # 물은 항목입니다(asked의 값). 판정이 바뀌어 질문을 거둘 때 씁니다(#306).
    gap: str = Field(default="", exclude=True)


class Entry(Model):
    source: str = ""
    body: str = ""
    proposal: str = ""
    edited: bool = False
    status: Status = "EDITING"
    quality: Quality = "EMPTY"
    grade: Literal["S", "A", "B", "C", "D"] | None = None
    turns: list[Turn] = []
    feedback: Feedback = Feedback()


class Performance(Entry):
    # 같은 목표로 함께 묶은 업무 ID입니다. 대표 업무는 source에 둡니다(#242).
    extras: list[str] = []
    title: str = ""
    achievement: str = ""
    goal_id: str = ""


class Competency(Entry):
    criteria_version: str = criteria["version"]


class Overall(Entry):
    sources: list[str] = []


def _empty_entries() -> dict[str, Performance | Competency | Overall]:
    return {
        **{k: Performance() for k in P},
        **{k: Competency() for k in C},
        O: Overall(),
    }


class Review(Model):
    id: str = Field(default_factory=lambda: uuid4().hex)
    user: UserContext = Field(
        default_factory=lambda: UserContext.model_validate_json(
            (DATA / "user.json").read_text(encoding="utf-8")
        )
    )
    experiences: dict[str, Experience] = {}
    import_ids: list[str] = Field(default_factory=list)
    entries: dict[str, Performance | Competency | Overall] = Field(
        default_factory=_empty_entries
    )
    # 하향 2차에서 참고 자료로만 받는 1차 의견입니다(시연에서는 가상 입력).
    # 근거 사례(experiences)가 아니므로 생성 문안의 근거로 쓰지 않습니다.
    reference: str = ""
    goals: list[Goal] = []
    lines: list[WorkLine] = []

    @property
    def slots(self) -> list[str]:
        """성과 항목의 이름입니다. 목표가 없으면 P와 같습니다(#306)."""
        return [k for k, e in self.entries.items() if isinstance(e, Performance)]

    @property
    def uses_goals(self) -> bool:
        return bool(self.goals or self.lines)

    @property
    def role_change_allowed(self):
        return not (self.uses_goals or self.experiences or self.reference) and not any(
            e.source
            or e.turns
            or e.body
            or e.proposal
            or e.grade is not None
            or e.status != "EDITING"
            for e in self.entries.values()
        )

    @property
    def count(self):
        return sum(self.entries[k].status == "CONFIRMED" for k in C)
