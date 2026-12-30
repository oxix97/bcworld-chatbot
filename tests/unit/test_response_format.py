"""여러 AI 제공자가 함께 받을 수 있는 응답 형식인지 확인합니다(#228)."""

import json

import pytest

from review_chatbot.ai.response_format import read_answer, wire_schema
from review_chatbot.ai.schemas import (
    Analysis,
    CompetencyNote,
    GoalDrafts,
    LinePlaces,
    Message,
    Revision,
    SplitCase,
    SplitResult,
)
from review_chatbot.domain.models import C

FORMATS = (Analysis, SplitResult, Message, Revision, GoalDrafts, LinePlaces)


def nodes(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from nodes(value)
    elif isinstance(node, list):
        for value in node:
            yield from nodes(value)


def item(name, reason="근거", comment="문안"):
    return {"name": name, "reason": reason, "comment": comment}


def answer(competencies):
    return json.dumps(
        {
            "situation": "가상 결산",
            "task": "",
            "action": "원인을 분석했습니다.",
            "result": "",
            "conflict": False,
            "multiple": False,
            "reject": False,
            "competencies": competencies,
            "title": "",
            "achievement": "",
            "comment": "",
            "feedback": "",
        }
    )


@pytest.mark.parametrize("model", FORMATS)
def test_wire_schema_follows_common_rules(model):
    schema = wire_schema(model)
    assert set(schema["properties"]) == set(model.model_fields)
    for node in nodes(schema):
        assert not {"default", "minLength"} & set(node)
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert node["required"] == list(node["properties"])


def test_split_case_keeps_every_field():
    case = wire_schema(SplitResult)["$defs"]["SplitCase"]
    assert set(case["properties"]) == set(SplitCase.model_fields)


def test_competencies_are_sent_as_named_list():
    schema = wire_schema(Analysis)
    competencies = schema["properties"]["competencies"]
    assert competencies["type"] == "array"
    assert list(competencies["items"]["properties"]) == ["name", "reason", "comment"]
    assert competencies["items"]["properties"]["name"]["enum"] == C
    assert "CompetencyNote" not in schema.get("$defs", {})


def test_empty_definitions_are_not_sent():
    assert "$defs" not in wire_schema(Analysis)
    assert "$defs" in wire_schema(SplitResult)


def test_every_competency_round_trips():
    notes = read_answer(
        answer([item(k, f"{k} 근거", f"{k} 문안") for k in C]), Analysis
    ).competencies
    assert len(notes) == 7
    assert notes == {
        k: CompetencyNote(reason=f"{k} 근거", comment=f"{k} 문안") for k in C
    }


@pytest.mark.parametrize("count", [1, 2])
def test_unknown_competencies_are_dropped(count):
    result = read_answer(answer([item("없는역량")] * count + [item(C[2])]), Analysis)
    assert list(result.competencies) == [C[2]]


def test_empty_list_is_allowed():
    assert read_answer(answer([]), Analysis).competencies == {}


@pytest.mark.parametrize(
    "competencies",
    [
        [item(C[0]), item(C[0])],
        {C[0]: {"reason": "", "comment": ""}},
        [{"name": C[0], "reason": "근거"}],
        [item(C[0], reason=1)],
    ],
)
def test_unreadable_answer_is_rejected(competencies):
    with pytest.raises(ValueError):
        read_answer(answer(competencies), Analysis)


@pytest.mark.parametrize("text", ["가상", "[]", "{}"])
def test_broken_text_is_rejected(text):
    with pytest.raises(ValueError):
        read_answer(text, Analysis)


def test_blank_body_is_rejected():
    with pytest.raises(ValueError):
        read_answer('{"body": ""}', Message)
