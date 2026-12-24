# Deployment Guide

> **Status: deferred (decided 2026-12-24).** ResearchOS currently runs and is demonstrated locally; see
> [LOCAL_RUN_AND_DEMO.md](LOCAL_RUN_AND_DEMO.md). Nothing below is set up yet. The files it describes
> (`backend/Dockerfile`, `render.yaml`, `deploy/oracle/`) are kept for a later deployment phase. The
> Supabase cloud project already has the migrations and the knowledge-base data.

Target topology ([ARCHITECTURE_PROPOSAL.md §4](ARCHITECTURE_PROPOSAL.md)): Vercel Hobby (frontend),
Supabase Free (Postgres), an **Oracle Cloud Always Free VM** for the FastAPI API and the agent worker
(§6, chosen 2026-12-24 for $0 hosting), E2B (sandbox). Render (§5) remains documented as a paid
alternative (Starter plan, about $7/month per service); it is not used.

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

> Migrations are applied in filename order (`supabase/migrations/`, through `…1000_evaluation`). They
> were verified against the local test database with a Supabase-compatible shim; the first push to the
> live project is part of the Phase 10 deployment.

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

## 5. Backend on Render (paid alternative, not used)

One image (`backend/Dockerfile`) runs both processes; `render.yaml` at the repository root is a Render
**Blueprint** that creates them:

| Service | Type | Command | Plan |
|---|---|---|---|
| `researchos-api` | Web service | uvicorn (Dockerfile `CMD`), health check `/health/ready` | Starter (always on) |
| `researchos-worker` | Background worker | `python -m app.worker` | Starter (always on) |

The image installs WeasyPrint's system libraries and bakes in the embedding and reranking models, runs as
a non-root user, and contains no secrets. Both services run in Render's Singapore region (closest to the
Supabase project and to India).

Steps:
1. Push the repository to GitHub (private).
2. Render → New → **Blueprint** → select the repository. Render reads `render.yaml` and asks for every
   variable marked `sync: false`: `DATABASE_URL` (Supabase **session pooler**, port 5432, with the
   `postgresql+psycopg://` prefix), `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES` and `CORS_ORIGINS` (the
   Vercel URL), `GROQ_API_KEY`, `GEMINI_API_KEY`, `E2B_API_KEY`, optionally
   `CLERK_WEBHOOK_SIGNING_SECRET` and `SEMANTIC_SCHOLAR_API_KEY`. Enter them in Render's dashboard only.
3. After the first deploy: `curl https://<api>.onrender.com/health/ready`.
4. Kill switch: set `AGENTS_ENABLED=false` on both services to stop new runs without a redeploy of code.

Why the session pooler: Render has no IPv6 egress and Supabase's direct host is IPv6-only on the free
plan; the transaction pooler (6543) breaks the worker's LangGraph checkpointer (see §3).

## 6. Backend on an Oracle Cloud Always Free VM ($0, chosen)

Why: the worker is a long-running process (it polls `public.jobs` every second and holds a 5-minute
lease while a job runs), so serverless platforms (Vercel functions: 300 s max on Hobby) and free plans
that sleep or have no background workers (Render Free, Koyeb, Railway Free, Hugging Face cpu-basic)
cannot run it. Oracle's Always Free Arm allowance (2 OCPU / 12 GB in the home region, for the life of
the account) can, with the unchanged image: `backend/Dockerfile` builds for arm64.

```
Browser ─https─► Vercel (Next.js) ─https─► Caddy :443 ─► api :8000 ┐  same image,
                                           (Oracle VM, docker compose) worker ┘  restart: unless-stopped
                                                              │ Postgres :5432 (session pooler) → Supabase
                                                              └ https :443 → Groq, Gemini, E2B, Clerk, scholarly APIs
```

Files: `deploy/oracle/docker-compose.yml` (api, worker, caddy), `Caddyfile`, `.env.example`,
`setup-vm.sh` (Docker, firewall, swap, automatic security updates) and `update.sh` (pull and redeploy).

### Cost rules
- Stay on the **Free Tier**: do not upgrade the account to Pay As You Go. Oracle bills only usage above
  the Always Free limits, and only on upgraded accounts.
