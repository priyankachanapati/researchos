# ResearchOS

**Agentic AI-Based System for Automated Scientific Research** — Major Project, Batch 12A,
Dept. of CSIT, MVGR College of Engineering.

Eight specialised agents (planning, literature analysis, synthesis, gap identification, experiment
design, coding, results analysis, report generation) coordinated by an Adaptive Research Controller,
with evidence-grounded RAG, neuro-symbolic validation, energy awareness and human-in-the-loop approvals.

> **Status: all ten phases are implemented and tested; the application runs locally.** Phases 0–9 build the
> agents, the evidence-grounded RAG, the symbolic rule checks, the human checkpoints, the controller and the
> energy dashboard, each verified live from a research question to an approved, exported report. Phase 10
> adds evaluation ([EVALUATION](docs/EVALUATION.md)), hardening, a security review, end-to-end tests and
> one-command local start-up. Public deployment is **deferred** (files kept, see
> [DEPLOYMENT_GUIDE](docs/DEPLOYMENT_GUIDE.md)). Agents need `GROQ_API_KEY` and/or `GEMINI_API_KEY`
> (and `E2B_API_KEY` for experiments) in `backend/.env`; without them the UI says so.

## Repository layout

```
researchos/
  frontend/     Next.js 16 (App Router) + TypeScript + Tailwind + shadcn/ui + Clerk
  backend/      FastAPI API service + agent worker (python -m app.worker)
  supabase/     SQL migrations — the single source of truth for the schema
  docs/         Architecture, plan, schema, API, security, testing, deployment docs
  scripts/      local.sh: start, check and stop the whole app locally
  deploy/       Deferred deployment files (Oracle VM docker compose); render.yaml at the root
  .github/      CI (lint, type-check, tests, build)
```

## Quick start (local)

Prerequisites: Docker Desktop, Node 24+, Python 3.12 with [uv](https://docs.astral.sh/uv/), a Clerk
development application, and on macOS `brew install pango`. Full instructions and a demo checklist:
**[docs/LOCAL_RUN_AND_DEMO.md](docs/LOCAL_RUN_AND_DEMO.md)**.

```bash
cp backend/.env.example backend/.env && cp frontend/.env.example frontend/.env.local   # fill in keys
(cd backend && uv sync) && (cd frontend && npm install)
./scripts/local.sh doctor          # checks tools, files and keys
./scripts/local.sh start           # Postgres → API :8000 → agent worker → website :3000
./scripts/local.sh status          # / logs worker / stop
```

## Tests

```bash
cd backend && eval "$(./scripts/test-db.sh)" && uv run pytest     # 261 tests
cd frontend && npm test                                             # 88 tests
cd frontend && npm run e2e                                          # 6 browser tests (app running)
cd frontend && npm run e2e:live                                     # 2 live tests (uses LLM quota)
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
| [LOCAL_RUN_AND_DEMO](docs/LOCAL_RUN_AND_DEMO.md) | Run locally, troubleshoot, demonstration checklist |
| [DEPLOYMENT_GUIDE](docs/DEPLOYMENT_GUIDE.md) | Deferred: Clerk, Supabase, Vercel, backend hosting |
| [EVALUATION](docs/EVALUATION.md) | Traceability, repeatability, efficiency results |
| [ENVIRONMENT_VARIABLES](docs/ENVIRONMENT_VARIABLES.md) | Every variable, where it lives |
| [RAG_EVALUATION](docs/RAG_EVALUATION.md) | Retrieval evaluation, ablations, calibration |
| [DESIGN_SYSTEM](docs/DESIGN_SYSTEM.md) | Tokens, typography, components, motion rules |
| [DEVELOPMENT_LOG](docs/DEVELOPMENT_LOG.md) | Chronological change log |
