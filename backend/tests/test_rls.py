"""Row Level Security, tested directly in Postgres — independent of the API code.

Each test acts as the `authenticated` (or `anon`) role with a given JWT `sub`,
the same way Supabase's Data API and our backend do. These prove isolation holds
even if an application-level filter were forgotten.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
import pytest
from psycopg import errors

from .conftest import new_user_id

pytestmark = pytest.mark.db

ConnFactory = Callable[[], psycopg.Connection[Any]]


@contextmanager
def as_user(
    factory: ConnFactory, sub: str | None, role: str = "authenticated"
) -> Iterator[psycopg.Cursor[Any]]:
    with factory() as conn, conn.cursor() as cur:
        claims = json.dumps({"sub": sub, "role": role}) if sub else ""
        cur.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
        cur.execute(f"set local role {role}")
        yield cur
        conn.commit()


def make_user_with_project(factory: ConnFactory) -> tuple[str, str]:
    uid = new_user_id()
    with as_user(factory, uid) as cur:
        cur.execute("insert into profiles (id, email) values (%s, %s)", (uid, f"{uid}@x.test"))
        cur.execute("insert into projects (title) values ('Private project') returning id")
        pid = str(cur.fetchone()[0])  # type: ignore[index]
        cur.execute(
            "insert into research_questions (project_id, version, text) values (%s, 1, 'A private question')",
            (pid,),
        )
    return uid, pid


def test_owner_sees_own_rows(sync_conn_factory: ConnFactory) -> None:
    uid, pid = make_user_with_project(sync_conn_factory)
    with as_user(sync_conn_factory, uid) as cur:
        cur.execute("select id, owner_id from projects")
        rows = cur.fetchall()
    assert [(str(r[0]), r[1]) for r in rows] == [(pid, uid)]


def test_other_user_sees_nothing_without_any_filter(sync_conn_factory: ConnFactory) -> None:
    _, pid = make_user_with_project(sync_conn_factory)
    other = new_user_id()
    with as_user(sync_conn_factory, other) as cur:
        cur.execute("select count(*) from projects where id = %s", (pid,))
        assert cur.fetchone()[0] == 0  # type: ignore[index]
        cur.execute("select count(*) from research_questions where project_id = %s", (pid,))
        assert cur.fetchone()[0] == 0  # type: ignore[index]
        cur.execute("select count(*) from audit_log where project_id = %s", (pid,))
        assert cur.fetchone()[0] == 0  # type: ignore[index]
        cur.execute("update projects set title = 'Hijacked' where id = %s", (pid,))
        assert cur.rowcount == 0
        cur.execute("delete from projects where id = %s", (pid,))
        assert cur.rowcount == 0


def test_cannot_insert_child_rows_into_foreign_project(sync_conn_factory: ConnFactory) -> None:
    _, pid = make_user_with_project(sync_conn_factory)
    with pytest.raises(errors.InsufficientPrivilege), as_user(sync_conn_factory, new_user_id()) as cur:
        cur.execute(
            "insert into research_questions (project_id, version, text) values (%s, 2, 'Injected question')",
            (pid,),
        )


def test_cannot_spoof_owner_id(sync_conn_factory: ConnFactory) -> None:
    victim, _ = make_user_with_project(sync_conn_factory)
    with pytest.raises(errors.InsufficientPrivilege), as_user(sync_conn_factory, new_user_id()) as cur:
        # owner_id is not an insertable column for the authenticated role at all
        cur.execute("insert into projects (title, owner_id) values ('Spoofed', %s)", (victim,))


def test_cannot_create_profile_for_someone_else(sync_conn_factory: ConnFactory) -> None:
    with pytest.raises(errors.InsufficientPrivilege), as_user(sync_conn_factory, new_user_id()) as cur:
        cur.execute("insert into profiles (id) values (%s)", (new_user_id(),))


def test_anon_has_no_access(sync_conn_factory: ConnFactory) -> None:
    with pytest.raises(errors.InsufficientPrivilege), as_user(sync_conn_factory, None, role="anon") as cur:
        cur.execute("select * from projects")


def test_audit_log_is_append_only_even_for_privileged_roles(sync_conn_factory: ConnFactory) -> None:
    make_user_with_project(sync_conn_factory)
    with sync_conn_factory() as conn:
        for stmt in ("update audit_log set actor_id = 'x'", "delete from audit_log", "truncate audit_log"):
            with pytest.raises(errors.InsufficientPrivilege):
                conn.execute(stmt)
            conn.rollback()


def test_authenticated_cannot_write_audit_log_directly(sync_conn_factory: ConnFactory) -> None:
    with pytest.raises(errors.InsufficientPrivilege), as_user(sync_conn_factory, new_user_id()) as cur:
        cur.execute(
            "insert into audit_log (actor_type, actor_id, action, entity_type) "
            "values ('user', 'x', 'insert', 'projects')"
        )


def test_audit_actor_comes_from_jwt(sync_conn_factory: ConnFactory) -> None:
    uid, pid = make_user_with_project(sync_conn_factory)
    with as_user(sync_conn_factory, uid) as cur:
        cur.execute(
            "select actor_type::text, actor_id, action, entity_type from audit_log "
            "where project_id = %s order by id",
            (pid,),
        )
        rows = cur.fetchall()
    assert rows == [("user", uid, "insert", "projects"), ("user", uid, "insert", "research_questions")]
