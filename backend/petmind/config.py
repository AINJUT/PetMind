from functools import lru_cache
from typing import List

from pydantic import Field, SecretStr, model_validator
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
    landmark_checkpoint_path: str = ""
    analysis_provider: str = "demo"
    multimodal_api_key: SecretStr = SecretStr("")
    multimodal_model: str = Field(default="", max_length=100)
    multimodal_base_url: str = "https://api.openai.com/v1"
    multimodal_timeout_seconds: float = Field(default=60, ge=5, le=90)
    provider_name: str = "reserved"
    provider_submit_url: str = ""
    provider_api_token: str = ""
    provider_callback_secret: str = "development-provider-callback-secret"
    provider_callback_keys: str = '{"reserved":{"current":"development-provider-callback-secret"},"contract-demo":{"current":"development-provider-callback-secret"}}'
    provider_contract_version: str = "provider-result-v1"
    provider_request_timeout_seconds: float = Field(default=5.0, ge=0.5, le=60)
    provider_callback_max_age_seconds: int = Field(default=300, ge=30, le=3600)
    worker_poll_seconds: float = Field(default=1.0, ge=0.1, le=60)
    worker_max_attempts: int = Field(default=3, ge=1, le=10)
    cleanup_max_attempts: int = Field(default=5, ge=1, le=20)
    provider_result_timeout_seconds: int = Field(default=300, ge=10, le=86400)
    processing_timeout_seconds: int = Field(default=120, ge=10, le=3600)
    auth_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    analysis_rate_limit_per_minute: int = Field(default=20, ge=1, le=1000)
    provider_callback_rate_limit_per_minute: int = Field(default=120, ge=1, le=10000)
    redis_url: str = "redis://redis:6379/0"
    rate_limit_backend: str = "redis"

    model_config = SettingsConfigDict(env_file=".env", env_prefix="PETMIND_", extra="ignore")

    @model_validator(mode="after")
    def reject_development_secrets_in_production(self):
        if self.analysis_provider == "multimodal":
            from urllib.parse import urlsplit
            url = urlsplit(self.multimodal_base_url)
            if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("multimodal base URL must be an HTTPS API endpoint without credentials")
            if self.multimodal_timeout_seconds + 10 >= self.processing_timeout_seconds:
                raise ValueError("processing timeout must exceed multimodal timeout by more than 10 seconds")
        if self.environment == "production":
            if self.internal_api_token == "development-only-change-me":
                raise ValueError("PETMIND_INTERNAL_API_TOKEN must be changed outside development")
            if self.analysis_provider == "demo":
                raise ValueError("demo analysis provider is disabled outside development")
            if len(self.provider_callback_secret) < 32:
                raise ValueError("PETMIND_PROVIDER_CALLBACK_SECRET must contain at least 32 characters")
            if "development-provider-callback-secret" in self.provider_callback_keys:
                raise ValueError("PETMIND_PROVIDER_CALLBACK_KEYS must not contain development secrets")
            if self.storage_backend == "s3" and self.s3_secret_key == "petmind-local-secret":
                raise ValueError("PETMIND_S3_SECRET_KEY must be changed in production")
            if self.analysis_provider == "http" and not self.provider_submit_url:
                raise ValueError("PETMIND_PROVIDER_SUBMIT_URL is required for the http provider")
        return self

    @property
    def multimodal_ready(self) -> bool:
        return bool(self.multimodal_api_key.get_secret_value().strip() and self.multimodal_model.strip())

    @property
    def cors_origin_list(self) -> List[str]:
        return [part.strip() for part in self.cors_origins.split(",") if part.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
