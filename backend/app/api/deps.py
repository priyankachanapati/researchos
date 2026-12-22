from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.auth import AuthenticatedUser, AuthError, ClerkJWTVerifier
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
        return await run_in_threadpool(verifier.verify, credentials.credentials)
    except AuthError:
        raise _UNAUTHORIZED from None


async def require_admin(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> AuthenticatedUser:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin role required")
    return user


DB = Annotated[Database, Depends(get_db)]
CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
AdminUser = Annotated[AuthenticatedUser, Depends(require_admin)]
