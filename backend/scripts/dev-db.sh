#!/usr/bin/env bash
# LOCAL DEVELOPMENT ONLY: creates `researchos_dev` in the local Postgres container and applies the
# Supabase shim + all migrations, so the app can run without a Supabase project.
# Usage: ./scripts/dev-db.sh          -> create if missing
#        ./scripts/dev-db.sh --reset  -> drop and recreate (deletes local dev data)
set -euo pipefail
cd "$(dirname "$0")/.."
NAME=researchos-testdb
DB=researchos_dev
./scripts/test-db.sh >/dev/null

psql_c() { docker exec -i "$NAME" psql -v ON_ERROR_STOP=1 -q -U postgres "$@"; }

if [[ "${1:-}" == "--reset" ]]; then
  psql_c -d postgres -c "drop database if exists $DB with (force)"
fi
if psql_c -d postgres -tAc "select 1 from pg_database where datname = '$DB'" | grep -q 1; then
  echo "$DB already exists (use --reset to recreate)"
else
  psql_c -d postgres -c "create database $DB"
  psql_c -d "$DB" < tests/db/supabase_shim.sql
  for m in ../supabase/migrations/*.sql; do psql_c -d "$DB" < "$m"; echo "applied $(basename "$m")"; done
fi
echo "DATABASE_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:${TEST_DB_PORT:-54329}/$DB"
