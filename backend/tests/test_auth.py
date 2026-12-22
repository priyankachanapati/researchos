"""Authentication: Clerk session-token verification (unit + HTTP level, no database)."""

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.auth import AuthError, ClerkJWTVerifier

from .conftest import ISSUER, TokenFactory, new_user_id


def test_valid_token_yields_user(verifier: ClerkJWTVerifier, make_token: TokenFactory) -> None:
    uid = new_user_id()
    user = verifier.verify(make_token(uid))
    assert user.user_id == uid
    assert user.role == "researcher"
    assert user.email == f"{uid}@example.test"


def test_admin_role_from_public_metadata(verifier: ClerkJWTVerifier, make_token: TokenFactory) -> None:
    assert verifier.verify(make_token(new_user_id(), role="admin")).is_admin


def test_unknown_metadata_role_is_researcher(verifier: ClerkJWTVerifier, make_token: TokenFactory) -> None:
    assert verifier.verify(make_token(new_user_id(), role="superuser")).role == "researcher"


@pytest.mark.parametrize(
    ("case", "kwargs"),
    [
        ("expired", {"ttl": -10}),
        ("wrong issuer", {"iss": "https://evil.example.com"}),
        ("unauthorized azp", {"azp": "https://evil.example.com"}),
        ("not yet valid", {"nbf": 4_102_444_800}),
        ("missing sub", {"sub_override": True}),
        ("non-clerk sub", {"sub": "admin"}),
        ("unknown kid", {"kid": "rotated-away"}),
    ],
)
def test_rejected_tokens(
    verifier: ClerkJWTVerifier, make_token: TokenFactory, case: str, kwargs: dict[str, object]
) -> None:
    if kwargs.pop("sub_override", False):
        token = make_token(new_user_id(), sub=None)
    else:
        sub = kwargs.pop("sub", new_user_id())
        token = make_token(sub, **kwargs)
    with pytest.raises(AuthError):
        verifier.verify(token)


def test_forged_signature_rejected(
    verifier: ClerkJWTVerifier, make_token: TokenFactory, other_key: rsa.RSAPrivateKey
) -> None:
    with pytest.raises(AuthError):
        verifier.verify(make_token(new_user_id(), key=other_key))


def test_hs256_alg_confusion_rejected(verifier: ClerkJWTVerifier) -> None:
    token = jwt.encode(
        {"iss": ISSUER, "sub": new_user_id(), "exp": 4_102_444_800, "iat": 0}, "x" * 32, "HS256"
    )
    with pytest.raises(AuthError):
        verifier.verify(token)


def test_garbage_rejected(verifier: ClerkJWTVerifier) -> None:
    with pytest.raises(AuthError):
        verifier.verify("not-a-jwt")


# ------------------------------------------------------------------ HTTP level


async def test_health_is_public(no_db_client) -> None:  # type: ignore[no-untyped-def]
    r = await no_db_client.get("/health")
    assert r.status_code == 200


@pytest.mark.parametrize("path", ["/v1/me", "/v1/projects"])
async def test_protected_routes_require_token(no_db_client, path: str) -> None:  # type: ignore[no-untyped-def]
    r = await no_db_client.get(path)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_invalid_token_is_401(no_db_client, make_token: TokenFactory) -> None:  # type: ignore[no-untyped-def]
    r = await no_db_client.get(
        "/v1/projects", headers={"Authorization": f"Bearer {make_token(new_user_id(), ttl=-5)}"}
    )
    assert r.status_code == 401
