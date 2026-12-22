"""The SQL migrations are the schema's source of truth; ORM models must match them."""

from typing import Any

import psycopg
import pytest

from app.db.models import Base

pytestmark = pytest.mark.db


def test_orm_columns_exist_in_database(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "select table_name, column_name from information_schema.columns where table_schema = 'public'"
        ).fetchall()
    db_columns: dict[str, set[str]] = {}
    for table, column in rows:
        db_columns.setdefault(table, set()).add(column)

    for table in Base.metadata.sorted_tables:
        assert table.name in db_columns, f"table {table.name} missing in migrations"
        orm_cols = {c.name for c in table.columns}
        assert orm_cols == db_columns[table.name], (
            f"{table.name}: ORM {orm_cols} != DB {db_columns[table.name]}"
        )


def test_rls_enabled_on_every_public_table(database_url: str) -> None:
    with psycopg.connect(database_url) as conn:
        rows: list[Any] = conn.execute(
            "select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity"
        ).fetchall()
    assert rows == [], f"tables without RLS: {rows}"
