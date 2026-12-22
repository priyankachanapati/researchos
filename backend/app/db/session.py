"""Database engine and RLS-scoped sessions.

Every user-initiated request runs inside `Database.user_transaction(user)`, which
(1) publishes the verified identity as `request.jwt.claims` — exactly what
Supabase's PostgREST does — and (2) switches to the `authenticated` role for the
duration of the transaction. Postgres Row Level Security therefore applies to
the backend too: a bug in a repository filter cannot leak another user's rows.

`system_transaction()` switches to Supabase's `service_role` (BYPASSRLS) and is
reserved for trusted server-side callers — the background worker and verified
webhooks — never for code handling a user's request. It records the actor so the
audit log attributes the change.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.auth import AuthenticatedUser


def create_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        # Supabase's transaction pooler cannot use server-side prepared statements.
        connect_args={"prepare_threshold": None},
    )


class Database:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)

    @asynccontextmanager
    async def user_transaction(self, user: AuthenticatedUser) -> AsyncIterator[AsyncSession]:
        claims = {
            "sub": user.user_id,
            "role": "authenticated",
            "metadata": {"role": user.role},
        }
        async with self._sessions() as session, session.begin():
            await session.execute(
                text("select set_config('request.jwt.claims', :claims, true)"),
                {"claims": json.dumps(claims)},
            )
            await session.execute(text("set local role authenticated"))
            yield session

    @asynccontextmanager
    async def system_transaction(
        self, *, actor_type: str = "system", actor_id: str = "system"
    ) -> AsyncIterator[AsyncSession]:
        async with self._sessions() as session, session.begin():
            await session.execute(
                text("select set_config('app.actor_type', :t, true), set_config('app.actor_id', :i, true)"),
                {"t": actor_type, "i": actor_id},
            )
            await session.execute(text("set local role service_role"))
            yield session

    async def ping(self) -> bool:
        async with self.engine.connect() as conn:
            value: int = (await conn.execute(text("select 1"))).scalar_one()
            return value == 1

    async def dispose(self) -> None:
        await self.engine.dispose()
