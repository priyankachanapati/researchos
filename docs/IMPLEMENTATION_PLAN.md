# Implementation Plan

Baseline: [ARCHITECTURE_PROPOSAL.md §18](ARCHITECTURE_PROPOSAL.md) (approved 2026-12-22).
Status legend: ✅ Implemented & tested · 🟡 Partial · ⏳ Planned

| Phase | Scope | Status |
|---|---|---|
| 0. Foundations | Monorepo, git, docs, core migrations + RLS, Clerk in Next.js, FastAPI Clerk JWT verification, CI, authz tests | ✅ 2026-12-22 |
| 1. Design system & shell | shadcn/ui theme, landing, app shell, dashboard, project creation/list/detail UI, component tests | ✅ 2026-12-22 (browser-verified) |
| 2. Software KB RAG | Ingestion, chunking, embeddings (pgvector), hybrid search, reranker, confidence + refusal, "Ask the KB" | ✅ 2026-12-22 (answer generation awaits an API key) |
| 3. Orchestration core | Job queue + worker, LangGraph, checkpoints, agent events (polled), approvals, rule engine, LLM metering, Planning agent | ✅ 2026-12-23 (live-verified with Groq + Gemini) |
| 4. Literature & synthesis | Scholarly APIs, PDF pipeline, literature evidence index, Literature + Synthesis agents | ✅ 2026-12-23 (live-verified) |
| 5. Gap identification | Gap agent, search-bounded novelty checks, taxonomy rules, gap selection | ✅ 2026-12-23 (live-verified) |
| 6. Experiment design, coding, sandbox | Design agent, Coding agent with KB citations, static checks, E2B sandbox | ✅ 2026-12-23 (live E2B run verified) |
| 7. Results analysis | Statistics, charts, number-matching rule | ✅ 2026-12-23 (live-verified) |
| 8. Report | Report agent, deterministic references, PDF/DOCX export | ✅ 2026-12-23 (live-verified through the final review) |
| 9. Controller & energy | Bias/inconsistency detection, plan changes, rollback, energy dashboard | ✅ 2026-12-24 (live-verified on a new project) |
| 10. Hardening & evaluation | Playwright E2E, security review, evaluation metrics, local run tooling; deployment deferred | ✅ 2026-12-24 (deployment deferred) |

## Phase 0 — Foundations (✅ complete)

**Purpose.** Establish identity, data isolation and quality gates before any AI features, so every
later phase inherits authentication, RLS and auditing.

**Delivered**
- `supabase/migrations/20261222000100_foundations.sql`: `profiles`, `projects`, `research_questions`
  (versioned), append-only `audit_log` written by triggers, RLS on every table, column-level grants.
- Backend: Clerk JWT verification (JWKS, RS256, iss/exp/nbf/azp/sub), RLS-scoped DB transactions,
  `/v1/me` and `/v1/projects` CRUD, research-question revisions, per-project audit trail.
- Frontend: Clerk provider, `proxy.ts` route protection, sign-in/up pages, authenticated shell,
  dashboard that reads real data from the API (loading/error/empty states), typed API client.
- CI: ruff, mypy (strict), pytest with Postgres service; eslint, tsc, vitest, next build.

**Verification**
- Backend: 37 tests pass (token verification incl. forged/expired/alg-confusion/azp; API isolation
  between two users; direct-SQL RLS tests; append-only audit; ORM ↔ migration alignment).
- Frontend: 6 unit tests pass; lint, type-check and production build pass; `next start` confirmed
  `/dashboard` is redirected to Clerk when signed out.

**Not yet verified (needs your accounts):** a live sign-in against your Clerk instance and
migrations applied to your Supabase project. See DEPLOYMENT_GUIDE.md.

**Deliberately deferred:** Clerk webhooks (user deletion sync) → Phase 1; Dockerfiles → Phase 10.

## Phase 1 — Design system & app shell (✅ implemented and browser-verified)

