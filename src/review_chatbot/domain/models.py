import json
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ..ai.schemas import Analysis
from .enums import Action, EvidenceSource, Quality, Status

DATA = Path(__file__).resolve().parents[3] / "data"
criteria = json.loads((DATA / "competencies.json").read_text())
GRADES = json.loads((DATA / "grades.json").read_text())
P = ["성과 1", "성과 2"]
C = list(criteria["active"])
O = "종합평가"
WRITING_ROLES = ("팀원", "직책자")
UNUSED_SLOT = "사용 안 함"
IMPORT_SLOTS = (*P, UNUSED_SLOT)


def grade_label(key: str, code: str | None, *, fallback: str = "미선택") -> str:
    if key in C and code == "D":
        return "개선필요"
    return GRADES.get(code, fallback)


class Model(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="forbid")


class UserContext(Model):
    department: str
    role: str
    evaluation_type: str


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
    cause: str = ""
    response: str = ""
    empty_response: bool = False
    plan: str = ""
    source_quote: str = ""
    asked: list[str] = Field(default_factory=list, max_length=3)
    revision: int = 0
    conflict: bool = False
    evidence_sources: dict[str, EvidenceSource] = Field(default_factory=dict)
    analysis: Analysis | None = Field(default=None, exclude=True)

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
    title: str = ""
    achievement: str = ""


class Competency(Entry):
    criteria_version: str = criteria["version"]


class Overall(Entry):
    sources: list[str] = []


class Review(Model):
    id: str = Field(default_factory=lambda: uuid4().hex)
    user: UserContext = Field(
        default_factory=lambda: UserContext.model_validate_json(
            (DATA / "user.json").read_text()
        )
    )
    experiences: dict[str, Experience] = {}
    import_ids: list[str] = Field(default_factory=list)
    entries: dict[str, Performance | Competency | Overall] = Field(
        default_factory=lambda: {
            **{k: Performance() for k in P},
            **{k: Competency() for k in C},
            O: Overall(),
        }
    )

    @property
    def role_change_allowed(self):
        return not self.experiences and not any(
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
