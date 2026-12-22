"""FastAPI application factory."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import dashboard, me, projects, webhooks
from app.core.auth import ClerkJWTVerifier, build_jwks_client
from app.core.config import Settings, get_settings
from app.db.session import Database, create_engine

logger = logging.getLogger("researchos")


def create_app(
    settings: Settings | None = None,
    *,
    verifier: ClerkJWTVerifier | None = None,
    database: Database | None = None,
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
        try:
            yield
        finally:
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
    app.include_router(v1)
    return app
