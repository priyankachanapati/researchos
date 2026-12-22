# Implementation Plan

Baseline: [ARCHITECTURE_PROPOSAL.md §18](ARCHITECTURE_PROPOSAL.md) (approved 2026-12-22).
Status legend: ✅ Implemented & tested · 🟡 Partial · ⏳ Planned

| Phase | Scope | Status |
|---|---|---|
| 0. Foundations | Monorepo, git, docs, core migrations + RLS, Clerk in Next.js, FastAPI Clerk JWT verification, CI, authz tests | ✅ 2026-12-22 |
| 1. Design system & shell | shadcn/ui theme, landing, app shell, dashboard, project creation/list/detail UI, component tests | ⏳ |
| 2. Software KB RAG | Ingestion, chunking, embeddings (pgvector), hybrid search, reranker, confidence + refusal, "Ask the KB" | ⏳ |
| 3. Orchestration core | Job queue + worker, LangGraph, checkpoints, agent events + Realtime, approvals, rule engine, LLM metering, Planning agent | ⏳ |
| 4. Literature & synthesis | Scholarly APIs, PDF pipeline, literature evidence index, Literature + Synthesis agents | ⏳ |
| 5. Gap identification | Gap agent, search-bounded novelty checks, taxonomy rules, gap selection | ⏳ |
| 6. Experiment design, coding, sandbox | Design agent, Coding agent with KB citations, static checks, E2B sandbox | ⏳ |
| 7. Results analysis | Statistics, charts, number-matching rule | ⏳ |
| 8. Report | Report agent, deterministic references, PDF/DOCX export | ⏳ |
| 9. Controller & energy | Bias/inconsistency detection, plan changes, rollback, energy dashboard | ⏳ |
| 10. Hardening & evaluation | Playwright E2E, security review, deployment, evaluation metrics | ⏳ |

## Phase 0 — Foundations (✅ complete)

**Purpose.** Establish identity, data isolation and quality gates before any AI features, so every
later phase inherits authentication, RLS and auditing.

**Delivered**
- `supabase/migrations/20261222000100_foundations.sql`: `profiles`, `projects`, `research_questions`
  (versioned), append-only `audit_log` written by triggers, RLS on every table, column-level grants.
- Backend: Clerk JWT verification (JWKS, RS256, iss/exp/nbf/azp/sub), RLS-scoped DB transactions,
  `/v1/me` and `/v1/projects` CRUD, research-question revisions, per-project audit trail.
- Frontend: Clerk provider, `proxy.ts` route protection, sign-in/up pages, authenticated shell,
  dashboard that reads real data from the API (loading/error/empty states), typed API client.
- CI: ruff, mypy (strict), pytest with Postgres service; eslint, tsc, vitest, next build.

**Verification**
- Backend: 37 tests pass (token verification incl. forged/expired/alg-confusion/azp; API isolation
  between two users; direct-SQL RLS tests; append-only audit; ORM ↔ migration alignment).
- Frontend: 6 unit tests pass; lint, type-check and production build pass; `next start` confirmed
  `/dashboard` is redirected to Clerk when signed out.

**Not yet verified (needs your accounts):** a live sign-in against your Clerk instance and
migrations applied to your Supabase project. See DEPLOYMENT_GUIDE.md.

**Deliberately deferred:** Clerk webhooks (user deletion sync) → Phase 1; Dockerfiles → Phase 10.