**Purpose.** Give researchers a polished, fully functional workspace for managing research projects,
and set the visual language every later phase builds on.

**Delivered**
- Design system ([DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)): OKLCH tokens (light/dark), Geist / Geist Mono /
  Source Serif 4, shadcn/ui (Radix, Nova preset), motion with reduced-motion support, Clerk's official
  shadcn theme so the auth UI inherits the tokens.
- Pages: landing, branded sign-in/up, dashboard, projects (search, status filters, pagination),
  new project, project workspace (question versions, pipeline rail, audit trail, edit, archive,
  restore, delete with confirmation), settings (account, Clerk profile & security, theme).
- Backend: `GET /v1/dashboard/summary`, `GET /v1/activity`, list filters (`status`, `q`, `total`),
  Clerk webhook `POST /v1/webhooks/clerk` (Svix-verified; syncs name/email/avatar; deletes data on
  `user.deleted`). `system_transaction` now runs as `service_role`.
- Tooling: TanStack Query, react-hook-form + zod (limits mirror the API), Vitest + Testing Library + jsdom.

**Verification**
- Backend 52 tests (15 new: webhook signature + lifecycle, summary isolation, activity isolation,
  filters, LIKE-escaping). Frontend 31 tests (25 new: validation parity, formatting, badges, pipeline
  rail, activity timeline, stat cards, new-project form, archive/restore/delete confirmation).
- Lint, strict type-check and production build pass. Server-rendered pages return 200 with the
  expected content; `/dashboard` redirects when signed out.

**Browser verification (2026-12-22, local stack, Clerk keyless dev instance, real sign-up):**
landing (desktop and mobile), sign-up, dashboard (empty and with data), new project (validation errors,
both research types), workspace (create → redirect, question v2/v3 + history, edit details, archive),
projects (search with no-results state, clear filters, restore, status-tab counts), delete with
confirmation, settings (account, Clerk profile, theme), and light and dark modes at 1440 px and 375 px.
Every action was confirmed against API responses (all 2xx) and the audit trail.

Fixed during verification:
- Landing copy said "four checkpoints"; the pipeline has five (code approval added in the approved
  architecture).
- Sidebar hydration mismatch on phones: the sidebar streamed in after the provider had measured the
  viewport. Patched `components/ui/sidebar.tsx` to always render the desktop sidebar (CSS-hidden on
  mobile) plus the mobile sheet.
- Status filter tabs overflowed at 375 px, so they now scroll horizontally.
- The mobile drawer stayed open after navigation, so it now closes on link tap.
- Name and email were empty without custom session claims or webhooks. The greeting and Account tab now
  use Clerk's client-side user data, falling back to the backend copy.

**Honesty rules applied in the UI:** pipeline stages show "Not started" until the workflow engine
(Phase 3) sets `current_stage`. "Active workflows" is the real count of `active` projects (0 for now).
There are no placeholder metrics, testimonials or navigation links to unbuilt pages.

## Phase 3 — Orchestration core and Planning agent (✅ implemented; live model run pending a key)

**Built**
- Migration `…0300_orchestration`: runs, stage executions, append-only agent events, LLM call metering,
  versioned research plans, approvals, rule evaluations, job queue; private `langgraph` checkpoint schema.
- Worker process (`python -m app.worker`): Postgres job queue with leases, heartbeat, stale-lease
  reclaim, exponential backoff; LangGraph graph with Postgres checkpoints and `interrupt()` approvals.
- Research Planning Agent with schema-constrained JSON output (Groq, falling back to Gemini), and a
  neuro-symbolic repair loop driven by
  9 versioned rules (`/v1/rules`).
- API: start/cancel runs, run detail with usage, incremental events, plan versions with rule traces,
  approvals inbox and atomic decisions (approve / request revision / reject; edit-then-approve via API).
- UI: run control and live pipeline on the workspace, **Research plan** tab (plan document, version
  picker, decision panel, rule trace), **Agent activity** tab (runs, stage table, token usage, live
  event log), **Approvals** inbox with pending/history and a sidebar badge, dashboard counts.

