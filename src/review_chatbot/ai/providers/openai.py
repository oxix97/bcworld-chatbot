from .base import Call, Reply


class OpenAIProvider:
    name = "openai"
    label = "OpenAI"
    key_env = "OPENAI_API_KEY"
    default_model = "gpt-6.1-terra"

    def request(
        self,
        *,
        model: str,
        level: str,
        key: str,
        system: str,
        text: str,
        schema_name: str,
        schema: dict[str, object],
    ) -> Call:
        return Call(
            url="https://api.openai.com/v1/responses",
            headers={"Authorization": f"Bearer {key}"},
            body={
                "model": model,
                "instructions": system,
                "input": text,
                # OpenAI에는 minimal이 없어 가장 낮은 none으로 보냅니다.
                "reasoning": {"effort": "none" if level == "minimal" else level},
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": schema_name,
                        "strict": True,
                        "schema": schema,
                    }
                },
                "store": False,  # 비우면 OpenAI가 응답을 30일 동안 저장합니다.
            },
        )

    def read(self, data: dict) -> Reply:
        # 실패한 응답은 output이 비어 올 수 있습니다. 그래도 토큰은 셉니다.
        content = [
            part
            for item in data.get("output") or []
            # 중간 메모(commentary)가 섞이면 최종 답의 JSON을 읽지 못합니다.
            if item["type"] == "message" and item.get("phase") != "commentary"
            for part in item["content"]
        ]
        complete = data["status"] == "completed" and not any(
            part["type"] == "refusal" for part in content
        )
        usage = data.get("usage") or {}
        details = usage.get("output_tokens_details") or {}
        thinking = int(details.get("reasoning_tokens") or 0)
        return Reply(
            text="".join(p["text"] for p in content if p["type"] == "output_text")
            if complete
            else "",
            complete=complete,
            input_tokens=int(usage.get("input_tokens") or 0),
            # 출력 토큰에 추론이 들어 있어 뺍니다.
            output_tokens=int(usage.get("output_tokens") or 0) - thinking,
            thinking_tokens=thinking,
        )
