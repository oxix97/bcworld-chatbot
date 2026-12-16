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


class Message(BaseModel):
    body: str = Field(min_length=1)


class Revision(Message):
    reason: str