**Verification:** backend 115 tests (33 new, including crash recovery and resume in a fresh process),
frontend 50 tests (12 new); lint, strict type-checks and production build pass. Browser-checked
without an API key: the workspace shows agents disabled with the reason, and the plan, activity and
approvals pages show their empty states. **Live verification (2026-12-23, real Groq and Gemini keys):** draft → request changes →
revised draft → approve, completed in the browser; a forced Groq failure fell back to Gemini; a KB
answer was generated with 100% verified quote citations. Details in DEVELOPMENT_LOG.md.

**Deviation from the proposal:** live events use authenticated API polling (1.5 s while a run is
active) instead of Supabase Realtime. See DEVELOPMENT_LOG.md.

## Phase 4 — Literature analysis and synthesis (✅ implemented and live-verified)

**Built**
- Migration `…0400_literature`: papers cache, paper chunks (Corpus B), project papers, search log, paper
  analyses, evidence items, syntheses, claims, claim–evidence links, `paper_hybrid_search()`; owner-only RLS.
- Scholarly clients: arXiv, Semantic Scholar, OpenAlex (search); Crossref, DataCite and arXiv (verification).
- Safe open-access PDF download and PyMuPDF extraction into section-aware passages.
- Literature Analysis agent with verbatim-quote verification; Research Synthesis agent with typed claims,
  repair loop and deterministic rule fixes; 10 new rules (LIT-001…005, SYN-001…005).
- Workflow: plan → approve → literature → synthesis; runs can continue from the approved plan.
- API: literature review, abstracts, syntheses, evidence search; run start option.
- UI: Literature tab (papers with analyses and verified quotes, exclusions with reasons, search log, rule
  checks, search box over the project's papers) and Synthesis tab (overview, themes, claims with evidence,
  rule trace, rule enforcement); "Continue: literature review" / "Re-plan" on the overview.

**Verification:** backend 168 tests, frontend 57; lint, strict type-checks and build pass. Live run with
real APIs and Groq: see DEVELOPMENT_LOG.md (8 papers, 43/43 quotes verified, 7 claims, 5 min 49 s).

**Not done in this phase (tracked):** paper-to-paper relations (`paper_relations`) and a side-by-side
compare view; reranking in Corpus B; language filtering (a non-English paper was included in the live run);
Supabase Storage for PDFs (PDFs are not stored at all).

## Phase 5 — Gap identification (✅ implemented and live-verified)

**Built**
- Migration `…0500_gaps`: versioned gap sets, research gaps with rule-assigned types, gap–evidence links,
  `literature_searches.purpose` (review / gap_check).
- Gap Identification agent with repair loop and deterministic fixes (uncited gaps removed, novelty
  wording deleted, internal evidence labels replaced by paper references).
- Search-bounded check per gap: targeted queries in three databases, results judged as addresses /
  partially / unrelated, logged with sources and date.
- Gap taxonomy decided by rules (author-reported, inferred, candidate, no-prior-work-found); 8 new rules
  (GAP-001…007, GAPSEL-001).
- ◆ Gap selection gate (select one / request different gaps / reject), enforced in the API.
- Runs can continue from the synthesis; `start_from: "auto"` resumes at the furthest completed stage.
- UI: Gaps tab (type, reason, evidence, counter-evidence, logged search, recency, rule warnings) and a
  selection panel; approvals inbox, run card and navigation know the gap gate.

**Verification:** backend 189 tests, frontend 64; lint, strict types and build pass. Live: see
DEVELOPMENT_LOG.md.

## Phase 6 — Experiment design, coding and sandboxed execution (✅ 2026-12-23)

**Built**
- Migration `…0600_experiments`: versioned designs, versioned code drafts, sandbox executions.
- Experiment Design agent (DES-001…007) with an offline dataset catalogue (KB retrieval benchmark with
  stored embeddings; scikit-learn bundled data) and ◆ design approval.
