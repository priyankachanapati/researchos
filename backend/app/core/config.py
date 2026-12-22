"""Application settings, loaded from environment variables (see docs/ENVIRONMENT_VARIABLES.md)."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",") if item.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    # Postgres connection used by the backend (Supabase direct or pooler URL).
    # Must use the psycopg driver, e.g. postgresql+psycopg://user:pass@host:5432/postgres
    database_url: SecretStr

    # Clerk: issuer is the Frontend API URL, e.g. https://<slug>.clerk.accounts.dev
    clerk_issuer: str
    clerk_jwks_url: str | None = None
    # Origins allowed in the `azp` claim (Clerk recommends always setting this).
    clerk_authorized_parties: Annotated[list[str], NoDecode] = Field(default_factory=list)
    jwt_leeway_seconds: int = Field(default=5, ge=0, le=60)

    # Clerk webhook signing secret (Svix, starts with "whsec_"). Webhook endpoint is disabled when unset.
    clerk_webhook_signing_secret: SecretStr | None = None

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Knowledge base (Phase 2)
    kb_cache_dir: Path = Path(".kb-cache/repos")  # sparse documentation checkouts
    model_cache_dir: Path = Path(".kb-cache/models")  # fastembed ONNX models
    kb_rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"  # cross-encoder (see RAG_EVALUATION.md)
    # Grounded answer generation (Claude). Without a key, /v1/kb/ask returns the retrieved
    # evidence and confidence only ("retrieval_only"), never an ungrounded answer.
    anthropic_api_key: SecretStr | None = None
    kb_answer_model: str = "claude-opus-5-5"
    kb_answer_effort: Literal["low", "medium", "high"] = "medium"
    # Research agents (Phase 3+). Planning is intelligence-sensitive, so effort defaults to high.
    agent_model: str = "claude-opus-5-5"
    agent_effort: Literal["low", "medium", "high", "xhigh"] = "high"

    _split_parties = field_validator("clerk_authorized_parties", mode="before")(_split_csv)
    _split_origins = field_validator("cors_origins", mode="before")(_split_csv)

    @field_validator("clerk_issuer")
    @classmethod
    def _issuer_https(cls, value: str) -> str:
        value = value.rstrip("/")
        if not value.startswith("https://"):
            raise ValueError("CLERK_ISSUER must be an https URL")
        return value

    @property
    def resolved_jwks_url(self) -> str:
        return self.clerk_jwks_url or f"{self.clerk_issuer}/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
