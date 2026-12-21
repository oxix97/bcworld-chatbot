from pydantic import BaseModel, Field


class Draft(BaseModel):
    body: str = Field(min_length=1)
    title: str = ""
    achievement: str = ""
    reason: str = ""


class Analysis(BaseModel):
    situation: str
    task: str
    action: str
    result: str
    conflict: bool
    multiple: bool
    reject: bool
    problem: str
    expertise: str
    title: str
    achievement: str
    comment: str
    problem_comment: str
    expertise_comment: str
    feedback: str
    goal: str = ""
    actual: str = ""
    unit: str = ""
    cause: str = ""
    response: str = ""
    empty_response: bool = False
    plan: str = ""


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


class SplitResult(BaseModel):
    cases: list[SplitCase]
    reject: bool = False
