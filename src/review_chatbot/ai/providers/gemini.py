from .base import Call, Reply


class GeminiProvider:
    name = "gemini"
    label = "Gemini"
    key_env = "GEMINI_API_KEY"
    default_model = "gemini-3.6-flash"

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
            url=(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            ),
            headers={"x-goog-api-key": key},
            body={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": text}]}],
                "store": False,  # 프로젝트 설정과 관계없이 기록을 끕니다.
                "generationConfig": {
                    "responseFormat": {
                        "text": {"mimeType": "APPLICATION_JSON", "schema": schema}
                    },
                    "thinkingConfig": {"thinkingLevel": level.upper()},
                },
            },
        )

    def read(self, data: dict) -> Reply:
        usage = data.get("usageMetadata") or {}
        # 질문이 차단되면 candidates 없이 promptFeedback만 옵니다.
        candidate = (data.get("candidates") or [{}])[0]
        complete = candidate.get("finishReason") == "STOP"
        # 끝난 답변에도 content나 text가 없을 수 있습니다. 그래도 토큰은 셉니다.
        content = candidate.get("content") or {}
        parts = (content.get("parts") or []) if complete else []
        return Reply(
            text="".join(p.get("text") or "" for p in parts if not p.get("thought")),
            complete=complete,
            input_tokens=int(usage.get("promptTokenCount") or 0),
            output_tokens=int(usage.get("candidatesTokenCount") or 0),
            thinking_tokens=int(usage.get("thoughtsTokenCount") or 0),
        )
