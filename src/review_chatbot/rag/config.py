from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from ..ai.config import MODEL_NAME, check_key, filled, read_env
from .embedding_providers import EMBEDDING_PROVIDERS


class RagSettings(BaseModel):
    # 주소에는 비밀번호가 들어 있어 오류와 출력에 나오지 않게 합니다.
    model_config = ConfigDict(hide_input_in_errors=True)

    enabled: bool = False
    database_url: SecretStr = SecretStr("")

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.database_url.get_secret_value())

    @classmethod
    def load(cls) -> "RagSettings":
        names = {"enabled": "RAG_ENABLED", "database_url": "RAG_DATABASE_URL"}
        return cls.model_validate(filled(read_env(), names))


class EmbeddingSettings(BaseModel):
    """글 작성과 제공자를 따로 고릅니다. AI_LIVE를 끄면 함께 멈춥니다(#234)."""

    model_config = ConfigDict(hide_input_in_errors=True)

    live: bool = False
    provider: str = ""
    key: SecretStr = SecretStr("")
    model: str = Field(default="text-embedding-3-large", pattern=MODEL_NAME)
    daily_limit: int = Field(default=500, ge=1)

    @field_validator("provider")
    @classmethod
    def known_provider(cls, value: str) -> str:
        if value and value not in EMBEDDING_PROVIDERS:
            raise ValueError("등록되지 않은 임베딩 제공자입니다.")
        return value

    @field_validator("key")
    @classmethod
    def copyable_key(cls, value: SecretStr) -> SecretStr:
        return check_key(value)

    @property
    def ready(self) -> bool:
        return self.live and bool(self.provider and self.key.get_secret_value())

    @classmethod
    def load(cls) -> "EmbeddingSettings":
        env = read_env()
        names = {
            "live": "AI_LIVE",
            "provider": "EMBEDDING_PROVIDER",
            "model": "EMBEDDING_MODEL",
            "daily_limit": "AI_DAILY_LIMIT",
        }
        selected = EMBEDDING_PROVIDERS.get((env.get("EMBEDDING_PROVIDER") or "").strip())
        if selected:
            names["key"] = selected.key_env
        return cls.model_validate(filled(env, names))
