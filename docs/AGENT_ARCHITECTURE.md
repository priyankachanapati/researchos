# Agent Architecture

**Status: 🟡 Phases 3–9 implemented and live-verified (Phase 10 hardening pending).** All eight agents (**Research Planning**, **Literature Analysis**,
**Research Synthesis**, **Gap Identification**, **Experiment Design**, **Coding**, **Results Analysis** and
**Report Generation**) are built, tested and live-verified; sandboxed execution runs on E2B. The Adaptive
Research Controller and energy reporting are built in Phase 9 ([IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)).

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

## Workflow graph (Phases 3–9)

```
START ─(new plan)──▶ plan → review ─approve─▶ approve_plan → literature → synthesis → controller → gaps → gap_review ─select─▶ select_gap
      (controller ─plan change─▶ propose_plan_change → plan_change_review ◆ ─approve─▶ literature │ ─decline─▶ gaps)
      → design → design_review ◆ → coding (draft → checks → smoke, ≤ 3 attempts) → code_review ◆ → execute → analyse → report → report_review ◆ → END
  │                           │ ─revise──▶ plan                                        │     │ ─revise──▶ gaps
  │                           └ ─reject──▶ close → END                                 │     └ ─reject──▶ close → END
  ├─(continue from the approved plan)───────────────────────▶ literature               │
  ├─(continue from the synthesis)───────────────────────────────────────────────────────▶ gaps
  └─(design / coding / analysis: continue from the selected gap, approved design or successful run)
```

| Node | What it does |
|---|---|
| `plan` | Opens a `stage_executions` row, calls the Planning Agent, saves the plan as a new version, evaluates the symbolic rules, stores the trace, opens an approval. |
| `review` | `interrupt()` — the graph pauses until a `run.resume` job carries the human decision. Marks the plan superseded/rejected on revise/reject. |
| `approve_plan` | Marks the approved version `approved` (others `superseded`), completes the planning stage (`completed_through = planning`). |
| `literature` | Literature stage (below). Blocking LIT rules stop the run with the reason. |
| `synthesis` | Synthesis stage (below); `completed_through = synthesis`. |
| `gaps` | Gap stage (below): versioned gap set awaiting selection. |
| `gap_review` | `interrupt()` at the ◆ gap-selection gate. Revise → new gap set with feedback; reject → close. |
| `select_gap` | Records the chosen gap (`gap_sets.selected_gap_id`); `completed_through = gaps`. |
| `design` / `design_review` | Experiment design and its ◆ gate (revise → new version with feedback; reject → close). |
| `coding` / `code_review` | Code with checks, smoke runs and repairs, then the ◆ code gate (optional). |
| `execute` | Full sandbox run (`completed_through = coding`); a failed run fails the workflow and is never analysed. |
| `analyse` | Results analysis (below); `completed_through = results`. |
| `report` / `report_review` | Report (below) and the ◆ final review: approve completes the run (`completed_through = report`) and marks the project completed; revise writes a new version with the feedback; reject closes the run. |
| `close` | Rejection: cancels the run and pauses the project. |

`POST /v1/projects/{id}/runs` with `start_from: "auto"` (default) continues from the furthest completed
work for the **current** question version (synthesis → gaps, approved plan → literature); `"planning"`,
`"literature"`, `"gaps"`, `"design"`, `"coding"`, `"analysis"` (re-analyse the latest successful full
run of the approved design) and `"report"` (write a new report from its latest analysis) choose explicitly.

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

## Literature Analysis agent (`app/agents/literature.py`, `app/orchestration/literature_stage.py`)

