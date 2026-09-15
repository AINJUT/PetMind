from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "PetMind API"
    environment: str = "development"
    database_url: str = "sqlite:///./petmind.db"
    internal_api_token: str = "development-only-change-me"
    session_ttl_days: int = Field(default=30, ge=1, le=365)
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PETMIND_", extra="ignore")

    @property
    def cors_origin_list(self) -> List[str]:
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
