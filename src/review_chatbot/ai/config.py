import os
from pathlib import Path
from typing import Literal, Self

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator

from .mock import MockAIClient
from .providers import PROVIDERS

MODEL_NAME = r"^[A-Za-z0-9._-]*$"


class Settings(BaseModel):
    provider: str = "mock"
    key: SecretStr = SecretStr("")
    model: str = Field(default="", pattern=MODEL_NAME)
    fallback: str = Field(default="", pattern=MODEL_NAME)
    level: Literal["minimal", "low", "medium", "high"] = "medium"
    timeout: float = Field(default=30, gt=0, le=120)
    retries: int = Field(default=2, ge=0, le=3)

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

    @classmethod
    def load(cls):
        env = {
            **dotenv_values(
                Path(__file__).resolve().parents[3] / ".env", interpolate=False
            ),
            **os.environ,
        }
        names = {
            "provider": "AI_PROVIDER",
            "model": "AI_MODEL",
            "fallback": "AI_FALLBACK_MODEL",
            "level": "AI_THINKING_LEVEL",
            "timeout": "AI_TIMEOUT_SECONDS",
            "retries": "AI_MAX_RETRIES",
        }
        selected = PROVIDERS.get((env.get("AI_PROVIDER") or "").strip())
        if selected:
            names["key"] = selected.key_env
        return cls.model_validate(
            {field: env[name].strip() for field, name in names.items() if env.get(name)}
        )


class ProviderError(RuntimeError):
    pass


EXTERNAL_MODEL_BLOCKED = "합성 출처가 확인되지 않아 외부 모델 전송이 차단되었습니다."


def create_client(config):
    """Runtime callers cannot authorize external egress by configuration alone."""
    return MockAIClient()
