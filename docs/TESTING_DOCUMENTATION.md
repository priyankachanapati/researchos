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

## Current suites (through Phase 3): 141 backend + 50 frontend tests, all passing

| Suite | What it proves |
|---|---|
| `test_auth.py` | Valid tokens accepted. Expired, wrong issuer, wrong azp, not-yet-valid, missing/invalid sub, unknown kid, forged signature, HS256 confusion and garbage are rejected. Protected routes return 401 without a token. |
| `test_projects_api.py` | CRUD, validation, status rules, question versioning, audit trail, and **user B cannot read, modify, delete or list user A's project** (all 404/empty). |
| `test_rls.py` | Directly in SQL, with no app code: other users see 0 rows with no WHERE clause, cannot update/delete, cannot insert into foreign projects, cannot spoof `owner_id` or create others' profiles. `anon` is denied. The audit log is append-only even for superusers. |
| `test_dashboard_api.py` | Summary counts only the caller's projects; the activity feed spans projects, shows deleted projects as untitled and excludes others' data; status/search filters, totals, pagination, LIKE wildcards treated literally. |
| `test_webhooks.py` | Svix signatures: valid, rotated list, tampered body/id/signature, missing headers, replay window. Lifecycle: created/updated sync the profile; deleted removes only that user's data and is audited as `clerk-webhook`; a forged request has no effect; disabled without a secret. |
| `rag/test_parsing_chunking.py` | Markdown/MyST/MDX/reST/notebook/sphinx-gallery parsing, JS blocks dropped, AgentPrompt callouts dropped, HTML embeds removed, FastAPI includes resolved, code fences never split, size limits, tiny-section merge, glob and URL mapping, source registry validity. |
| `rag/test_confidence_generation.py` | Confidence formulas, refusal threshold, calibration loading, citation verification (whitespace-normalised, out-of-range, fabricated), grounding metrics. Answer generation over a scripted provider chain: numbered-passage prompt, quote citations verified or flagged (fabricated, out of range), segment joining, insufficient evidence, Groq → Gemini fallback recorded in usage, all-providers-down error. |
| `rag/test_kb_api.py` | Real pipeline and SQL with deterministic fake models: incremental re-ingestion and deletions, hybrid search with scores and source filter, answered/refused/retrieval-only paths (refusal makes **no** generation call), private history, status, validation, users cannot write the corpus. |
| `orchestration/test_workflow.py` | Real LangGraph graph, Postgres checkpointer, job queue and rules with a scripted fake LLM: full plan → approve flow, rule-repair loop, revision with feedback, rejection, non-compliant plan blocked by APPROVAL-001, edit-then-approve, transient error retried, permanent error fails the run, **crash recovery** (lease expires mid-run, another worker resumes from the checkpoint), resume by a fresh runner, start guards, cancellation, cross-user privacy. |
| `orchestration/test_rules.py` | Every plan rule on passing and failing inputs, catalogue loading, rule versions and explanations, APPROVAL-001. |
| `orchestration/test_workflow_api.py` | HTTP flow with incremental event cursor, run detail and usage, approvals inbox and history, decision validation, APPROVAL-001 over HTTP, cancel, isolation (404 for other users), agents disabled without a key. |
| `test_llm_providers.py` | Provider chain without network: JSON-schema conversion (refs inlined, property names preserved, closed objects), Groq strict request shape, Groq and Gemini error classification (429, 5xx, auth, schema-invalid, timeout, safety block), fallback on every Groq failure kind, schema-invalid output falls back, retryable vs permanent when all fail, settings → chain. |
| `test_schema_alignment.py` | ORM models match migrations; every public table has RLS enabled. |
| `frontend/src/lib/__tests__/validation-format.test.ts` | zod limits equal the API's, trimming, relative time, audit descriptions derived only from diffs, list query strings. |
| `frontend/src/components/research/__tests__/display.test.tsx` | Status badge, pipeline rail (not started / current / literature-only), activity timeline, stat cards show API counts verbatim. |
| `frontend/src/components/research/__tests__/interactions.test.tsx` | New-project form blocks invalid input and submits trimmed values. Archive and restore call the API; delete requires explicit confirmation and can be cancelled. |
| `frontend/src/components/knowledge/__tests__/knowledge.test.tsx` | Markdown block parsing, no raw HTML rendered, citation chips (verified/unverified), uncited text flagged, chip → passage navigation, citations on code blocks, confidence meter shows every component. |
| `frontend/src/components/workflow/__tests__/workflow.test.tsx` | Approval panel (approve, feedback required for revision, APPROVAL-001 disables approve, decided state), rule trace ordering and summary, run control (disabled without a key with the reason, start, waiting link, cancel), start guards, event timeline, plan document, pipeline rail waiting/complete states. |
| `frontend/src/lib/__tests__/api.test.ts` | Bearer token attached, no call without a session, FastAPI error and validation messages surfaced, network failure and 204 handled. |

## Planned (per phase)
Sandbox escape tests from Phase 6, and Playwright E2E with Clerk testing tokens in Phase 10.

## Retrieval evaluation (offline, real models)
`uv run python -m app.rag.cli eval [--write-calibration]` runs the labelled set
`app/rag/eval/kb_eval.jsonl` against the real corpus and models. It reports Hit@k, MRR and nDCG for the
semantic, keyword, hybrid and reranked rankings, and calibrates the refusal and support thresholds.
Results are in [RAG_EVALUATION.md](RAG_EVALUATION.md).
