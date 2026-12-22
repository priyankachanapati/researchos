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

## 2026-12-22 — Phase 1 (Design system & app shell)

**Built:** design tokens + shadcn/ui (Radix/Nova), Clerk shadcn theme, landing page, branded auth,
sidebar shell, dashboard, projects library, new project, research workspace, settings. Backend
summary/activity/filter endpoints and the Svix-verified Clerk webhook.

**Dependencies added (all within the approved stack/§19):** shadcn/ui + `radix-ui`, `cn`
(shadcn's official class merger), `lucide-react`, `motion` (Framer Motion), `next-themes` (theme
switching, pulled in by shadcn's toaster), `sonner`, `@tanstack/react-query`, `react-hook-form`,
`zod`, `@hookform/resolvers`, `@clerk/ui` (Clerk's shadcn theme); dev: Testing Library, jsdom,
`@vitejs/plugin-react`. `shadcn` CLI moved to devDependencies (only its CSS is used at build time).

**Issues found and fixed**
- motion 15 types reject untyped bezier arrays, so a shared typed `EASE_OUT` was added.
- React Compiler lint flagged `watch()` (replaced with `useWatch`) and shadcn's `use-mobile` hook
  (rewritten with `useSyncExternalStore`).
- Webhook settings were read from a global, so they now come from `app.state.settings`, keeping
  tests and deployments consistent.

**Browser verification:** done the same day with a Clerk *keyless* development instance (user-approved).
`@clerk/nextjs` 7 no longer self-provisions keyless keys, so the official Clerk CLI
(`npx clerk@latest init --accountless`) was run in an isolated scratch project, and only its two dev keys
were copied into the git-ignored `frontend/.env.local`. The user signed up themselves. Five UI fixes
came out of it (see IMPLEMENTATION_PLAN Phase 1).

**Local stack added:** `backend/scripts/dev-db.sh` (local `researchos_dev` database with migrations) and
`.claude/launch.json` (frontend + backend dev servers).