- Coding agent grounded in the software KB (verified citations), AST static checks (CODE-001…008), smoke
  runs in E2B (CODE-009), up to 3 repair attempts, ◆ code approval (configurable, CODEGATE-001).
- E2B runner: network off, no secrets, hard timeouts, sandbox destroyed; results.json contract validated.
- Workflow continues from gap selection through design, coding and execution; runs can start from the
  design or the code.
- UI: Experiment tab (design, rules, design gate; code files, citations, attempts, checks, sandbox runs,
  code gate; results table) and a run card with "Continue" plus "Redo an earlier stage".

**Verification:** backend 217 tests (+3 live E2B tests, skipped without a key), frontend 71; lint, strict
types and build pass. Live E2B tests 3/3. Live end to end with Groq + E2B: design → design gate → code
(smoke run) → code gate with requested changes → code v2 → full run succeeded in 12 s (see
DEVELOPMENT_LOG.md). Results then held per-seed averages only; Phase 7 added optional per-item values.

## Phase 7 — Results analysis (✅ 2026-12-23)

**Built**
- Migration `…0700_results`: versioned `result_analyses` (computed statistics + interpretation).
- Deterministic statistics (scipy): descriptives with 95% CIs; every treatment vs control per metric,
  paired over items (per-item values) or seeds; McNemar for binary items, paired t-test (+ Wilcoxon);
  Holm-adjusted p-values; effect sizes; warnings (power, identical seeds, design asks per-item).
- Results contract: optional `per_item` values; the Coding agent is asked for them.
- Results Analysis agent interprets the statistics; RES-001 number matching (the proposal's
  "every number must match results.json"), RES-002 verdicts, RES-003 significance claims, RES-004
  successful run only, RES-005/006 coverage and limitations, RES-007 units; up to two repairs.
- Workflow: execute → analyse → run completed (`completed_through = results`); `start_from: "analysis"`
  re-analyses without redoing anything; failed runs are never analysed.
- API: analyses list and detail. UI: Results tab (summary, hypothesis verdicts with their test, interval
  charts per metric with hover, statistics table, warnings, limitations, conclusions, RES rule trace);
  the run card continues to and re-runs the analysis.

**Verification:** backend 231 tests (+3 live E2B), frontend 76; lint, strict types and build pass,
including a test that a fabricated number is rejected. Live with Groq on the verification project (see
DEVELOPMENT_LOG.md): 1 of 3 comparisons significant (latency), all RES errors passing.

**Per-question re-run:** code v4 reported per-question values; analysis v4 tests 62 questions (see
DEVELOPMENT_LOG.md). Regenerated code now receives earlier code-gate requests for the same design.

**Open:** none for this phase.

## Phase 8 — Report (✅ 2026-12-23)

**Built**
- Migration `…0800_reports`; Report Generation agent writing from a deterministic context (papers with
  verified evidence, claims, gap, design, code, execution, analysis); REP-001…007 with repair rounds.
- References rendered from verified metadata (APA style, citation order); unknown keys never rendered.
- One block model → PDF (WeasyPrint) and DOCX (python-docx): prose with numbered citations, comparison
  and descriptive tables, matplotlib figures, references, reproducibility appendix; rendered on request.
- ◆ Final review gate (approve completes the run and the project; revise; reject), `start_from: "report"`.
- API: reports list, detail, export. UI: Report tab (serif reading view, linked citations, tables and
  charts, references, final review panel, PDF/DOCX download, rule trace, provenance); run card and
  approvals inbox know the gate.

**Verification:** backend 241 tests (+3 live E2B), frontend 80; lint, types and build pass. Live with Groq
→ Gemini on the verification project: report v1 passed REP after one repair; exports render (5-page PDF).
Reading it found three problems the rules missed, now fixed and tested (see DEVELOPMENT_LOG.md).
Two revisions at the final review, then v3 approved: the run and the project are completed, and the
exported PDF states the approval.

