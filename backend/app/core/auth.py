"""Clerk session-token verification.

Clerk session tokens are RS256 JWTs signed with keys published at the instance
JWKS endpoint. We verify: signature (key chosen by `kid`), algorithm, `iss`,
`exp`/`nbf`/`iat` (with small leeway), presence of `sub`, and — following
Clerk's own SDK semantics — that `azp`, when present, is an authorized party.

The application role comes from the custom session claim `metadata.role`
(configure in Clerk → Sessions → Customize session token:
  {"metadata": "{{user.public_metadata}}", "email": "{{user.primary_email_address}}"}).
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import jwt

Role = Literal["researcher", "admin"]


class AuthError(Exception):
    """Raised for any token problem. The message is safe to log, not to return verbatim."""


class SigningKeyResolver(Protocol):
    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK: ...


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    role: Role
    email: str | None = None
    session_id: str | None = None
    claims: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class ClerkJWTVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        key_resolver: SigningKeyResolver,
        authorized_parties: list[str] | None = None,
        leeway_seconds: int = 5,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._keys = key_resolver
        self._authorized_parties = set(authorized_parties or [])
        self._leeway = leeway_seconds

    def verify(self, token: str) -> AuthenticatedUser:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError("malformed token") from exc
        if header.get("alg") != "RS256":
            raise AuthError("unexpected signing algorithm")

        try:
            signing_key = self._keys.get_signing_key_from_jwt(token)
        except jwt.PyJWTError as exc:  # unknown kid, JWKS fetch failure, ...
            raise AuthError("signing key not found") from exc

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "iat", "iss", "sub"], "verify_aud": False},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError("token expired") from exc
        except jwt.PyJWTError as exc:
            raise AuthError("token invalid") from exc

        azp = claims.get("azp")
        if azp is not None and self._authorized_parties and azp not in self._authorized_parties:
            raise AuthError("unauthorized party")

        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub.startswith("user_"):
            raise AuthError("invalid subject")

        metadata = claims.get("metadata")
        role: Role = (
            "admin" if isinstance(metadata, dict) and metadata.get("role") == "admin" else "researcher"
        )
        email = claims.get("email")
        return AuthenticatedUser(
            user_id=sub,
            role=role,
            email=email if isinstance(email, str) and email else None,
            session_id=claims.get("sid"),
            claims=claims,
        )


def build_jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    # Caches the key set for 10 minutes; an unknown kid forces a refetch (key rotation).
    return jwt.PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=600, timeout=5)
