from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.auth import AuthenticatedUser, AuthError, ClerkJWTVerifier
from app.core.ratelimit import RateLimiter, retry_after
from app.db.session import Database

_bearer = HTTPBearer(auto_error=False, description="Clerk session token")

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_db(request: Request) -> Database:
    db: Database = request.app.state.db
    return db


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _UNAUTHORIZED
    verifier: ClerkJWTVerifier = request.app.state.verifier
    try:
        # JWKS lookups may hit the network on a cache miss → keep them off the event loop.
        user: AuthenticatedUser = await run_in_threadpool(verifier.verify, credentials.credentials)
    except AuthError:
        raise _UNAUTHORIZED from None
    _limit(request, "rate_limiter", user, "Too many requests")
    return user


def _limit(request: Request, attr: str, user: AuthenticatedUser, message: str) -> None:
    limiter: RateLimiter | None = getattr(request.app.state, attr, None)
    if limiter is None:
        return
    wait = limiter.check(user.user_id)
    if wait is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"{message}; try again in {retry_after(wait)} s.",
            headers={"Retry-After": retry_after(wait)},
        )


async def expensive(
    request: Request, user: Annotated[AuthenticatedUser, Depends(get_current_user)]
) -> AuthenticatedUser:
    """For endpoints that call models, search, start runs or render exports."""
    _limit(
        request,
        "expensive_limiter",
        user,
        "Too many expensive requests (model calls, searches, runs, exports)",
    )
    return user


async def require_admin(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> AuthenticatedUser:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return user


DB = Annotated[Database, Depends(get_db)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
ExpensiveUser = Annotated[AuthenticatedUser, Depends(expensive)]
AdminUser = Annotated[AuthenticatedUser, Depends(require_admin)]
