# ResearchOS

[![CI](https://github.com/priyankachanapati/researchos/actions/workflows/ci.yml/badge.svg)](https://github.com/priyankachanapati/researchos/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**An agentic AI system for evidence-grounded scientific research.** Eight specialised agents take a
research question through planning, literature review, synthesis, gap identification, experiment
design, coding, results analysis and report writing, and **stop at five checkpoints for a human
decision**. Every claim links to its source, rules check what the models produce, and experiment code
runs only in an isolated sandbox.

Major Project, Batch 12A, Dept. of CSIT, MVGR College of Engineering (A).

![Project workspace: eight agents in sequence with human checkpoints](docs/images/pipeline.png)

| Cited answers from the documentation knowledge base | Research gaps backed by verified quotes |
|---|---|
| ![Grounded answer with citations and a confidence breakdown](docs/images/knowledge-base.png) | ![Research gaps with supporting evidence and the selected gap](docs/images/research-gaps.png) |

![Approved report with rule checks and PDF/DOCX export](docs/images/report.png)

## What it does

- **Eight agents, five human checkpoints.** The run pauses after the plan, gap identification,
  experiment design, coding and the report. At each one the researcher approves, requests changes (with
  feedback the agent must address), or rejects. Runs are checkpointed, so a paused run resumes exactly
  where it stopped.
- **Verified literature.** Papers are searched in arXiv, Semantic Scholar and OpenAlex, verified against
  Crossref, DataCite or arXiv, and read from open-access full text. Every quoted limitation is matched
  word for word against the paper.
- **Documentation RAG that refuses.** 7,756 passages from 10 official AI/ML documentation sources, searched
  with dense and keyword retrieval, reciprocal-rank fusion and a cross-encoder reranker. A calibrated
  threshold makes it answer "not enough evidence" instead of guessing. The experiment-coding agent cites
  it too.
- **Neuro-symbolic validation.** Readable rules check every plan, literature review, gap set, analysis and
  report, with each pass or fail stored as a trace. Failed drafts are repaired, or blocked from approval.
- **Sandboxed experiments.** Generated code is statically checked, then runs only in E2B sandboxes with the
  network turned off.
- **Numbers come from data.** Statistics (tests, confidence intervals, Holm correction) are computed by
  code; the agent only interprets them, and any number not found in the data is rejected.
- **Reports with real references.** References are rendered from paper metadata, never written by the
  model; a final human review gates the report; PDF and DOCX export.
- **Adaptive Research Controller.** Flags source bias, weak evidence and drift from the question, proposes
  plan changes, and supports rollback to an earlier stage.
- **Cost and energy awareness.** Tokens, latency and sandbox CPU/memory are measured per stage; local
  compute energy is estimated with CodeCarbon and labelled as an estimate.

**Evaluation** ([docs/EVALUATION.md](docs/EVALUATION.md)): on two complete runs with real providers,
traceability was 100% and 96.7%, and re-running the experiments in fresh sandboxes reproduced every
quality metric exactly.

**Limitations:** runs locally (public deployment is planned, not done); progress updates use polling;
rules do not catch an invented claim that carries no number and no citation; Semantic Scholar is
rate-limited without an API key. See [docs/DEVELOPMENT_LOG.md](docs/DEVELOPMENT_LOG.md) for details.

## Architecture

```mermaid
flowchart LR
  B[Browser] --> W["Next.js website<br/>(Clerk sign-in)"]
  W -->|"REST + JWT"| A[FastAPI API]
  A --> P[("PostgreSQL + pgvector<br/>data · job queue · LangGraph checkpoints<br/>row-level security")]
  K["Agent worker<br/>LangGraph: 8 agents, rules, controller"] --> P
  K --> L["LLMs: Groq → Gemini fallback"]
  K --> S["E2B sandbox<br/>(network off)"]
  K --> R["arXiv · Semantic Scholar · OpenAlex<br/>Crossref · DataCite"]
```

The API and the worker never call each other: the API writes jobs to Postgres and the worker claims them,
so a stopped worker loses nothing. Details: [PROJECT_ARCHITECTURE](docs/PROJECT_ARCHITECTURE.md),
[AGENT_ARCHITECTURE](docs/AGENT_ARCHITECTURE.md), [RAG_ARCHITECTURE](docs/RAG_ARCHITECTURE.md).

## Tech stack

| Area | Technologies |
|---|---|
| Frontend | Next.js 16 (App Router), React, TypeScript, Tailwind CSS, shadcn/ui (Radix), TanStack Query, React Hook Form + Zod, Motion |
| Backend | Python 3.12, FastAPI, Pydantic, async SQLAlchemy, psycopg 3 |
| Agents and AI | LangGraph with Postgres checkpoints, Groq (primary) and Google Gemini (fallback), schema-constrained JSON output |
| Retrieval | PostgreSQL full-text search + pgvector, fastembed (bge-small embeddings, MiniLM cross-encoder), reciprocal-rank fusion |
| Experiments and reports | E2B code sandbox, SciPy, Matplotlib, PyMuPDF, WeasyPrint (PDF), python-docx (DOCX), CodeCarbon |
| Data and auth | PostgreSQL 17 (Supabase-compatible migrations), row-level security, Clerk |
| Quality | pytest (263 tests), Vitest (88), Playwright end-to-end, Ruff, mypy, ESLint, GitHub Actions CI |

## Running it locally

**You need:** Docker Desktop, Node 24+, Python 3.12 with [uv](https://docs.astral.sh/uv/), and on macOS
`brew install pango` (PDF export). Plus free accounts for **Clerk** (sign-in), **Groq** and/or
**Google Gemini** (LLMs) and **E2B** (experiment sandbox). Keys go in local `.env` files only, which are
git-ignored.

```bash
cp backend/.env.example backend/.env && cp frontend/.env.example frontend/.env.local   # fill in your keys
(cd backend && uv sync) && (cd frontend && npm install)
./scripts/local.sh doctor          # checks tools, files and keys (prints no secret values)
./scripts/local.sh start           # Postgres → API :8000 → agent worker → website :3000
```

Then open http://localhost:3000. On a fresh database, build the documentation knowledge base once with
`(cd backend && uv run python -m app.rag.ingest)`. Full instructions, troubleshooting and a demo
checklist: **[docs/LOCAL_RUN_AND_DEMO.md](docs/LOCAL_RUN_AND_DEMO.md)**.

## Tests

```bash
cd backend && eval "$(./scripts/test-db.sh)" && uv run pytest     # 263 tests (Postgres in Docker)
cd frontend && npm test                                             # 88 component and unit tests
cd frontend && npm run e2e                                          # 6 browser tests (app running)
cd frontend && npm run e2e:live                                     # 2 live tests (uses LLM quota)
```

## Repository layout

```
researchos/
  frontend/     Next.js website
  backend/      FastAPI API and the agent worker (python -m app.worker)
  supabase/     SQL migrations: the single source of truth for the schema
  docs/         Architecture, schema, API, security, testing, evaluation and run guides
  scripts/      local.sh: start, check and stop the whole app locally
  deploy/       Deployment files for a later phase (Oracle VM docker compose; render.yaml at the root)
  .github/      CI: lint, type-check, tests, build
```

## Documentation

| Doc | Purpose |
|---|---|
| [PROJECT_ARCHITECTURE](docs/PROJECT_ARCHITECTURE.md) | System architecture and implementation status |
| [AGENT_ARCHITECTURE](docs/AGENT_ARCHITECTURE.md) | Agents, controller, human checkpoints |
| [RAG_ARCHITECTURE](docs/RAG_ARCHITECTURE.md) | Retrieval design |
| [RAG_EVALUATION](docs/RAG_EVALUATION.md) | Retrieval evaluation, ablations, calibration |
| [EVALUATION](docs/EVALUATION.md) | Traceability, repeatability and efficiency results |
| [DATABASE_SCHEMA](docs/DATABASE_SCHEMA.md) | Tables, row-level security policies, grants |
| [API_DOCUMENTATION](docs/API_DOCUMENTATION.md) | REST endpoints |
| [SECURITY_DOCUMENTATION](docs/SECURITY_DOCUMENTATION.md) | Authentication, authorisation, threat model |
| [TESTING_DOCUMENTATION](docs/TESTING_DOCUMENTATION.md) | Test strategy and how to run tests |
| [LOCAL_RUN_AND_DEMO](docs/LOCAL_RUN_AND_DEMO.md) | Run locally, troubleshoot, demonstration checklist |
| [ENVIRONMENT_VARIABLES](docs/ENVIRONMENT_VARIABLES.md) | Every variable and where it lives |
| [DESIGN_SYSTEM](docs/DESIGN_SYSTEM.md) | Colours, typography, components, motion |
| [ARCHITECTURE_PROPOSAL](docs/ARCHITECTURE_PROPOSAL.md) | The original approved design |
| [IMPLEMENTATION_PLAN](docs/IMPLEMENTATION_PLAN.md) | Phase roadmap and progress |
| [DEVELOPMENT_LOG](docs/DEVELOPMENT_LOG.md) | Chronological change log, including problems found and fixed |
| [DEPLOYMENT_GUIDE](docs/DEPLOYMENT_GUIDE.md) | Deferred: hosting options and steps |

## Credits and licence

Developed as the major project of Batch 12A, Dept. of CSIT, MVGR College of Engineering (A). Built with AI-assisted development; the development log
records the design decisions and how each feature was verified.

Released under the [MIT License](LICENSE).
