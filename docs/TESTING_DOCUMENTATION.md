# Testing Documentation

## Running tests

```bash
# Backend: starts a disposable pgvector/Postgres 17 container on 127.0.0.1:54329
cd backend
eval "$(./scripts/test-db.sh)"     # exports TEST_DATABASE_URL
uv run ruff check . && uv run mypy app && uv run pytest
./scripts/test-db.sh stop          # optional cleanup

# Frontend
cd frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Without `TEST_DATABASE_URL`, database tests are **skipped** (reported as `s`), not passed.

## How the database tests work
A fresh `researchos_test` database is created per run. `tests/db/supabase_shim.sql` recreates what
Supabase provides (roles `anon`/`authenticated`/`service_role`, `auth.jwt()`, default grants), then
every migration is applied in order. The shim is test-only and must never be applied to Supabase.

Clerk is simulated with a throwaway RSA key and an in-memory JWKS. Tokens are minted with the same claims Clerk
issues.

## Current suites (Phase 0): 37 backend + 6 frontend tests, all passing

| Suite | What it proves |
|---|---|
| `test_auth.py` | Valid tokens accepted. Expired, wrong issuer, wrong azp, not-yet-valid, missing/invalid sub, unknown kid, forged signature, HS256 confusion and garbage are rejected. Protected routes return 401 without a token. |
| `test_projects_api.py` | CRUD, validation, status rules, question versioning, audit trail, and **user B cannot read, modify, delete or list user A's project** (all 404/empty). |
| `test_rls.py` | Directly in SQL, with no app code: other users see 0 rows with no WHERE clause, cannot update/delete, cannot insert into foreign projects, cannot spoof `owner_id` or create others' profiles. `anon` is denied. The audit log is append-only even for superusers. |
| `test_schema_alignment.py` | ORM models match migrations; every public table has RLS enabled. |
| `frontend/src/lib/__tests__/api.test.ts` | Bearer token attached, no call without a session, FastAPI error and validation messages surfaced, network failure and 204 handled. |

## Planned (per phase)
Component tests (Vitest + Testing Library) from Phase 1, RAG retrieval evaluation and citation
validation from Phase 2, workflow, HITL and fault-injection tests from Phase 3, sandbox escape tests from
Phase 6, and Playwright E2E with Clerk testing tokens in Phase 10.
