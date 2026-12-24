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


FAKES = (OpenAIFake(),)
