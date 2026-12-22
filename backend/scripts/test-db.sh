#!/usr/bin/env bash
# Starts (or reuses) a disposable Postgres + pgvector container for the backend test suite.
# Usage: ./scripts/test-db.sh            -> start
#        ./scripts/test-db.sh stop       -> remove container
set -euo pipefail
NAME=researchos-testdb
PORT=${TEST_DB_PORT:-54329}
IMAGE=pgvector/pgvector:pg17

if [[ "${1:-}" == "stop" ]]; then
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  echo "stopped $NAME"; exit 0
fi

if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  docker run -d --name "$NAME" -e POSTGRES_PASSWORD=postgres -p "127.0.0.1:${PORT}:5432" "$IMAGE" >/dev/null
fi

for _ in $(seq 1 30); do
  if docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1; then
    echo "export TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:${PORT}/postgres"
    exit 0
  fi
  sleep 1
done
echo "database did not become ready" >&2; exit 1