| Step | What happens | Where it is recorded |
|---|---|---|
| Search | Every plan query (max 6) × arXiv, Semantic Scholar, OpenAlex; polite pacing, bounded retries | `literature_searches` (one row per request, with status and error) |
| Merge | Deduplicate by DOI → arXiv id → normalised title; merge fields and "found by" | `papers.sources`, `project_papers.found_by` |
| Rank | Cosine similarity of question vs title + abstract (local bge-small) | `project_papers.relevance`, `rank` |
| Verify | DOI at Crossref (else DataCite) or arXiv id at arXiv; title similarity ≥ 0.9; DataCite datasets/software are not papers | `papers.metadata_verified`, `verification` |
| Select | Top 8 verified papers with similarity ≥ 0.55; every exclusion keeps its reason | `project_papers.included`, `inclusion_reason` |
| Full text | Open-access PDF (safe download) → PyMuPDF → section-aware chunks (references dropped) → embeddings; abstract otherwise | `paper_chunks`, `papers.fulltext_status` |
| Analyse | Per paper: abstract + 6 passages most similar to the question → `PaperAnalysisDraft` (method, findings, limitations, conclusions), each finding/limitation with a verbatim quote | `paper_analyses` |
| Verify quotes | Each quote located (case/whitespace-insensitive) in the passage text; unverified quotes are flagged and never become evidence; a limitation is "stated by the authors" only if its quote verifies | `evidence_items.verified`, page, char span |

Per-paper LLM failures are retried twice (20 s, 45 s) and then recorded as failed analyses; the stage
continues. Every step is idempotent per run, so a retried job resumes instead of starting over.

## Research Synthesis agent (`app/agents/synthesis.py`)

Input: verified quotes (deduplicated) plus up to 3 passages per sub-question retrieved with
`paper_hybrid_search` from the project's own index — at most 45 evidence items, labelled E1…En with the
paper they come from. Output: overview, themes, open questions and typed claims
(**consensus / contradiction / common_approach / finding**) citing evidence labels with a stance.
Neuro-symbolic loop: SYN rules → up to 2 repair rounds with the violations → deterministic fixes for what
remains (unknown labels dropped, uncited claims removed, under-supported consensus/contradiction
reclassified as finding). Every fix is stored (`syntheses.content.actions`) and shown in the UI, and each
claim keeps the type the model proposed (`claims.proposed_type`).

## Gap Identification agent (`app/agents/gaps.py`, `app/orchestration/gaps_stage.py`)

1. **Evidence:** verified quotes from the synthesis run (author-stated limitations first and marked),
   deduplicated, at most 50, labelled E1…En; synthesis claims and open questions are given as non-citable
   context.
2. **Draft:** 3–6 gaps, each with supporting (and optional counter) evidence labels, rationale,
   sub-questions and 1–3 targeted search queries. GAP-001 (citations) and GAP-005 (no novelty wording)
   drive up to 2 repair rounds; then uncited gaps are removed and sentences claiming novelty are deleted.
3. **Targeted search (search-bounded):** each gap's queries × arXiv, Semantic Scholar, OpenAlex (5 results
   per query), logged in `literature_searches` with `purpose = gap_check`. Papers already in the review
   are excluded; the 6 most similar results (bge-small) are judged by the model as *addresses*,
   *partially* (same question in another setting, or part of it) or *unrelated*. Results, judgements, sources and date are stored on the gap.
