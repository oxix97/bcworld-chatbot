"""Gemini 형식의 요청 만들기와 응답 읽기를 확인합니다. 외부 요청은 없습니다(#228)."""

from review_chatbot.ai.providers import PROVIDERS
from review_chatbot.ai.providers.base import Reply

GEMINI = PROVIDERS["gemini"]


def test_request_keeps_current_gemini_format():
    call = GEMINI.request(
        model="gemini-3.6-flash",
        level="medium",
        key="test-only",
        system="지침",
        text="자료",
        schema_name="Message",
        schema={"type": "object"},
    )
    assert call.url == (
        "https://gemini-test.invalid/v1beta/models/gemini-3.6-flash:generateContent"
    )
    assert call.headers == {"x-goog-api-key": "test-only"}
    assert call.body == {
        "systemInstruction": {"parts": [{"text": "지침"}]},
        "contents": [{"role": "user", "parts": [{"text": "자료"}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": {"type": "object"},
            "thinkingConfig": {"thinkingLevel": "MEDIUM"},
        },
    }


def test_read_skips_thought_parts():
    data = {
        "candidates": [
            {
                "finishReason": "STOP",
                "content": {
                    "parts": [{"thought": True, "text": "생각"}, {"text": "답변"}]
                },
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 10,
            "candidatesTokenCount": 4,
            "thoughtsTokenCount": 2,
        },
    }
    assert GEMINI.read(data) == Reply("답변", True, 10, 4, 2)


def test_cut_off_answer_without_content():
    reply = GEMINI.read(
        {
            "candidates": [{"finishReason": "MAX_TOKENS"}],
            "usageMetadata": {"promptTokenCount": 10},
        }
    )
    assert (reply.complete, reply.text, reply.input_tokens) == (False, "", 10)


def test_blocked_prompt_without_candidates():
    data = {
        "promptFeedback": {"blockReason": "SAFETY"},
        "usageMetadata": {"promptTokenCount": 10, "thoughtsTokenCount": 3},
    }
    assert GEMINI.read(data) == Reply("", False, 10, 0, 3)


def test_missing_usage_counts_as_zero():
    reply = GEMINI.read(
        {"candidates": [{"finishReason": "STOP", "content": {"parts": []}}]}
    )
    assert (reply.input_tokens, reply.output_tokens, reply.thinking_tokens) == (0, 0, 0)


def test_registry_uses_provider_names():
    assert all(name == provider.name for name, provider in PROVIDERS.items())
    assert GEMINI.label == "Gemini"
    assert GEMINI.key_env == "GEMINI_API_KEY"
    assert GEMINI.default_model == "gemini-3.6-flash"
