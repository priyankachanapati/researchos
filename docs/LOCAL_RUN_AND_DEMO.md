# Running and demonstrating ResearchOS locally

ResearchOS runs fully on one laptop: a local Postgres (Docker), the FastAPI **API**, the agent
**worker**, and the Next.js **website**. Cloud services are used only through their APIs: Clerk (sign-in),
Groq/Gemini (LLMs), E2B (experiment sandbox) and the scholarly databases. Deployment to a public host is a
deferred phase ([DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)); nothing here needs it.

## 1. One-time setup

Prerequisites: macOS or Linux, **Docker Desktop** (running), **Node 24+**, **Python 3.12** with
[uv](https://docs.astral.sh/uv/), and on macOS `brew install pango` (PDF export).

```bash
cd researchos
cp backend/.env.example backend/.env            # then fill in the values below
cp frontend/.env.example frontend/.env.local    # then fill in the Clerk keys
(cd backend && uv sync)
(cd frontend && npm install)
```

| File | Variable | Value |
|---|---|---|
| `backend/.env` | `DATABASE_URL` | `postgresql+psycopg://postgres:postgres@127.0.0.1:54329/researchos_dev` (local database) |
| | `CLERK_ISSUER` | your Clerk instance's Frontend API URL |
| | `GROQ_API_KEY`, `GEMINI_API_KEY` | at least one; both gives automatic fallback |
| | `E2B_API_KEY` | needed to run experiment code |
| `frontend/.env.local` | `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | Clerk development keys |
| | `NEXT_PUBLIC_API_URL` | `http://localhost:8000` |

Keys are typed into these git-ignored files only. See [ENVIRONMENT_VARIABLES.md](ENVIRONMENT_VARIABLES.md).

The software knowledge base (about 7,756 passages) lives in the local database. On a fresh database,
build it once with `(cd backend && uv run python -m app.rag.ingest)`. This takes a while; it downloads
official documentation.

## 2. Start, check, stop

```bash
./scripts/local.sh doctor     # checks tools, files and keys (prints no secret values)
./scripts/local.sh start      # database → API → worker → website, waits until each is ready
```

Open **http://localhost:3000**. For a demo, use the optimised website build (pages load faster):

```bash
FRONTEND_MODE=prod ./scripts/local.sh start
```

| Command | What it does |
|---|---|
| `./scripts/local.sh status` | Shows database, API (with its health check), worker and website |
| `./scripts/local.sh logs worker` | Follows a log (`api`, `worker`, `frontend`); logs are in `.local/logs/` |
| `./scripts/local.sh stop` | Stops website, worker and API (the worker finishes its current step) |
| `./scripts/local.sh stop --all` | Also stops the database container; its data is kept |
| `./scripts/local.sh restart` | Stop, then start |

Without the script, use four terminals:

```bash
cd backend && ./scripts/dev-db.sh                                        # 1. database (once per boot)
cd backend && uv run uvicorn app.main:create_app --factory --port 8000   # 2. API
cd backend && uv run python -m app.worker                                # 3. agent worker
cd frontend && npm run dev                                               # 4. website
```

Health check: `curl localhost:8000/health/ready` → `{"status":"ok","database":true}`.

## 3. Tests

```bash
cd backend && eval "$(./scripts/test-db.sh)" && uv run pytest    # 261 tests (+3 live E2B, skipped by default)
cd frontend && npm test && npm run lint && npm run typecheck       # 88 component and unit tests
cd frontend && npm run e2e         # 6 browser tests against the running app (start it first)
cd frontend && npm run e2e:live    # live agents: grounded KB answer + a run up to the plan gate (uses LLM quota)
```

The E2E tests sign in as a Clerk test user (`researchos-e2e+clerk_test@example.com`, development instance
only) and delete the projects they create.

## 4. Demonstration checklist

Before the audience arrives:
- [ ] Docker Desktop is running; `./scripts/local.sh doctor` says **Ready**.
- [ ] `FRONTEND_MODE=prod ./scripts/local.sh start`, then `./scripts/local.sh status` shows four green lines.
- [ ] Sign in at http://localhost:3000 and open the dashboard once (warms the pages).
- [ ] Ask one question in the Knowledge base to confirm the LLM keys work (free tiers can be busy).
- [ ] Have a completed project ready: *Feature scaling for k-NN* has data in every tab, including Energy
      and the controller (*Hybrid retrieval for API-documentation RAG* predates energy tracking, so its
      Energy tab is empty). Keep its Report tab open in a second browser tab.

Suggested flow (about 15 minutes):
1. **Landing and sign-in.** Clerk authentication; protected pages redirect to sign-in.
2. **Dashboard and projects.** Status counts, recent activity, search and status filters.
3. **Knowledge base.** Ask "How do I standardize features with StandardScaler in scikit-learn?". The
   answer is grounded in official documentation, each sentence cites a passage, and there is a confidence
   score. A question outside the corpus is refused ("Not enough evidence").
4. **New project, live.** Create a project and click **Start research**. Within seconds the Planning agent
   produces a plan. The pipeline rail shows *Waiting for your approval*.
5. **Research plan tab.** The plan, its version history, and the **Rule checks** (neuro-symbolic
   validation) with pass/fail traces. Show *Request changes* and point out that a revision creates v2.
6. **Completed project (*Feature scaling for k-NN*), stage by stage** (saves waiting on rate-limited APIs):
   - **Literature**: verified papers (DOI/arXiv metadata) and verbatim-checked quotes.
   - **Synthesis**: claims linked to evidence.
   - **Gaps**: rule-assigned gap types, search-bounded novelty, the human gap-selection checkpoint.
   - **Experiment**: the design, generated code with knowledge-base citations, static safety checks,
     the code approval gate, sandbox runs in E2B with the network off.
   - **Results**: statistics computed by code; the rule that rejects any number not found in the data.
   - **Report**: references rendered from metadata, the final review gate, **PDF** and **DOCX** export.
   - **Energy**: measured (tokens, latency, sandbox CPU/memory) versus estimated (CodeCarbon) values.
   - **Agent activity**: the event timeline and the Adaptive Research Controller findings (bias, quality,
     drift), with rollback to an earlier stage.
7. **Approvals inbox.** All pending human checkpoints across projects.
8. **Evaluation.** [EVALUATION.md](EVALUATION.md): traceability (100% and 96.7%), repeatability (quality
   metrics reproduced exactly), efficiency (tokens and energy per stage).
9. **Close.** Cancel the live run from step 4, or leave it as an example of a pending approval.

If something goes wrong during the demo:

| Symptom | Fix |
|---|---|
| "Start research" disabled with a key icon | The API has no LLM key: check `backend/.env`, then `./scripts/local.sh restart` |
| Run stays at a stage, nothing in the activity feed | `./scripts/local.sh status`; if the worker is down, `./scripts/local.sh restart`. Jobs live in Postgres and resume |
| A stage fails with "All model providers failed" | Free-tier rate limit or provider overload (the worker already retried with backoff). Wait a minute and press the **Continue: …** button for that stage |
| "You already have 2 active run(s)" | Cancel an older run (limit `MAX_ACTIVE_RUNS_PER_USER`) |
| Sign-in page does not load | No internet or Clerk unreachable: Clerk is a hosted service |
| PDF export fails on macOS | `brew install pango` |
| Port 3000 or 8000 already in use | Another copy is running: `./scripts/local.sh stop`, or stop the other program |
