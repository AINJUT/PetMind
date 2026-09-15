from functools import lru_cache
from typing import List

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "PetMind API"
    environment: str = "development"
    database_url: str = "sqlite:///./petmind.db"
    internal_api_token: str = "development-only-change-me"
    access_token_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    refresh_token_ttl_days: int = Field(default=30, ge=1, le=365)
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    public_api_base_url: str = "http://127.0.0.1:8000"
    storage_backend: str = "local"
    local_storage_root: str = "./data/media"
    s3_endpoint_url: str = "http://minio:9000"
    s3_public_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_bucket: str = "petmind"
    s3_access_key: str = "petmind-local"
    s3_secret_key: str = "petmind-local-secret"
    analysis_provider: str = "demo"
    worker_poll_seconds: float = Field(default=1.0, ge=0.1, le=60)
    worker_max_attempts: int = Field(default=3, ge=1, le=10)
    processing_timeout_seconds: int = Field(default=120, ge=10, le=3600)
    auth_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    analysis_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PETMIND_", extra="ignore")

    @model_validator(mode="after")
    def reject_development_secrets_in_production(self):
        if self.environment != "development":
            if self.internal_api_token == "development-only-change-me":
                raise ValueError("PETMIND_INTERNAL_API_TOKEN must be changed outside development")
            if self.analysis_provider == "demo":
                raise ValueError("demo analysis provider is disabled outside development")
        return self

    @property
    def cors_origin_list(self) -> List[str]:
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