- Oracle verifies identity with a card at sign-up (a temporary authorisation hold, per its FAQ).
- Use only Always Free shapes: `VM.Standard.A1.Flex` within 2 OCPU / 12 GB total, boot volume within
  the 200 GB block-storage allowance.

### Steps
1. **Account:** sign up at oracle.com/cloud/free. The home region is permanent; choose one near the
   Supabase project (Singapore, Mumbai or Hyderabad). A1 capacity varies by region and over time.
2. **VM:** Compute → Instances → Create: image **Ubuntu 24.04 (aarch64)**, shape **VM.Standard.A1.Flex,
   1 OCPU / 6 GB** (see *Idle reclamation*), boot volume 100 GB, public IPv4, your SSH public key.
   Networking → the subnet's Security List → add ingress rules for TCP **80** and **443** from 0.0.0.0/0.
3. **Prepare the VM:** `ssh ubuntu@<ip>`, copy `deploy/oracle/setup-vm.sh` to it and run
   `bash setup-vm.sh`; log out and in again.
4. **Code:** the repository is private. On the VM run `ssh-keygen -t ed25519`, add the public key to the
   GitHub repository as a **read-only deploy key**, then
   `git clone git@github.com:<owner>/researchos.git ~/researchos`.
5. **Secrets:** `cd ~/researchos/deploy/oracle && cp .env.example .env && nano .env && chmod 600 .env`.
   `SITE_ADDRESS` is the VM's public IP with dashes and `.sslip.io`, for example `203-0-113-10.sslip.io`
   (or a domain you own pointing at the VM).
6. **Start:** `docker compose up -d --build` (the first build takes several minutes; models are baked in).
   `docker compose ps` should show `api` as healthy; `docker compose logs worker` shows `worker … ready`.
7. **Check:** `curl https://<SITE_ADDRESS>/health/ready` → `{"status":"ok","database":true}`.
8. **Frontend:** set `NEXT_PUBLIC_API_URL=https://<SITE_ADDRESS>` in Vercel (§4); put the Vercel origin into
   `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES` in `.env` and run `docker compose up -d`.
9. **Updates:** `bash ~/researchos/deploy/oracle/update.sh`.

### Operations
- Restarts: every service has `restart: unless-stopped`, and Docker starts on boot. Jobs live in Postgres,
  so a reboot loses no work: an interrupted job is reclaimed when its lease expires and resumes from its
  LangGraph checkpoint.
- Logs: `docker compose logs -f api|worker|caddy` (rotated, 5 × 10 MB per service).
- Kill switch: set `AGENTS_ENABLED=false` in `.env` and run `docker compose up -d`.
- Monitoring: the api container's health check calls `/health/ready` every 30 s; an external uptime
  monitor on the same URL is optional.
- **Idle reclamation:** Oracle may reclaim an Always Free VM whose CPU, network **and** memory use (A1)
  all stay under 20 % for 7 days. ResearchOS needs about 1–1.5 GB, so a 1 OCPU / 6 GB VM keeps memory
  use near or above 20 %, where a 12 GB VM would look idle. Check the instance's metrics after the first
  week. A reclaimed VM is stopped; start it again from the console.
- Security: only 22, 80 and 443 are open; port 8000 is not published (Caddy reaches the api on the
  internal Docker network). Keep SSH key-only (the Ubuntu image default).

### Software knowledge base data
The documentation corpus (Corpus A: `kb_sources`, `kb_documents`, `kb_chunks`, about 7,756 chunks,
41 MB) lives in Postgres. Copy it from the local database instead of re-ingesting:
```bash
pg_dump --data-only --table=public.kb_sources --table=public.kb_documents --table=public.kb_chunks \
  "<local DATABASE_URL>" | psql "<Supabase session pooler URL>"
```
(Re-ingesting with `python -m app.rag.ingest` also works but takes longer.)

### Clerk in production
Keyless development keys do not work on a deployed site. Use the Clerk application's own keys
(publishable key in Vercel, `CLERK_ISSUER` in the VM's `.env`) and add the Vercel domain to the
application. ResearchOS uses the claimed "ResearchOS" development instance
(`https://mint-arachnid-9495.clerk.accounts.dev`); a production instance would need a domain you own.

## Operational notes
- Free Supabase projects pause after a period of inactivity. Resume the project before demos.
- Add the deployed frontend origin to `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES`.
