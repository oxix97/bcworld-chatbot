import os
from pathlib import Path
from typing import Literal, Self

from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from .mock import MockAIClient
from .providers import PROVIDERS

# 대문자가 섞인 API 키를 이 칸에 잘못 넣으면 거절합니다.
MODEL_NAME = r"^[a-z0-9._-]*$"


class Settings(BaseModel):
    # 키를 다른 칸에 잘못 넣어도 오류에 값이 나오지 않게 합니다.
    model_config = ConfigDict(hide_input_in_errors=True)

    live: bool = False
    provider: str = "mock"
    key: SecretStr = SecretStr("")
    model: str = Field(default="", pattern=MODEL_NAME)
    fallback: str = Field(default="", pattern=MODEL_NAME)
    level: Literal["minimal", "low", "medium", "high"] = "medium"
    timeout: float = Field(default=20, gt=0, le=120)
    retries: int = Field(default=2, ge=0, le=3)
    session_limit: int = Field(default=40, ge=1)
    daily_limit: int = Field(default=500, ge=1)

    @field_validator("provider")
    @classmethod
    def known_provider(cls, value: str) -> str:
        if value != "mock" and value not in PROVIDERS:
            raise ValueError("등록되지 않은 AI 제공자입니다.")
        return value

    @model_validator(mode="after")
    def fill_default_model(self) -> Self:
        if not self.model and self.provider in PROVIDERS:
            self.model = PROVIDERS[self.provider].default_model
        return self

    @property
    def missing(self) -> list[str]:
        if self.provider == "mock":
            return ["AI_PROVIDER"]
        if not self.key.get_secret_value():
            return [PROVIDERS[self.provider].key_env]
        return []

    @property
    def live_ready(self) -> bool:
        return self.live and not self.missing

    @classmethod
    def load(cls):
        env = {
            **dotenv_values(
                Path(__file__).resolve().parents[3] / ".env", interpolate=False
            ),
            **os.environ,
        }
        names = {
            "live": "AI_LIVE",
            "provider": "AI_PROVIDER",
            "model": "AI_MODEL",
            "fallback": "AI_FALLBACK_MODEL",
            "level": "AI_THINKING_LEVEL",
            "timeout": "AI_TIMEOUT_SECONDS",
            "retries": "AI_MAX_RETRIES",
            "session_limit": "AI_SESSION_LIMIT",
            "daily_limit": "AI_DAILY_LIMIT",
        }
        selected = PROVIDERS.get((env.get("AI_PROVIDER") or "").strip())
        if selected:
            names["key"] = selected.key_env
        return cls.model_validate(
            {
                field: value
                for field, name in names.items()
                if (value := (env.get(name) or "").strip())
            }
        )


class ProviderError(RuntimeError):
    pass


EXTERNAL_MODEL_BLOCKED = "합성 출처가 확인되지 않아 외부 모델 전송이 차단되었습니다."


def create_client(config):
    """Runtime callers cannot authorize external egress by configuration alone."""
    return MockAIClient()
