"""OpenAI의 요청·응답 형식을 확인합니다. 외부 요청은 없습니다(#246)."""

import pytest

from review_chatbot.ai.providers import PROVIDERS
from review_chatbot.ai.providers.base import Reply

OPENAI = PROVIDERS["openai"]
ANSWER = {
    "type": "message",
    "content": [
        {"type": "output_text", "text": "답"},
        {"type": "output_text", "text": "변"},
    ],
}
REASONING = {
    "type": "reasoning",
    "summary": [{"type": "summary_text", "text": "숨은 추론"}],
}


def test_request_keeps_openai_format():
    call = OPENAI.request(
        model="gpt-6.1-terra",
        level="medium",
        key="test-only",
        system="지침",
        text="자료",
        schema_name="Message",
        schema={"type": "object"},
    )
    assert call.url == "https://api.openai.com/v1/responses"
    assert call.headers == {"Authorization": "Bearer test-only"}
    assert call.body == {
        "model": "gpt-6.1-terra",
        "instructions": "지침",
        "input": "자료",
        "reasoning": {"effort": "medium"},
        "text": {
            "format": {
                "type": "json_schema",
                "name": "Message",
                "strict": True,
                "schema": {"type": "object"},
            }
        },
        "store": False,
    }


@pytest.mark.parametrize("position", [0, 1])
def test_reads_message_only(position):
    output = [ANSWER]
    output.insert(position, REASONING)
    reply = OPENAI.read({"status": "completed", "output": output})
    assert (reply.text, reply.complete) == ("답변", True)


@pytest.mark.parametrize(
    "phase",
    [{"phase": "final_answer"}, {"phase": None}, {}],
    ids=["final_answer", "null", "missing"],
)
def test_skips_commentary_message(phase):
    memo = {
        "type": "message",
        "phase": "commentary",
        "content": [{"type": "output_text", "text": "중간 메모"}],
    }
    reply = OPENAI.read({"status": "completed", "output": [memo, {**ANSWER, **phase}]})
    assert (reply.text, reply.complete) == ("답변", True)


def test_subtracts_reasoning_tokens():
    reply = OPENAI.read(
        {
            "status": "completed",
            "output": [ANSWER],
            "usage": {
                "input_tokens": 81,
                "output_tokens": 1035,
                "output_tokens_details": {"reasoning_tokens": 832},
            },
        }
    )
    assert (reply.input_tokens, reply.output_tokens, reply.thinking_tokens) == (
        81,
        203,
        832,
    )


@pytest.mark.parametrize(
    "usage",
    [None, {"input_tokens": 0, "output_tokens": 0, "output_tokens_details": None}],
)
@pytest.mark.parametrize(
    "status,output,text,complete",
    [("completed", [ANSWER], "답변", True), ("incomplete", [], "", False)],
)
def test_reads_null_usage(usage, status, output, text, complete):
    reply = OPENAI.read({"status": status, "output": output, "usage": usage})
    assert reply == Reply(text, complete, 0, 0, 0)


@pytest.mark.parametrize(
    "data",
    [
        {"status": "incomplete", "output": []},
        {"status": "failed", "output": [], "error": {"code": "server_error"}},
        {
            "status": "completed",
            "output": [
                {
                    "type": "message",
                    "content": [{"type": "refusal", "refusal": "거절"}],
                }
            ],
        },
    ],
)
def test_unfinished_answer(data):
    reply = OPENAI.read(data)
    assert (reply.complete, reply.text) == (False, "")


@pytest.mark.parametrize(
    "level,effort",
    [("minimal", "none"), ("low", "low"), ("medium", "medium"), ("high", "high")],
)
def test_every_level_has_an_openai_value(level, effort):
    call = OPENAI.request(
        model="gpt-6.1-terra",
        level=level,
        key="test-only",
        system="",
        text="",
        schema_name="Message",
        schema={},
    )
    assert call.body["reasoning"] == {"effort": effort}


def test_registered_values():
    assert list(PROVIDERS) == ["openai"]
    assert all(name == provider.name for name, provider in PROVIDERS.items())
    assert (OPENAI.label, OPENAI.key_env) == ("OpenAI", "OPENAI_API_KEY")
    assert OPENAI.default_model == "gpt-6.1-terra"


@pytest.mark.parametrize(
    "empty,expected",
    [
        ("input_tokens", (0, 203, 832)),
        ("reasoning_tokens", (81, 1035, 0)),
    ],
)
def test_null_tokens_count_as_zero(empty, expected):
    usage = {"input_tokens": 81, "output_tokens": 1035}
    details = {"reasoning_tokens": 832}
    (details if empty in details else usage)[empty] = None
    reply = OPENAI.read(
        {
            "status": "completed",
            "output": [ANSWER],
            "usage": {**usage, "output_tokens_details": details},
        }
    )
    assert reply == Reply("답변", True, *expected)


def test_null_output_tokens_count_as_zero():
    usage = {
        "input_tokens": 81,
        "output_tokens": None,
        "output_tokens_details": {"reasoning_tokens": 0},
    }
    reply = OPENAI.read({"status": "completed", "output": [ANSWER], "usage": usage})
    assert reply == Reply("답변", True, 81, 0, 0)


@pytest.mark.parametrize("output", [[], [{"type": "message", "content": []}]])
def test_finished_answer_without_text_still_counts_tokens(output):
    usage = {
        "input_tokens": 10,
        "output_tokens": 6,
        "output_tokens_details": {"reasoning_tokens": 2},
    }
    data = {"status": "completed", "output": output, "usage": usage}
    assert OPENAI.read(data) == Reply("", True, 10, 4, 2)


def test_failed_answer_without_output_still_counts_tokens():
    data = {"status": "failed", "output": None, "usage": {"input_tokens": 81}}
    assert OPENAI.read(data) == Reply("", False, 81, 0, 0)
