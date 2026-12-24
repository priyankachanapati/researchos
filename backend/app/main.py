"""FastAPI application factory."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    controller,
    dashboard,
    experiments,
    kb,
    literature,
    me,
    projects,
    reports,
    results,
    webhooks,
    workflows,
)
from app.core.auth import ClerkJWTVerifier, build_jwks_client
from app.core.config import Settings, build_llm, get_settings
from app.core.ratelimit import RateLimiter
from app.db.session import Database, create_engine
from app.rag.service import KnowledgeService
from app.symbolic.engine import default_engine

logger = logging.getLogger("researchos")


def _log_warmup(task: "asyncio.Task[object]") -> None:
    if task.cancelled():
        return
    if task.exception() is not None:
        logger.error("knowledge-base model warm-up failed", exc_info=task.exception())
    else:
        logger.info("knowledge-base models loaded")


def create_app(
    settings: Settings | None = None,
    *,
    verifier: ClerkJWTVerifier | None = None,
    database: Database | None = None,
    knowledge: KnowledgeService | None = None,
) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owns_db = database is None
        app.state.db = database or Database(create_engine(settings.database_url.get_secret_value()))
        app.state.verifier = verifier or ClerkJWTVerifier(
            issuer=settings.clerk_issuer,
            key_resolver=build_jwks_client(settings.resolved_jwks_url),
            authorized_parties=settings.clerk_authorized_parties,
            leeway_seconds=settings.jwt_leeway_seconds,
        )
        app.state.kb = knowledge or KnowledgeService(settings=settings)
        warmup: asyncio.Task[object] | None = None
        if knowledge is None and settings.environment != "test":
            # Load the embedding/reranking models in the background so the first user
            # question does not pay the model load (or first-time download) cost.
            warmup = asyncio.create_task(app.state.kb.models())
            warmup.add_done_callback(_log_warmup)
        try:
            yield
        finally:
            if warmup is not None and not warmup.done():
                warmup.cancel()
            if owns_db:
                await app.state.db.dispose()

    app = FastAPI(
        title="ResearchOS API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
    )

    app.state.settings = settings

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Cache-Control", "no-store")  # API data is per user
        return response

    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.expensive_limiter = RateLimiter(settings.expensive_rate_limit_per_minute)
    app.state.rules = default_engine()
    app.state.llm = build_llm(settings)  # Groq → Gemini chain, or None without keys

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # auth is a bearer token, not cookies
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(Exception)
    async def unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content={"detail": "Internal error"}
        )

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["health"])
    async def ready(request: Request) -> JSONResponse:
        try:
            ok = await request.app.state.db.ping()
        except Exception:
            logger.exception("readiness check failed")
            ok = False
        code = status.HTTP_200_OK if ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=code, content={"status": "ok" if ok else "unavailable", "database": ok}
        )

    v1 = APIRouter(prefix="/v1")
    v1.include_router(me.router)
    v1.include_router(projects.router)
    v1.include_router(dashboard.router)
    v1.include_router(webhooks.router)
    v1.include_router(kb.router)
    v1.include_router(workflows.router)
    v1.include_router(literature.router)
    v1.include_router(experiments.router)
    v1.include_router(results.router)
    v1.include_router(reports.router)
    v1.include_router(controller.router)
    app.include_router(v1)
    return app
