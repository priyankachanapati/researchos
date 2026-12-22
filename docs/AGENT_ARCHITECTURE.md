# Agent Architecture

**Status: 🟡 Phase 3 implemented.** The orchestration core and the **Research Planning Agent** are built
and tested end to end with a human approval checkpoint. The other seven agents and the Adaptive Research
Controller arrive in Phases 4–9 ([IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)).

Approved design: [ARCHITECTURE_PROPOSAL.md](ARCHITECTURE_PROPOSAL.md) §3 (agents), §9 (communication),
§10 (HITL), §12 (controller), §13 (neuro-symbolic), §14 (energy).

## Runtime topology

```
Browser ──REST──▶ FastAPI (API)                     Worker process (python -m app.worker)
                    │ start run / decide                │ claim job (FOR UPDATE SKIP LOCKED)
                    ▼                                   ▼
              Postgres: workflow_runs, jobs ◀──── LangGraph graph ── Groq → Gemini (JSON schema)
                        agent_events, approvals        │ checkpoints → schema `langgraph`
                        research_plans, rule_evaluations, llm_calls
```

- **The API never runs agents.** It validates the request, writes the run, the job and a `run.queued`
  event in one transaction, and returns. All agent work happens in the separate worker process.
- **Job queue** (`app/orchestration/jobs.py`): Postgres table `jobs`, claimed with `FOR UPDATE SKIP LOCKED`.
  Each claim takes a 300 s lease, renewed by a heartbeat. Jobs whose lease expired (crashed worker) are
  reclaimed. Retries use exponential backoff (10 s · 2^(attempt−1)) up to `max_attempts` (default 3).
- **Durable execution:** the LangGraph graph is checkpointed after every node with `AsyncPostgresSaver`
  in a private `langgraph` schema (no grants to API roles). A run that waits for approval holds no
  process or connection: it is resumed from its checkpoint by a `run.resume` job when the human decides.
  A worker that dies mid-node is recovered: the job is reclaimed and the graph re-runs from the last checkpoint.

## Workflow graph (Phase 3)

```
START → plan → review ──approve──▶ finalize → END   (run completed_through = planning)
                 │  ──revise───▶ plan (new version, feedback in prompt)
                 └─ ──reject───▶ close → END        (run cancelled, plan rejected)
```

| Node | What it does |
|---|---|
| `plan` | Opens a `stage_executions` row, calls the Planning Agent, saves the plan as a new version, evaluates the symbolic rules, stores the trace, opens an approval. |
| `review` | `interrupt()` — the graph pauses until a `run.resume` job carries the human decision. Marks the plan superseded/rejected on revise/reject. |
| `finalize` | Marks the approved version `approved` (others `superseded`), completes the stage and run, sets the project to *paused at planning* until Phase 4 adds the next stage. |
| `close` | Rejection: cancels the run and pauses the project. |

State (`WorkflowState`) holds only ids and the decision; every artifact lives in its own table, so the
checkpoint stays small and all content is queryable and auditable.

## Research Planning Agent (`app/agents/planning.py`)

- **Input:** the latest research question version, project title, description and research type, the
  required stage list for that type, and on revision the previous plan plus the researcher's feedback.
  Untrusted text is placed in tagged blocks (`<research_question>`, `<researcher_feedback>`, …) and the
  system prompt tells the model to treat them as data.
- **Output:** a Pydantic schema `ResearchPlanDraft` (objectives with success criteria, sub-questions,
  stages mapped to objectives, literature search queries, scope, resources, expected outcomes, risks,
  assumptions). The schema is sent to the provider's structured-output mode and every reply is
  validated with Pydantic, so an agent only ever receives a plan of that exact shape.
- **Models:** the provider chain in `app/llm/client.py` (see below).
- **Neuro-symbolic repair loop:** after each draft the rule engine runs. If a blocking rule fails, the
  violations are fed back to the model (`<rule_violations>`) for up to 2 repairs (`rules.repair`
  events). If it still fails, the plan is shown to the researcher with the failing rules and approval is blocked.
- The agent never invents literature: it only proposes search queries. Papers are retrieved in Phase 4.

