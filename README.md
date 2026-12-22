# ResearchOS

**Agentic AI-Based System for Automated Scientific Research** — Major Project, Batch 12A,
Dept. of CSIT, MVGR College of Engineering.

Eight specialised agents (planning, literature analysis, synthesis, gap identification, experiment
design, coding, results analysis, report generation) coordinated by an Adaptive Research Controller,
with evidence-grounded RAG, neuro-symbolic validation, energy awareness and human-in-the-loop approvals.

> **Current status: Phases 0–2 complete** (foundations, design system, software AI/ML knowledge base with
> evaluated hybrid retrieval: [RAG_EVALUATION](docs/RAG_EVALUATION.md)). Authentication, RLS-protected
> data, the landing page, dashboard, project library, research workspace and settings are implemented
> and tested (unit, component and API tests) and verified in the browser with a real sign-in, as is the
> knowledge base (retrieval, confidence, refusal). Grounded answer generation is implemented but needs
> `ANTHROPIC_API_KEY`. **No agents or experiment execution yet** (Phases 3–9).
> See [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md).

## Repository layout

```
researchos/
  frontend/     Next.js 16 (App Router) + TypeScript + Tailwind + shadcn/ui + Clerk
  backend/      FastAPI API service (agent worker added in Phase 3)
  supabase/     SQL migrations — the single source of truth for the schema
  docs/         Architecture, plan, schema, API, security, testing, deployment docs
  .github/      CI (lint, type-check, tests, build)
```

## Quick start (local development)

Prerequisites: Node 24+, Python 3.12 with [uv](https://docs.astral.sh/uv/), Docker, a Clerk
application and a Supabase project (see [docs/DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md)).

```bash
# 1. Database: apply migrations to your Supabase project
supabase db push --db-url "$SUPABASE_DB_URL"

# 2. Backend
cd backend && cp .env.example .env   # fill in values
uv sync
uv run uvicorn app.main:create_app --factory --reload --port 8000

# 3. Frontend
cd frontend && cp .env.example .env.local   # fill in values
npm install
npm run dev
```

## Tests

```bash
cd backend && eval "$(./scripts/test-db.sh)" && uv run pytest
cd frontend && npm test
```

## Documentation

| Doc | Purpose |
|---|---|
| [ARCHITECTURE_PROPOSAL](docs/ARCHITECTURE_PROPOSAL.md) | Approved baseline design |
| [PROJECT_ARCHITECTURE](docs/PROJECT_ARCHITECTURE.md) | System architecture and implementation status |
| [IMPLEMENTATION_PLAN](docs/IMPLEMENTATION_PLAN.md) | Phase roadmap and progress |
| [DATABASE_SCHEMA](docs/DATABASE_SCHEMA.md) | Tables, RLS policies, grants |
| [API_DOCUMENTATION](docs/API_DOCUMENTATION.md) | REST endpoints |
| [AGENT_ARCHITECTURE](docs/AGENT_ARCHITECTURE.md) | Agents, controller, HITL |
| [RAG_ARCHITECTURE](docs/RAG_ARCHITECTURE.md) | Retrieval design |
| [SECURITY_DOCUMENTATION](docs/SECURITY_DOCUMENTATION.md) | Auth, authorization, threat model |
| [TESTING_DOCUMENTATION](docs/TESTING_DOCUMENTATION.md) | Test strategy and how to run tests |
| [DEPLOYMENT_GUIDE](docs/DEPLOYMENT_GUIDE.md) | Clerk, Supabase, Vercel, backend hosting |
| [ENVIRONMENT_VARIABLES](docs/ENVIRONMENT_VARIABLES.md) | Every variable, where it lives |
| [RAG_EVALUATION](docs/RAG_EVALUATION.md) | Retrieval evaluation, ablations, calibration |
| [DESIGN_SYSTEM](docs/DESIGN_SYSTEM.md) | Tokens, typography, components, motion rules |
| [DEVELOPMENT_LOG](docs/DEVELOPMENT_LOG.md) | Chronological change log |
