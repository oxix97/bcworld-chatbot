"""같은 앱 규칙을 여러 제공자 형식으로 시험하는 도구입니다. 외부 요청은 없고 앱에는 등록하지 않습니다(#228)."""

import json
from dataclasses import dataclass

import httpx

from review_chatbot.ai.providers import PROVIDERS
from review_chatbot.ai.providers.base import Call, Provider, Reply


class GptShapeProvider:
    """OpenAI Responses API 문서의 요청·응답 형식을 따릅니다."""

    name = "gpt-shape"
    label = "GPT 형식(시험용)"
    key_env = "GPT_SHAPE_API_KEY"
    default_model = "gpt-shape-model"

    def request(self, *, model, level, key, system, text, schema_name, schema):
        return Call(
            url="https://gpt-shape-test.invalid/v1/responses",
            headers={"Authorization": f"Bearer {key}"},
            body={
                "model": model,
                "instructions": system,
                "input": text,
                "reasoning": {"effort": level},
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "strict": True,
                        "schema": schema,
                    }
                },
                "store": False,
            },
        )

    def read(self, data):
        content = [
            part
            for item in data["output"]
            if item["type"] == "message"
            for part in item["content"]
        ]
        complete = data["status"] == "completed" and not any(
            part["type"] == "refusal" for part in content
        )
        usage = data.get("usage") or {}
        details = usage.get("output_tokens_details") or {}
        thinking = details.get("reasoning_tokens", 0)
        return Reply(
            text="".join(p["text"] for p in content if p["type"] == "output_text")
            if complete
            else "",
            complete=complete,
            input_tokens=usage.get("input_tokens", 0),
            # 출력 토큰에 추론이 들어 있어 뺍니다.
            output_tokens=usage.get("output_tokens", 0) - thinking,
            thinking_tokens=thinking,
        )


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


class GptShapeFake:
    provider: Provider = GptShapeProvider()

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


FAKES = (GeminiFake(), GptShapeFake())
