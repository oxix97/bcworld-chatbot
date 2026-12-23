"""시험용 제공자의 요청·응답 형식과 제공자 설정을 확인합니다. 외부 요청은 없습니다(#228)."""

import pytest
from fastapi.testclient import TestClient
from provider_fakes import GptShapeProvider

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import create_client
from review_chatbot.ai.providers.base import Reply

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


def test_config(monkeypatch):
    assert create_client(Settings()).__class__.__name__ == "MockAIClient"
    monkeypatch.setattr(api, "settings", Settings(provider="gemini"))
    result = TestClient(api.app).get("/api/review")
    assert result.status_code == 200
    assert result.json()["provider"] == "mock"
    assert result.json()["model"] == "Mock AI"
    assert result.json()["level"] is None


def test_gpt_shape_request():
    call = GptShapeProvider().request(
        model="gpt-shape-model",
        level="medium",
        key="test-only",
        system="지침",
        text="자료",
        schema_name="Message",
        schema={"type": "object"},
    )
    assert call.url == "https://gpt-shape-test.invalid/v1/responses"
    assert call.headers == {"Authorization": "Bearer test-only"}
    assert call.body == {
        "model": "gpt-shape-model",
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
def test_gpt_shape_reads_message_only(position):
    output = [ANSWER]
    output.insert(position, REASONING)
    reply = GptShapeProvider().read({"status": "completed", "output": output})
    assert (reply.text, reply.complete) == ("답변", True)


def test_gpt_shape_subtracts_reasoning_tokens():
    reply = GptShapeProvider().read(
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
def test_gpt_shape_reads_null_usage(usage, status, output, text, complete):
    reply = GptShapeProvider().read(
        {"status": status, "output": output, "usage": usage}
    )
    assert reply == Reply(text, complete, 0, 0, 0)


@pytest.mark.parametrize(
    "data",
    [
        {"status": "incomplete", "output": []},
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
def test_gpt_shape_incomplete(data):
    reply = GptShapeProvider().read(data)
    assert (reply.complete, reply.text) == (False, "")
