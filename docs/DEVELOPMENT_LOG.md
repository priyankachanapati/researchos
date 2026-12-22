# Development Log

## 2026-12-22 — Architecture approved, Phase 0 (Foundations) complete

**Decisions**
- Architecture proposal approved "as written" (now `docs/ARCHITECTURE_PROPOSAL.md`). Recommended
  defaults adopted: two-index RAG, Claude via a provider abstraction, E2B sandbox, Postgres job queue
  (no Redis), LangGraph, local fastembed models, AI/ML scope for experiment execution, single owner
  per project.
- Still open: backend host, demo date, whether the Keynote deck differs from the `.pptx`.

**Built**
- Monorepo `researchos/` with git.
- Migration `20261222000100_foundations.sql`: profiles, projects, versioned research questions,
  trigger-written append-only audit log, RLS + column grants.
- FastAPI: Clerk JWT verification, RLS-scoped transactions, `/v1/me`, `/v1/projects` CRUD, question
  versions, audit endpoint.
- Next.js 16 + Clerk Core 3: `proxy.ts` protection, sign-in/up, authenticated shell, dashboard using real
  API data, typed API client.
- CI workflow (backend + frontend jobs).

**Issues found and fixed during testing**
- The ORM sent `current_stage = NULL` on insert. The column-level grant correctly rejected it, so the
  column is now marked DB-provided (`FetchedValue`).
- Next 16 `cacheComponents` needs runtime auth reads (`<Show>`, `<SignIn>`, `<UserButton>`) inside
  `<Suspense>`. Boundaries were added with sized placeholders.
- `@types/node@20` from the scaffold conflicted with Vitest 5, so it was bumped to `^24`.
- SQLAlchemy 2.1 deprecated `.distinct(col)`, so it was replaced with `distinct_on()`.

**Verification:** backend 37/37 tests, ruff, mypy strict. Frontend 6/6 tests, eslint, tsc, production
build. Runtime check: `/dashboard` is redirected to Clerk when signed out.
