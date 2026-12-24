"""Application settings, loaded from environment variables (see docs/ENVIRONMENT_VARIABLES.md)."""

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

if TYPE_CHECKING:
    from app.llm.client import FallbackLLM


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
    # LLM providers (server-only keys). Groq is the primary provider and Gemini the fallback;
    # either alone also works. Without any key, agents are disabled and /v1/kb/ask returns
    # the retrieved evidence and confidence only ("retrieval_only"), never an ungrounded answer.
    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    llm_primary_model: str = "openai/gpt-oss-120b"  # Groq; strict JSON-schema outputs
    llm_fallback_model: str = "gemini-3.5-flash-lite"  # Gemini
    llm_reasoning_effort: Literal["low", "medium", "high"] = "medium"  # Groq gpt-oss models only
    # Gemini thinking level; "none" sends no thinking config (model default, slower).
    llm_fallback_thinking: Literal["none", "minimal", "low", "medium", "high"] = "low"
    llm_timeout_s: float = Field(default=120.0, gt=0, le=600)
    llm_max_output_tokens: int = Field(default=8192, ge=1024, le=65536)

    # Literature (Phase 4). Keys are optional: without them Semantic Scholar is often
    # rate-limited and OpenAlex shares a small daily budget per IP address.
    semantic_scholar_api_key: SecretStr | None = None
    openalex_api_key: SecretStr | None = None
    scholarly_contact_email: str | None = None  # sent to OpenAlex/Crossref only if set
    lit_results_per_query: int = Field(default=8, ge=1, le=25)
    lit_max_queries: int = Field(default=6, ge=1, le=12)
    lit_max_papers: int = Field(default=8, ge=3, le=25)
    lit_min_relevance: float = Field(default=0.55, ge=0.0, le=1.0)
    lit_max_pdf_mb: int = Field(default=25, ge=1, le=100)
    lit_max_pages: int = Field(default=40, ge=1, le=200)
    lit_passages_per_paper: int = Field(default=6, ge=1, le=20)

    # Experiments (Phase 6). Generated code runs only in E2B sandboxes with the network off.
    e2b_api_key: SecretStr | None = None
    sandbox_template: str | None = None  # default: the e2b-code-interpreter template
    sandbox_max_minutes: int = Field(default=10, ge=1, le=55)
    sandbox_smoke_timeout_s: int = Field(default=180, ge=30, le=900)
    max_code_attempts: int = Field(default=3, ge=1, le=6)
    require_code_approval: bool = True
    # Energy and budgets (Phase 9)
    energy_tracking: bool = True  # CodeCarbon estimate of local compute per worker job
    energy_country_iso: str = "IND"  # grid carbon intensity used by CodeCarbon
    run_token_budget: int = 500_000  # model tokens per run before a stage refuses to start
    max_plan_changes: int = 2  # controller plan-change proposals per run (0 = findings only)
    # Hardening (Phase 10)
    agents_enabled: bool = True  # kill switch: false = no new runs, the worker claims no jobs
    rate_limit_per_minute: int = 240  # authenticated requests per user per minute (0 = off)
    expensive_rate_limit_per_minute: int = 20  # model calls, searches, runs, exports per user per minute
    max_active_runs_per_user: int = 2
    max_runs_per_user_per_day: int = 30
    max_tokens_per_user_per_day: int = 2_000_000  # model tokens across all of a user's runs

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


def build_llm(settings: Settings) -> "FallbackLLM | None":
    """The configured provider chain (Groq → Gemini), or None when no key is set."""
    from app.llm.client import llm_from_keys

    return llm_from_keys(
        groq_api_key=settings.groq_api_key.get_secret_value() if settings.groq_api_key else None,
        gemini_api_key=settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else None,
        primary_model=settings.llm_primary_model,
        fallback_model=settings.llm_fallback_model,
        timeout_s=settings.llm_timeout_s,
        max_output_tokens=settings.llm_max_output_tokens,
        reasoning_effort=settings.llm_reasoning_effort,
        fallback_thinking=(
            None if settings.llm_fallback_thinking == "none" else settings.llm_fallback_thinking
        ),
    )