4. **Taxonomy decided by rules** (the model's label is only recorded as `proposed_type`):

| Type | Assigned when |
|---|---|
| `no_prior_work_found` | supported by ≥ 2 different papers, the search succeeded in ≥ 2 databases and no result addresses the gap, even partly. Always shown with sources and date; never "novel". |
| `candidate` | ≥ 2 papers and no result directly addresses it, but results partly address it or only one database answered |
| `author_reported` | otherwise, a supporting quote is a verified limitation the authors state |
| `inferred` | everything else (including when addressing work was found or the judgement was unavailable) |

5. **Recency:** newest supporting-paper year and newest related-result year (GAP-006 warns if > 3 years old).
6. **◆ Gap selection:** the researcher selects exactly one gap (GAPSEL-001, enforced in the API), asks for
   different gaps with feedback, or rejects them.

## Experiment Design agent (`app/agents/design.py`)

Input: the selected gap with its verified evidence, the plan's sub-questions, the offline dataset catalogue
and the sandbox constraints. Output: hypotheses (H0/H1 tied to named variables), independent and
dependent variables, a control and treatments with short identifiers, baselines, datasets (catalogue ids),
metrics computable from the data, methodology, statistical test, budget (minutes, seeds), threats to
validity and an explicit statement of what the experiment cannot measure about the gap. DES-001…007
drive up to two repair rounds; ◆ design approval is blocked while blocking rules fail (APPROVAL-001).

**Offline datasets** (`app/experiments/datasets.py`): `researchos-kb-retrieval` exports the knowledge
base's 7.7k chunks with their stored bge-small embeddings and the 77 labelled questions with query
embeddings (a retrieval benchmark needing no model download); `sklearn-bundled` covers scikit-learn's
bundled toy datasets. Exports are cached by corpus state.

## Coding agent and sandbox (`app/agents/coding.py`, `app/orchestration/experiment_stage.py`)

1. **Draft:** code for the approved design, given dataset schemas, the results contract
   (`results.json`: conditions × seeds × metrics) and up to 10 passages retrieved from the software KB
   (labelled K1…Kn), with verbatim-quote citations that are checked against the passages.
2. **Static checks** (AST, `app/experiments/static_checks.py`, CODE-001…008): parses; no networking,
   process, threading or dynamic-code modules/calls, no `shutil.rmtree`/permission changes; only the
   standard library plus numpy/pandas/scipy/scikit-learn/matplotlib; no absolute paths outside the
   working directory; seeds set; writes results.json; supports SMOKE mode; ≥ 1 verified KB citation.
3. **Smoke run** in a fresh E2B sandbox (CODE-009): network off, SMOKE=1, 180 s timeout; results.json
   validated against the design's conditions and metrics.
4. **Repair:** any failure (rule violations, stderr tail, results problems) goes back to the agent, up to
   3 attempts. The final draft is offered at the ◆ code gate; code that never passed cannot be approved
   (CODEGATE-001). `REQUIRE_CODE_APPROVAL=false` auto-approves code that passed. When code is written again
   from the same design (a new run from `coding`), every earlier code-gate request for that design is
   passed to the agent as still applying.
5. **Full run:** approved code in a fresh sandbox, within the design budget (≤ `SANDBOX_MAX_MINUTES`);
   results.json validated and stored (`executions`). A failed run fails the workflow with the reason and
   keeps the record; an unreachable sandbox is retried with backoff.

The sandbox gets only the code, the dataset files and the variables `SMOKE`; no API keys or secrets.
The sandbox is always destroyed after a run (and E2B expires it at its timeout).

## Results Analysis agent (`app/agents/analysis.py`, `app/analysis/`, `app/orchestration/analysis_stage.py`)

The statistics are computed by code; the agent only interprets them.

1. **Statistics** (`app/analysis/statistics.py`, deterministic, scipy): per condition and metric the mean,
   sd and 95% confidence interval; every treatment against the control per metric, paired by **item**
   when results.json carries `per_item` values (averaged over seeds), otherwise by **seed**. Binary
   per-item metrics use the exact McNemar test; others the paired t-test (Wilcoxon signed-rank as a
   check when n ≥ 6). Mean difference with its 95% CI, relative difference, ratio, Cohen's dz.
   P-values are **Holm-adjusted** across all comparisons; significant means adjusted p < α (α parsed
   from the design's test, default 0.05). Warnings: few units, identical seeds, and a design that names
   a per-item test while only seed-level values exist.
2. **Interpretation:** the agent gets the hypotheses, metrics, which comparisons test which hypothesis
   (hypothesis → dependent variable → metric) and the statistics, and writes a summary, one finding per
   hypothesis (expected direction, verdict, interpretation), unexpected outcomes, limitations and
   conclusions.
3. **Rules** RES-001…006 check the draft; blocking violations go back for up to two repairs. RES-007
   checks the statistics themselves.

**Number matching (RES-001, `app/analysis/numbers.py`):** every number in the text must equal (after
the rounding the text uses) a value in results.json, the statistics or the design. Proportions may be
written as percentages, but only those of metric values, means, differences and the confidence level,
not of bounds or test statistics. "p < 0.01" needs a p-value below 0.01. An integer can stand for a
value below 1 only if it is exact, so 0.97 can never be written as "1".

The results contract gained an optional `per_item` object per condition (`{item id: {metric: value}}`);
the Coding agent is asked for it whenever a metric is computed per item.

## Report Generation agent (`app/agents/report.py`, `app/reports/`, `app/orchestration/report_stage.py`)

1. **Context** (`app/reports/context.py`, deterministic): the question and objectives; the verified,
   included papers keyed P1…Pn in review order, each with up to four verified finding/limitation quotes;
   synthesis claims with their papers; the selected gap with its evidence; the approved design; the
   executed code (version, verified documentation citations); the execution; the analysis (statistics and
   interpretation); the workflow seed. Internal evidence labels (E14) are stripped. The context is stored
   with the report.
2. **Prose:** the agent writes title, abstract and seven sections, citing papers only by key and
   attributing only what a paper's evidence, the claims or the gap evidence say.
3. **Rules** REP-001…007 (below); blocking violations go back for up to two repairs.
4. **Deterministic rendering:** keys become numbers in order of first citation; the reference list is
   rendered (APA style) from paper metadata, and unknown keys are never rendered. Tables (comparisons,
   descriptives), figures (matplotlib, mean and 95% CI per condition) and a reproducibility appendix are
   generated from the record. `app/reports/document.py` builds one block list and renders it to PDF
   (WeasyPrint) and DOCX (python-docx), so both say the same thing.
5. **◆ Final review:** the report waits for the researcher; approval is blocked while REP errors fail.

## Adaptive Research Controller (`app/controller/`, Phase 9)

| Detects | How | Action |
|---|---|---|
| Bias (CTL-BIAS-001…006) | Snapshot of the review: one peer-reviewed venue > 50%, one author > 50%, preprints > 60%, newest paper > 5 years old or one year > 80%, no limitation and no contradiction, papers from a single database | Finding with a remedy (warning) |
| Quality (CTL-QUAL-001…003) | Fewer than 6 papers (error); claims cite < 50% of papers; < 50% full text | Finding; too few papers proposes a plan change |
| Drift (CTL-DRIFT-001) | < 50% of the approved plan's sub-questions addressed by a claim (error) | Plan-change proposal |
| Failures (CTL-FAIL-001) | A run that gives up after its retries (bounded retries with backoff in the job queue) | Finding with the stage to resume from |
| Inconsistencies | REP-002 (numbers ≠ results) and REP-008 (attribution judged against evidence) in the report stage | Repair rounds; blocking at the final review |
| Budget (BUDGET-001) | Tokens used by the run ≥ `RUN_TOKEN_BUDGET` | The next stage refuses to start; failure finding |

**Plan changes (◆):** an error finding with `propose_plan_change` makes the Planning agent redraft the
plan with the findings as feedback; the proposal is a new plan version (author `research-controller`,
`based_on` the approved plan) waiting at the `plan_change` gate. Approve → it becomes the approved plan
and the literature review runs again; request changes → redrafted with the researcher's words; decline
→ the current plan stays and the run continues to gaps. At most `MAX_PLAN_CHANGES` per run.

**Rollback:** `POST /v1/projects/{id}/rollback {to}` marks approved work after `to` as superseded
(gap selection, design, code, report; nothing is deleted, the audit log keeps every change) and starts a
run at `to`, so later stages are redone from the last approved version. A failed run already resumes
from its last approved artifact (`start_from: "auto"`).

## Energy and cost (`app/energy/`, Phase 9)

- **Measured:** tokens and latency per model call (`llm_calls`); wall clock per worker job; sandbox CPU
  time and peak memory (getrusage inside the sandbox via a platform wrapper, `executions`).
- **Estimated:** local compute energy and CO₂e per worker job by CodeCarbon (`energy_measurements`,
  `method` stored: e.g. CPU load × assumed TDP + RAM; grid intensity of `ENERGY_COUNTRY_ISO`).
- **Not estimated:** model-call energy (decision 2026-12-23).
- The Energy tab labels every figure Measured / Estimated / Not estimated, and recommendations are
  computed only from these numbers (token share per stage, repair overhead, failed calls, fallback use,
  budget use).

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
| LIT-001 | error | Every included paper has verified metadata |
| LIT-002 | error | At least 3 papers analysed (else the run stops with the reason) |
| LIT-003 | warning | Every extracted quote is found verbatim in the paper |
| LIT-004 | warning | Results came from at least two databases |
| LIT-005 | warning | At least half the included papers analysed from full text |
| SYN-001 | error | Every claim cites at least one existing evidence item |
| SYN-002 | error | A consensus claim is supported by ≥ 2 different papers |
| SYN-003 | error | A contradiction cites supporting and contradicting evidence from different papers |
| SYN-004 | warning | Every sub-question is addressed by a claim |
| SYN-005 | warning | Claims draw on at least half the included papers |
| GAP-001 | error | Every gap cites existing supporting evidence |
| GAP-002 | error | `author_reported` requires a verified author-stated quote |
| GAP-003 | error | `candidate` requires ≥ 2 papers, a successful search and no addressing work |
| GAP-004 | error | `no_prior_work_found` requires a logged search in ≥ 2 databases with date and no result addressing it, even partly (v2) |
| GAP-005 | error | No novelty wording ("novel", "first", "never studied", "no prior work", …) |
| GAP-006 | warning | Newest supporting paper from the last 3 years |
| GAP-007 | warning | At least two gaps to choose from |
| GAPSEL-001 | error | Approving the gap gate selects one gap of that set |
| DES-001…005 | error | Control + treatment + baseline; metrics defined and computable offline (no LLM/human/network); hypotheses use defined variables; datasets from the offline catalogue; budget within the sandbox limit |
| DES-006, DES-007 | warning | ≥ 3 seeds; statistical test named |
| CODE-001…006 | error | Parses; no forbidden operations; only installed packages; no paths outside the working directory; seeds set; writes results.json |
| CODE-007, CODE-008 | warning | Supports SMOKE mode; ≥ 1 verified documentation citation |
| CODE-009 | error | Smoke run succeeds and results.json matches the design |
| CODEGATE-001 | error | Only code that passed its checks and smoke run can be approved |
| RES-001 | error | Every number in the analysis traces to results.json, the statistics or the design |
| RES-002 | error | Verdicts agree with the tests: "supported" only if significant in the predicted direction; a significant opposite effect is "not supported" |
| RES-003 | error | Significance is claimed only for comparisons with adjusted p < α, naming which result |
| RES-004 | error | Only a successful full run with a valid results.json is analysed |
| RES-005, RES-006 | warning | Every testable hypothesis has a finding; limitations are stated |
| RES-007 | warning | Each comparison has ≥ 5 paired units (statistics) |
| REP-001 | error | Papers cited only by known keys; no author-year, numbered or internal (E14) citations |
| REP-002 | error | Every number traces to the statistics, design, papers, claims or provenance; a value labelled "adjusted p" must be an adjusted p-value |
| REP-003 | error | Title, abstract (≤ 300 words) and every section present (≥ 40 words) |
| REP-004 | error | Significance only for results the analysis found significant |
| REP-005 | error | No novelty claims (a search-bounded "no prior work was found" is allowed) |
| REP-006, REP-007 | warning | Related work cites ≥ 2 papers and the gap section its evidence; the analysis passed its rules |
| REP-008 | error | Every cited sentence is judged supported (or partly) by the cited papers' verified evidence (model judge, one call per draft) |
| REP-009 | error | Every uncited statement about the experiment (abstract, methodology, results, discussion, conclusion) is judged supported by the computed record: conditions, datasets, set-up steps, the complete list of tests actually computed, what the tables contain. Model-written prose (the analysis' interpretation, the design's planned statistics) is deliberately left out of that record. Same judge call as REP-008 |
| CTL-BIAS-001…006 | warning | Venue, author, preprint, year concentration; positive-results-only; single database |
| CTL-QUAL-001 | error | ≥ 6 included papers (proposes a plan change) |
| CTL-QUAL-002, 003 | warning | Claims cite ≥ 50% of papers; ≥ 50% read in full text |
| CTL-DRIFT-001 | error | ≥ 50% of plan sub-questions addressed (proposes a plan change) |
| BUDGET-001 | error | A stage starts only within the run's token budget |

## Human-in-the-loop

- `approvals` rows are created idempotently per (run, gate, target). Decisions go **only** through
  `POST /v1/approvals/{id}/decision`: users have no direct UPDATE grant on `approvals`.
- A decision is atomic: approval row locked, status written, optional edited plan saved as a
  user-authored version (validated and rule-checked), and the `run.resume` job enqueued, all in one transaction.
- Plan gate: **approve** (blocked by APPROVAL-001 when rules fail), **request revision** (feedback
  required, the agent redrafts with it), **reject** (closes the run). Gap gate: **select one gap**
  (`selected_gap_id`, GAPSEL-001), **request different gaps**, **reject**. Editing a plan before approving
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
