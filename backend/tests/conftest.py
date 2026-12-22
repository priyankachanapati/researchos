"""Shared fixtures.

Auth: a throwaway RSA key pair stands in for Clerk's signing key; tokens are
minted exactly like Clerk session tokens (RS256, kid, iss, sub, azp, exp...).

Database: tests marked `db` need TEST_DATABASE_URL (see scripts/test-db.sh).
A fresh database is created once per session, the Supabase shim is applied,
then every migration in supabase/migrations in filename order.
"""

import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from app.core.auth import ClerkJWTVerifier
from app.core.config import Settings
from app.db.session import Database, create_engine
from app.main import create_app

ISSUER = "https://test-instance.clerk.accounts.dev"
ORIGIN = "http://localhost:3000"
KID = "test-key-1"
REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO_ROOT / "supabase" / "migrations"
SHIM = Path(__file__).parent / "db" / "supabase_shim.sql"
TEST_DB_NAME = "researchos_test"


# --------------------------------------------------------------------------- keys & tokens


class StaticKeyResolver:
    """Same interface as jwt.PyJWKClient, backed by an in-memory JWKS."""

    def __init__(self, jwks: dict[str, Any]) -> None:
        self._set = jwt.PyJWKSet.from_dict(jwks)

    def get_signing_key_from_jwt(self, token: str) -> jwt.PyJWK:
        kid = jwt.get_unverified_header(token).get("kid")
        for key in self._set.keys:
            if key.key_id == kid:
                return key
        raise jwt.PyJWKClientError(f"Unable to find a signing key that matches: {kid}")


def _rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def signing_key() -> rsa.RSAPrivateKey:
    return _rsa_key()


@pytest.fixture(scope="session")
def other_key() -> rsa.RSAPrivateKey:
    """A key that is NOT in the JWKS (simulates a forged token)."""
    return _rsa_key()


@pytest.fixture(scope="session")
def verifier(signing_key: rsa.RSAPrivateKey) -> ClerkJWTVerifier:
    jwk = RSAAlgorithm.to_jwk(signing_key.public_key(), as_dict=True)
    jwk.update({"kid": KID, "use": "sig", "alg": "RS256"})
    return ClerkJWTVerifier(
        issuer=ISSUER,
        key_resolver=StaticKeyResolver({"keys": [jwk]}),
        authorized_parties=[ORIGIN],
        leeway_seconds=0,
    )


TokenFactory = Callable[..., str]


@pytest.fixture(scope="session")
def make_token(signing_key: rsa.RSAPrivateKey) -> TokenFactory:
    def _make(
        subject: str,
        *,
        key: rsa.RSAPrivateKey | None = None,
        kid: str = KID,
        ttl: int = 60,
        role: str | None = None,
        **overrides: Any,
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "sub": subject,
            "azp": ORIGIN,
            "sid": "sess_test",
            "iat": now,
            "nbf": now,
            "exp": now + ttl,
            "email": f"{subject}@example.test",
        }
        if role:
            claims["metadata"] = {"role": role}
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, key or signing_key, algorithm="RS256", headers={"kid": kid})

    return _make


def new_user_id() -> str:
    return "user_" + uuid.uuid4().hex


# --------------------------------------------------------------------------- database


def _with_db(url: str, dbname: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{dbname}"))


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    admin_url = os.environ.get("TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("TEST_DATABASE_URL not set — run scripts/test-db.sh")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(f'drop database if exists "{TEST_DB_NAME}" with (force)')
        conn.execute(f'create database "{TEST_DB_NAME}"')
    url = _with_db(admin_url, TEST_DB_NAME)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(SHIM.read_text())
        for migration in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(migration.read_text())
    yield url


@pytest.fixture(scope="session")
def sync_conn_factory(database_url: str) -> Callable[[], psycopg.Connection[Any]]:
    return lambda: psycopg.connect(database_url)


@pytest.fixture(scope="session")
async def database(database_url: str) -> AsyncIterator[Database]:
    db = Database(create_engine(database_url.replace("postgresql://", "postgresql+psycopg://", 1)))
    yield db
    await db.dispose()


WEBHOOK_SECRET = "whsec_" + "dGVzdC13ZWJob29rLXNpZ25pbmctc2VjcmV0LTMyYnl0ZXM="  # base64 of a test key


def _settings(
    database_url: str = "postgresql+psycopg://unused@localhost/none",
    *,
    webhook_secret: str | None = WEBHOOK_SECRET,
) -> Settings:
    return Settings(
        _env_file=None,  # hermetic: never read the developer's backend/.env (real keys)
        environment="test",
        database_url=database_url,  # type: ignore[arg-type]
        clerk_issuer=ISSUER,
        clerk_authorized_parties=[ORIGIN],
        cors_origins=[ORIGIN],
        clerk_webhook_signing_secret=webhook_secret,  # type: ignore[arg-type]
    )


@pytest.fixture
async def client(verifier: ClerkJWTVerifier, database: Database) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(_settings(), verifier=verifier, database=database)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture
async def client_without_webhook_secret(
    verifier: ClerkJWTVerifier, database: Database
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(_settings(webhook_secret=None), verifier=verifier, database=database)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c


@pytest.fixture
async def no_db_client(verifier: ClerkJWTVerifier) -> AsyncIterator[httpx.AsyncClient]:
    """Client whose database is never reached (for auth-rejection tests)."""
    db = Database(create_engine("postgresql+psycopg://nobody@127.0.0.1:1/none"))
    app = create_app(_settings(), verifier=verifier, database=db)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    await db.dispose()
