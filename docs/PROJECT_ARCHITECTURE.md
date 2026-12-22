# Project Architecture

Full design rationale: [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md) §4–§6.
Status legend: ✅ Implemented · 🟡 Partial · ⏳ Planned

## Components

| Component | Technology | Status |
|---|---|---|
| Web app | Next.js 16 App Router, TypeScript, Tailwind v4, shadcn/ui, motion, TanStack Query | 🟡 landing, auth, dashboard, projects, workspace, settings |
| Authentication | Clerk (Core 3) prebuilt components, `proxy.ts` route protection | ✅ |
| API service | FastAPI, SQLAlchemy 2.1 async, psycopg 3 | 🟡 identity + projects |
| Agent worker | LangGraph runtime, Postgres job queue | ⏳ Phase 3 |
| Database | Supabase Postgres, RLS, append-only audit | 🟡 foundation tables |
| Vector search | pgvector (`halfvec(384)`), Postgres FTS | ⏳ Phase 2 |
| Code sandbox | E2B | ⏳ Phase 6 |
| Realtime | Supabase Realtime on `agent_events` | ⏳ Phase 3 |

## Request path (implemented)

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Next.js (Vercel)
  participant C as Clerk
  participant A as FastAPI
  participant P as Postgres (Supabase)
  B->>N: GET /dashboard
  N->>C: proxy.ts: session valid? (else redirect to /sign-in)
  B->>C: getToken()
  B->>A: GET /v1/projects (Authorization: Bearer <Clerk JWT>)
  A->>C: JWKS (cached 10 min)
  A->>A: verify RS256, iss, exp/nbf, azp, sub
  A->>P: BEGIN; set_config('request.jwt.claims'); SET LOCAL ROLE authenticated
  A->>P: SELECT ... WHERE owner_id = :sub   (RLS also enforces it)
  P-->>A: rows
  A-->>B: JSON
```

## Key design decisions (Phase 0)

1. **RLS applies to the backend too.** User requests run as the `authenticated` role with the
   verified claims, the same mechanism Supabase's Data API uses. Repository code also filters by
   owner, giving two independent layers.
2. **Migrations are SQL, owned by `supabase/migrations`.** ORM models only describe the schema, and a
   test fails if they drift.
3. **The audit log is written by database triggers**, so no code path can change data without leaving
   an audit row. It is append-only even for privileged roles.
4. **Workflow-owned fields** (`projects.current_stage`, `status` = active/completed) cannot be set by
   the API role. The worker will own them in Phase 3.
5. **Application role** (`researcher`/`admin`) comes from Clerk `publicMetadata` via a custom session
   claim, never from user-editable rows.

## Frontend structure (Phase 1)

```
frontend/src/
  app/
    page.tsx                      landing (server component + client motion islands)
    sign-in, sign-up              Clerk components inside the branded AuthShell
    (app)/layout.tsx              sidebar shell; every page is wrapped in Suspense (Next 16 cacheComponents)
    (app)/dashboard               summary, status distribution, recent projects, activity
    (app)/projects                library: URL-synced filters/search, infinite pagination
    (app)/projects/new            react-hook-form + zod form
    (app)/projects/[id]           research workspace
    (app)/settings                account, Clerk <UserProfile/>, theme
  components/ui                   shadcn/ui primitives (generated, lightly patched)
  components/research             domain components (status badge, pipeline rail, activity, actions…)
  components/marketing            landing and auth presentation
  lib/api.ts                      typed API client      lib/queries.ts  TanStack Query hooks
  lib/research.ts                 stage/status metadata lib/validation.ts zod schemas mirroring the API
```

Data flow: component → TanStack Query hook → `api.*` (Clerk token) → FastAPI. Mutations invalidate
the project lists, summary, activity and the project's own queries, so every view stays consistent
without manual refreshes.
