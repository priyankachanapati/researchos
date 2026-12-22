# Deployment Guide

Target topology ([ARCHITECTURE_PROPOSAL.md §4](ARCHITECTURE_PROPOSAL.md)): Vercel (frontend), Supabase
(Postgres/Storage/Realtime), a container host for the FastAPI API and agent worker (host still to be
chosen: Railway, Render or Fly.io), E2B (sandbox, Phase 6).

## 1. Clerk
1. Create an application at clerk.com (email + any social providers you want).
2. Copy the **publishable** and **secret** keys and the **Frontend API URL** (this is `CLERK_ISSUER`).
3. Sessions → Customize session token → add the claims in SECURITY_DOCUMENTATION.md.
4. Integrations → Supabase → enable (adds `role: authenticated` to session tokens).
5. Webhooks → Add endpoint `https://<backend>/v1/webhooks/clerk` with events `user.created`,
   `user.updated`, `user.deleted`. Copy the signing secret into `CLERK_WEBHOOK_SIGNING_SECRET`.
   (For local development, expose the backend with a tunnel, or skip: `/v1/me` still creates profiles.)

## 2. Supabase
1. Create a project and note the database password.
2. Authentication → Sign In / Providers → Third-party auth → add **Clerk** with your Clerk domain.
3. Apply the migrations (Supabase CLI):
   ```bash
   brew install supabase/tap/supabase
   supabase db push --db-url "postgresql://postgres.<ref>:<password>@<region>.pooler.supabase.com:5432/postgres"
   ```
4. Use the same connection string (with the `postgresql+psycopg://` prefix) as the backend `DATABASE_URL`.

> Not yet verified against a live Supabase project. Phase 0 was verified against the local test
> database with a Supabase-compatible shim. The first live `db push` is the remaining check.

## 0. Fully local development (no Supabase needed)
```bash
cd backend && ./scripts/dev-db.sh          # local Postgres + migrations, prints DATABASE_URL
```
Put that `DATABASE_URL` and your Clerk `CLERK_ISSUER` in `backend/.env`. For Clerk you can either use
your own dev application's keys, or temporary keyless keys:
`npx clerk@latest init --accountless` (run it in a scratch folder: it also scaffolds files) and copy
`NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` / `CLERK_SECRET_KEY` into `frontend/.env.local`. The issuer is the
host encoded in the publishable key. Claim the keyless app later with `clerk auth login`.
Local development uses the test shim instead of Supabase. RLS behaves the same, but always run the
real migrations against Supabase before deploying.

## 3. Backend (local)
```bash
cd backend && cp .env.example .env && uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8000
curl localhost:8000/health/ready
# In a second terminal: the agent worker (needed for research runs)
uv run python -m app.worker
```
The worker needs a **direct or session-mode** Postgres connection (port 5432), not the transaction
pooler (6543): the LangGraph checkpointer selects its private schema through a connection startup
option (`search_path=langgraph`), which transaction pooling does not preserve. It creates its `langgraph` schema tables on first start. It stops cleanly on
SIGTERM; an interrupted job is reclaimed after its 5-minute lease.
From Phase 4 the worker also needs outbound HTTPS to arXiv, Semantic Scholar, OpenAlex, Crossref, DataCite
and open-access PDF hosts, and loads the local embedding model (`MODEL_CACHE_DIR`, ~130 MB on first use).
A literature run takes several minutes, mostly waiting on rate limits.

## 4. Frontend
Local: `cd frontend && cp .env.example .env.local && npm install && npm run dev`.
Vercel: import the repo, set **Root Directory = `frontend`**, and add the variables from
ENVIRONMENT_VARIABLES.md with `NEXT_PUBLIC_API_URL` pointing at the deployed backend.

## 5. Backend hosting (Phase 10)
A Dockerfile and host-specific steps will be added once you choose the host. Requirements: an always-on
container for the API, a second always-on process for the worker, and outbound HTTPS.

## Operational notes
- Free Supabase projects pause after a period of inactivity. Resume the project before demos.
- Add the deployed frontend origin to `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES`.
