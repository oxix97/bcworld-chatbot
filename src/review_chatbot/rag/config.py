import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, SecretStr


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
        env = {
            **dotenv_values(
                Path(__file__).resolve().parents[3] / ".env", interpolate=False
            ),
            **os.environ,
        }
        names = {"enabled": "RAG_ENABLED", "database_url": "RAG_DATABASE_URL"}
        return cls.model_validate(
            {
                field: value
                for field, name in names.items()
                if (value := (env.get(name) or "").strip())
            }
        )
