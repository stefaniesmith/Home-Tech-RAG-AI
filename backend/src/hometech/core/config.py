"""Environment-backed deployment settings with bounded processing and chat budgets."""

from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve the repository .env consistently from backend/ and the repository root.
ENV_FILE = Path(__file__).resolve().parents[4] / ".env"


class Settings(BaseSettings):
    """Validate local deployment configuration and independently bounded RAG budgets."""

    database_url: str = (
        "postgresql+psycopg://hometech_app:hometech-app-local@localhost:5433/hometech"
    )
    admin_database_url: str = "postgresql+psycopg://hometech:hometech-local@localhost:5433/hometech"
    s3_endpoint_url: str = "http://localhost:8333"
    s3_public_endpoint_url: str = "http://localhost:8333"
    s3_access_key: str = "hometech"
    s3_secret_key: SecretStr = SecretStr("hometech-local-secret")
    s3_bucket: str = "manuals"
    s3_region: str = "us-east-1"
    qdrant_url: str = "http://localhost:6333"

    openai_model: str = "gpt-4.1-mini"
    chat_max_output_tokens: int = Field(default=1200, ge=128, le=4000)
    chat_history_tokens: int = Field(default=6000, ge=1000, le=16000)
    chat_max_tool_rounds: int = Field(default=4, ge=1, le=8)
    chat_turn_timeout_seconds: int = Field(default=180, ge=30, le=600)
    tracing_enabled: bool = False
    tracing_endpoint: str = "http://localhost:6006/v1/traces"
    tracing_project: str = "home-tech-help-local"
    openai_api_key: SecretStr | None = None
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = Field(default=1536, ge=1, le=3072)
    chunk_size: int = Field(default=500, ge=50, le=2000)
    chunk_overlap: int = Field(default=75, ge=0)
    retrieval_top_k: int = Field(default=6, ge=1, le=20)
    ingestion_lease_seconds: int = Field(default=900, ge=30, le=3600)
    ingestion_max_attempts: int = Field(default=3, ge=1, le=10)
    pdf_extraction_timeout_seconds: int = Field(default=180, ge=10, le=600)

    @model_validator(mode="after")
    def validate_chunks(self) -> Self:
        """Require overlap to be smaller than a chunk so extraction always progresses."""
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self

    max_manual_bytes: int = Field(default=25 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    max_manual_pages: int = Field(default=500, ge=1, le=2000)
    pdf_validation_timeout_seconds: int = Field(default=20, ge=1, le=120)
    upload_url_ttl_seconds: int = Field(default=300, ge=30, le=900)

    public_app_url: str = "http://localhost:5173"
    app_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    auth_cookie_secure: bool = False
    session_ttl_hours: int = Field(default=168, ge=1, le=720)
    invitation_ttl_hours: int = Field(default=48, ge=1, le=168)
    auth_login_limit: int = Field(default=20, ge=1)
    auth_register_limit: int = Field(default=10, ge=1)

    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")