## LLM providers (`app/llm/client.py`)

| Order | Provider | Default model | Structured output |
|---|---|---|---|
| 1 (primary) | Groq | `openai/gpt-oss-120b` (`LLM_PRIMARY_MODEL`) | `json_schema`, strict mode |
| 2 (fallback) | Google Gemini | `gemini-3.5-flash-lite` (`LLM_FALLBACK_MODEL`) | `response_json_schema` |

- The Pydantic schema is converted to a self-contained JSON Schema (refs inlined, all fields
  required, closed objects for Groq strict mode); length limits are enforced afterwards by Pydantic.
- **Fallback:** any Groq failure (429 rate limit, 5xx, timeout, connection error, rejected request,
  schema-invalid output) moves to Gemini. If every provider fails, the error is *retryable* when any
  failure was transient, so the job queue retries later with backoff; auth failures everywhere are permanent.
- Every attempt is metered in `llm_calls` with its `provider`, so fallbacks are visible per run.
- Either key alone works (single-provider chain). Free tiers have low per-minute and per-day limits.

## Symbolic rule engine (`app/symbolic/`)

Rules are data (`rules/plan.toml`: id, version, severity, title, description, rationale) bound to
named, pure, deterministic check functions (`checks.py`). Every evaluation is stored in
`rule_evaluations` with the rule version, verdict, explanation and details, and shown in the UI as the
rule trace. `GET /v1/rules` publishes the catalogue.

| Rule | Severity | Checks |
|---|---|---|
| PLAN-001 | error | Each objective is referenced by at least one pipeline stage |
| PLAN-002 | error | Stages and sub-questions reference only existing objective ids; ids are unique |
| PLAN-003 | error | Exactly the required stages for the research type, in pipeline order |
| PLAN-004 | error | 3–8 distinct search queries, each 3–200 characters |
| PLAN-005 | error | 2–6 objectives, each with a success criterion, and at least one sub-question |
| PLAN-006 | warning | The restated question keeps at least half of the original's key terms |
| PLAN-007 | warning | AI/ML plans name a dataset and a library; literature-only plans name a literature source and no compute |
| PLAN-008 | warning | At least one expected outcome and one risk with a mitigation |
| APPROVAL-001 | error | A plan with a failing blocking rule cannot be approved (enforced in the API) |

## Human-in-the-loop

- `approvals` rows are created idempotently per (run, gate, target). Decisions go **only** through
  `POST /v1/approvals/{id}/decision`: users have no direct UPDATE grant on `approvals`.
- A decision is atomic: approval row locked, status written, optional edited plan saved as a
  user-authored version (validated and rule-checked), and the `run.resume` job enqueued, all in one transaction.
- Decisions: **approve** (blocked by APPROVAL-001 when rules fail), **request revision** (feedback
  required, the agent redrafts with it), **reject** (closes the run). Editing a plan before approving
  is supported by the API (`edited_plan`); an in-app editor is planned.

## Observability and metering

- `agent_events`: append-only (update trigger) log of every step: `run.queued`, `run.started`,
  `stage.started`, `llm.call`, `rules.repair`, `plan.created`, `approval.requested`, `approval.decided`,
  `retry.scheduled`, `stage.failed`, `run.failed`, `run.completed`, `run.cancelled`, `run.closed`.
- `llm_calls`: provider, model, purpose, input/output and cache tokens, latency, prompt hash, status,
  per run and stage. The basis for the energy estimates in Phase 9.
- The monitor page polls `GET /v1/runs/{id}/events?after_id=` every 1.5 s while a run is active (see the
  Realtime deviation in DEVELOPMENT_LOG.md).

## Failure handling

| Failure | Behaviour |
|---|---|
| Rate limit, connection error, 5xx, empty parse | Retryable: job retried with backoff, `retry.scheduled` event |
| Model refusal, other 4xx, missing API key, missing project, invalid input | Permanent: run failed with the reason shown in the UI |
| Worker crash / lost lease | Job reclaimed after lease expiry; graph resumes from its checkpoint |
| Run cancelled while a job is queued | Queued jobs failed; the worker skips terminal runs |