**Open (carried to Phase 9):** attribution errors (a sentence not supported by its cited paper's
evidence) pass every REP rule and need an evidence-entailment check; report prompts exceed Groq's
free-tier request size, so Gemini writes them.

## Phase 9 — Adaptive Research Controller and energy (✅ 2026-12-24)

**Built**
- Migration `…0900_controller_energy`: `controller_findings`, `energy_measurements`, sandbox CPU/memory.
- Controller after synthesis: CTL-BIAS-001…006, CTL-QUAL-001…003, CTL-DRIFT-001 on a deterministic review
  snapshot → findings; quality/drift errors → plan-change proposal (Planning agent) at the ◆ `plan_change`
  gate (approve → literature again; revise; decline → gaps), at most `MAX_PLAN_CHANGES` per run.
- Failures: bounded retries (existing), then CTL-FAIL-001 with where to resume; rollback endpoint that
  supersedes later approvals (nothing deleted) and restarts at the chosen stage.
- Inconsistency: REP-008 attribution judge (carried from Phase 8); report prompt about 40% smaller so the
  primary provider accepts it.
- Energy: CodeCarbon per worker job (estimated, method stored), sandbox CPU/peak memory (measured), tokens
  and latency (measured), LLM energy not estimated (decision 2026-12-23); BUDGET-001 token budget.
- UI: Controller panel on Agent activity (findings, dismiss, rollback), plan-change explanation at the
  plan gate, Energy tab (Measured/Estimated tags, tokens by stage, models, sandbox, methods,
  recommendations).

**Verification:** backend 252 tests (+3 live E2B), frontend 86, including fault-injection tests (failing
agent → retry → failure → resume; rollback). The Energy and Controller views render the live project's
data. **Live (new project, k-NN feature scaling):** the controller reviewed a real literature review (no
findings, correctly), sandbox usage and per-job energy were recorded, the attribution judge ran on every
report draft, Groq accepted the smaller report prompt, and the run completed through an approved report.
Six problems found on the way, five fixed with tests (see DEVELOPMENT_LOG.md). A plan-change proposal
did not trigger live (healthy review); it is covered by the flow tests. **Open:** invented claims that
carry no number or citation pass every rule.

## Phase 10 — Hardening, evaluation and local readiness (✅ 2026-12-24; deployment deferred)

**Built**
- Evaluation of traceability, repeatability and efficiency ([EVALUATION.md](EVALUATION.md)); REP-009 judges
  uncited statements about the experiment against computed facts.
- Hardening: per-user rate limits (429 + Retry-After), active-run/daily run/token limits, `AGENTS_ENABLED`
  kill switch, security headers on the website and the API; security review and dependency audit
  ([SECURITY_DOCUMENTATION.md](SECURITY_DOCUMENTATION.md)).
- Playwright E2E with Clerk testing tokens: 6 tests, plus 2 opt-in live tests (grounded KB answer; a research
  run up to the plan gate) that use the real providers and the worker.
- Local readiness: `scripts/local.sh` (doctor / start / status / logs / stop) starts the database, API,
  worker and website in order and waits for each; [LOCAL_RUN_AND_DEMO.md](LOCAL_RUN_AND_DEMO.md) with
  setup, commands, troubleshooting and a demonstration checklist.
- Fixed during local verification: stage tabs could show "No research plan yet" for up to 30 s after the
  worker reached a gate (stale cached query); run progress now refreshes the project's stage data. E2E
  cleanup that passed without deleting anything (now reads the list from the API). Stale "arrives in
  Phase N" copy removed from the UI.

**Deployment: deferred** at the researcher's request (2026-12-24). The Dockerfile, `render.yaml` and
`deploy/oracle/` stay in the repository, unused; the Supabase cloud project has the migrations and
knowledge-base data. See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).

**Verification:** backend 261 tests (+3 live E2B), frontend 88, E2E 6 + 2 live, all passing against the
stack started by `scripts/local.sh` (production website build). Both completed demo projects have data in
every stage.

