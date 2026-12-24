"""같은 앱 규칙을 여러 제공자 형식으로 시험하는 도구입니다. 외부 요청은 없습니다(#228)."""

import json
from dataclasses import dataclass

import httpx

from review_chatbot.ai.providers import PROVIDERS
from review_chatbot.ai.providers.base import Provider


@dataclass(frozen=True)
class Sent:
    model: str
    level: str
    system: str
    text: str
    schema: dict


class GeminiFake:
    provider: Provider = PROVIDERS["gemini"]

    def answer(self, obj):
        parts = [{"thought": True, "text": "hidden"}, {"text": json.dumps(obj)}]
        return httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "STOP", "content": {"parts": parts}}],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 4,
                    "thoughtsTokenCount": 2,
                },
            },
        )

    def cut_off(self):
        return httpx.Response(
            200,
            json={
                "candidates": [{"finishReason": "MAX_TOKENS"}],
                "usageMetadata": {
                    "promptTokenCount": 10,
                    "candidatesTokenCount": 4,
                    "thoughtsTokenCount": 2,
                },
            },
        )

    def sent(self, req):
        body = json.loads(req.content)
        config = body["generationConfig"]
        return Sent(
            model=req.url.path.split("/")[-1].split(":")[0],
            level=config["thinkingConfig"]["thinkingLevel"].lower(),
            system=body["systemInstruction"]["parts"][0]["text"],
            text=body["contents"][0]["parts"][0]["text"],
            schema=config["responseFormat"]["text"]["schema"],
        )


class OpenAIFake:
    provider: Provider = PROVIDERS["openai"]

    def answer(self, obj):
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {
                        "type": "reasoning",
                        "summary": [{"type": "summary_text", "text": "hidden"}],
                    },
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": json.dumps(obj)}],
                    },
                ],
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 6,
                    "output_tokens_details": {"reasoning_tokens": 2},
                },
            },
        )

    def cut_off(self):
        return httpx.Response(
            200,
            json={
                "status": "incomplete",
                "output": [],
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 6,
                    "output_tokens_details": {"reasoning_tokens": 2},
                },
            },
        )

    def sent(self, req):
        body = json.loads(req.content)
        return Sent(
            model=body["model"],
            level=body["reasoning"]["effort"],
            system=body["instructions"],
            text=body["input"],
            schema=body["text"]["format"]["schema"],
        )


FAKES = (GeminiFake(), OpenAIFake())
