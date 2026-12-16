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


def create_client(config):
    if config.provider == "mock":
        return MockAIClient()
    if not config.key.get_secret_value():
        raise ProviderError("Gemini API 키가 없습니다. 서버 설정을 확인하세요.")
    from .gemini import GeminiAIClient

    return GeminiAIClient(config)
