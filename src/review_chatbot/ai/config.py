import os
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import BaseModel, Field, SecretStr

from .mock import MockAIClient


class Settings(BaseModel):
    provider: Literal["mock", "gemini"] = "mock"
    key: SecretStr = SecretStr("")
    model: str = Field(default="gemini-3.6-flash", pattern=r"^gemini-[a-zA-Z0-9.-]+$")
    fallback: str = Field(default="", pattern=r"^(gemini-[a-zA-Z0-9.-]+)?$")
    level: Literal["minimal", "low", "medium", "high"] = "medium"
    timeout: float = Field(default=30, gt=0, le=120)
    retries: int = Field(default=2, ge=0, le=3)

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
            "key": "GEMINI_API_KEY",
            "model": "GEMINI_MODEL",
            "fallback": "GEMINI_FALLBACK_MODEL",
            "level": "GEMINI_THINKING_LEVEL",
            "timeout": "AI_TIMEOUT_SECONDS",
            "retries": "AI_MAX_RETRIES",
        }
        return cls.model_validate(
            {field: env[name].strip() for field, name in names.items() if env.get(name)}
        )


class ProviderError(RuntimeError):
    pass


EXTERNAL_MODEL_BLOCKED = "합성 출처가 확인되지 않아 외부 모델 전송이 차단되었습니다."


def create_client(config):
    """Runtime callers cannot authorize external egress by configuration alone."""
    return MockAIClient()
