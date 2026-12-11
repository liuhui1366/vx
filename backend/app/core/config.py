from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEV_JWT_SECRET = "change_me_to_a_random_32_char_secret"
EMBEDDING_DIMENSIONS = 1536


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_env: str = "dev"
    jwt_secret: str = DEV_JWT_SECRET
    jwt_expire_seconds: int = Field(default=604800, gt=0)
    local_upload_dir: Path = Path("data/uploads")
    max_upload_mb: int = Field(default=20, gt=0)
    database_url: str = (
        "postgresql+asyncpg://rag_user:rag_pass_dev@localhost:5432/vx_rag"
    )
    redis_url: str = "redis://localhost:6379/0"
    wx_appid: str = ""
    wx_secret: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    chat_model: str = "gpt-4o-mini"
    embedding_model: str = "text-embedding-3-small"

    @model_validator(mode="after")
    def validate_settings(self):
        if len(self.jwt_secret.encode()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 bytes")
        if self.app_env != "dev" and self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError("Set a private JWT_SECRET outside development")
        if not self.local_upload_dir.is_absolute():
            self.local_upload_dir = BACKEND_DIR / self.local_upload_dir
        return self

    @property
    def provider_key(self) -> str:
        key = self.llm_api_key.strip()
        return "" if key == "your_llm_api_key" else key
