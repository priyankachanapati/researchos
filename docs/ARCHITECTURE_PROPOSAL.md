# ResearchOS — Architecture & Implementation Proposal (APPROVED 2026-12-22)

**Project:** Agentic AI-Based System for Automated Scientific Research (Batch 12A)
**Status:** Approved "as written" on 2026-12-22. This is the baseline design; the other docs in this folder track what is implemented.
**Sources read:** `Major Project Abstract Template (2) (3).pdf` (complete) and `EDITED FINAL PPT (updated).pptx` (all 25 slides, including the highlighted passages on evidence slides 9–14).
**Not used as references:** `BATCH- Major Project final PPT.pptx` (it is another batch's Diabetic Retinopathy deck) and `Presentation.pptx` (an older literature-survey draft on scientific information extraction). The IEEE PDFs are the papers cited in the deck. They are background reading, not requirements.

> This file is the single proposal for you to review. Once you approve it, I will split it into the 12 maintained docs you listed (PROJECT_ARCHITECTURE.md, DATABASE_SCHEMA.md, RAG_ARCHITECTURE.md, …). The project will live in a new `researchos/` folder so your reference files stay untouched.

---

## 1. What the project is (my understanding)

The deck calls the system **ResearchOS**. It is an "AI research scientist": eight specialised agents carry a research question through the research lifecycle (plan → literature → synthesis → gaps → experiment design → code → results → report). Five cross-cutting components make the output trustworthy:

| Pillar (abstract) | Gap it answers (deck slides 15–16) | What it must do in software |
|---|---|---|
| Research-based RAG | G7, G9, G12 | Evidence with citations, retrieved passages and confidence scores. Knowledge is updated by indexing, not by retraining. |
| Neuro-symbolic AI | G2 | Neural extraction and reasoning, checked by readable symbolic rules |
| Energy-aware AI | G4 | Measure or estimate energy and carbon per task, and use cheaper options where they are good enough |
| Human-in-the-loop | G3, G11 | Approval gates at critical stages, with concise summaries rather than long traces |
| Adaptive Research Controller | G5, G6, G8 | Monitor stages, detect failures and bias, re-plan with approval, roll back to the last approved stage |
| Provenance & audit log | G1, G10 | Log every agent action, prompt, source, seed and config so a run can be traced and repeated |

**Expected outcomes (slide 22):** efficiency, transparency, traceability, repeatability and interpretability. The conclusion slide says the next step is to *evaluate traceability, repeatability and efficiency*. The system therefore needs measurable evaluation hooks built in (see §18, Phase 10).

### 1.1 Complete feature inventory from the proposal
1. Eight agents: Planning, Literature Analysis, Synthesis, Gap Identification, Experiment Design, Coding, Results Analysis, Report Generation.
2. Adaptive Research Controller running alongside every stage: it monitors, detects failure or bias, proposes a revised plan, gets human approval, and resumes from the last approved stage.
3. Four HITL checkpoints (slide 20): ◆ approve plan, ◆ select gap, ◆ approve design, ◆ final review. Your instructions add two more: generated code, and controller plan changes.
4. A provenance log written by every stage (agent, evidence, confidence).
5. A RAG engine used by every stage, returning citations, passages and confidence.
6. A neuro-symbolic validation layer.
7. An energy-aware manager that reports energy and carbon per task.
8. Literature sources from scholarly APIs (the deck names arXiv and Semantic Scholar).
9. A data layer: scholarly literature, retrieval index, experiment workspace, run logs and reports (slide 19).
10. Reproducibility: logged prompts, seeds and configurations so runs can be repeated.

### 1.2 Places where the deck and your new instructions differ (need your sign-off)

| Topic | Deck says (slide 18) | Your master instructions | My recommendation |
|---|---|---|---|
| UI | Streamlit | Next.js + shadcn | Next.js (the deck says the tools are "candidates… finalised during implementation", so this is defensible). Update the report's requirements table. |
| Vector store | FAISS / ChromaDB | Supabase pgvector | pgvector |
| Logs | SQLite / JSON | Supabase Postgres | Postgres |
| **What the RAG indexes** | "Research-based RAG"; G7: *"add new papers to the retrieval index"* | The primary RAG is **software AI/ML documentation**, and academic papers stay separate | **Two separate indexes on one retrieval engine** (see §2). This is the most important question for you. |

Small things I noticed in the deck: slide 1 lists `23331A1223` twice and omits `23331A1203`. Also, the `.key` file is newer than the `.pptx` (11:41 vs 08:37 on Dec 16). I could only read the `.pptx`, so tell me if the Keynote version has content changes.

---

## 2. How the software AI/ML RAG fits in

The abstract promises *evidence-based results with citations, retrieved passages, and confidence scores*. Your instructions fix the **primary RAG** as an AI/ML software-documentation knowledge base. Both requirements are met if one retrieval engine serves **two corpora that are never mixed**:

| | **Corpus A — Software Knowledge Base (primary RAG)** | **Corpus B — Literature Evidence Index** |
|---|---|---|
| Content | Official docs: Python, PyTorch, TensorFlow, scikit-learn, Hugging Face, LangChain/LangGraph, FastAPI, pgvector… | Papers found by the Literature agent for one research project |
| Scope | Global and curated. Only an admin can ingest. | Per project, owned by the user |
| Tables | `kb_sources / kb_documents / kb_chunks` | `papers / paper_chunks / evidence_items` |
| Used by | **Coding agent** (API usage, correct code), **Experiment Design** (metrics and library choices), standalone **"Ask the KB"** page | Literature, Synthesis, Gap, Report agents |
| Citations | Doc page, section and version | Paper, DOI/arXiv id, page/section and a quoted passage |

Both corpora share the same machinery: chunking, embeddings, hybrid search, reranking, confidence scoring, refusal thresholds and passage display. That shared machinery is the "research-based RAG" in the abstract. The literature index is what makes the research outputs evidence-backed. The software KB is what makes the generated experiment code correct and cited. Academic papers never enter the software KB.

---

## 3. Agent responsibility matrix

| # | Agent | Inputs | Outputs (structured, versioned) | Tools / services | Symbolic checks (examples) | HITL gate | Corpus |
|---|---|---|---|---|---|---|---|
| 1 | **Research Planning** | Research question, user constraints | `research_plan`: objectives, sub-questions, stages, required resources, expected outcomes, search queries | LLM | Each objective maps to ≥1 stage; scope fits the budget; required fields are present | ◆ **Approve plan** | – |
| 2 | **Literature Analysis** | Approved plan, search queries | `papers`, `paper_analyses` (method, findings, author-stated limitations with quotes, conclusions), `paper_relations` | arXiv, Semantic Scholar, OpenAlex, Crossref (DOI verification), PDF parser | Every paper has verifiable metadata (DOI or arXiv id resolves); each extracted limitation carries a verbatim quote that exists in the chunk text | – (the controller may flag it) | B (writes) |
| 3 | **Research Synthesis** | Analyses, evidence | `synthesis` made of claims: consensus, contradiction, common approach. Each claim cites ≥1 evidence id. | LLM + retrieval over B | Every claim is cited; a "consensus" claim needs ≥2 independent papers; a contradiction needs evidence from both sides | – | B (reads) |
| 4 | **Gap Identification** | Synthesis, analyses | `research_gaps` typed as **author-reported limitation / inferred limitation / candidate gap / no-prior-work-found (search-bounded)**, each with supporting evidence, counter-evidence, a recency check and a rationale | LLM, extra targeted literature searches | The type is decided by rules on evidence provenance (§13). "Novel" is never claimed; the strongest label is "no prior work found in sources X as of date D, queries logged". | ◆ **Select gap** | B |
| 5 | **Experiment Design** | Selected gap | `experiment`: hypotheses (H0/H1), independent and dependent variables, control and treatment groups, datasets (with licence), baselines, metrics, methodology, seeds, compute budget | LLM + KB retrieval (A) | A baseline exists; metrics match the task type; variables used in hypotheses are defined; the dataset is available and licensed; the budget fits sandbox limits | ◆ **Approve design** | A |
| 6 | **Coding** | Approved design | `experiment_code` (files, requirements, run command), implementation notes with **KB citations**, test results, execution logs | LLM + KB (A) + **isolated sandbox** | Static checks (no network or subprocess calls outside the allowlist, seeds set, code writes `results.json` in the required schema); code passes a smoke test before the full run | ◆ **Approve code** (configurable) | A |
| 7 | **Results Analysis** | `results.json`, logs, artifacts from the sandbox | `result_analysis`: tables, charts, baseline-vs-treatment comparison, statistical tests, unexpected outcomes, limitations, conclusions | Python stats (scipy) + LLM for interpretation | **Every number in the text must match a value in `results.json`**; conclusions cannot claim significance when p ≥ α; failed runs cannot produce conclusions | – | – |
| 8 | **Report Generation** | All approved artifacts | `report` (sections, figures, tables, references) exported to PDF and DOCX | LLM for prose; **references rendered deterministically from paper metadata, never written by the LLM** | Every citation key exists; every number is traceable; all required sections are present | ◆ **Final review** | A+B (reads) |
| C | **Adaptive Research Controller** | Every stage's outputs, rule results, metrics, errors | `controller_findings` (failure, inconsistency, bias, quality), retry decisions, **plan-change proposals**, rollbacks | Rule engine + LLM critique | Bias checks (source/venue/year concentration, positive-results-only skew); quality thresholds; retry limits | ◆ **Approve plan change** | – |

---

## 4. High-level architecture

```mermaid
flowchart LR
  U[Researcher browser] -->|Clerk session| FE[Next.js app on Vercel]
  FE -->|REST + Clerk JWT| API[FastAPI API service]
  FE -.->|Realtime subscribe, RLS via Clerk token| SB[(Supabase: Postgres + pgvector + Storage + Realtime)]
  API --> SB
  API -->|enqueue job| Q[(jobs table in Postgres)]
  W[Agent Worker: LangGraph runtime] -->|claim job| Q
  W --> SB
  W --> LLM[LLM provider API]
  W --> SCH[Scholarly APIs: arXiv / Semantic Scholar / OpenAlex / Crossref]
  W --> SBX[Isolated code sandbox]
  W --> EMB[Local embedding + reranker models]
```

**Key decisions**
- **Two backend processes from one codebase:** the *API service* answers fast HTTP requests, and the *Agent Worker* runs long LangGraph workflows. An agent workflow can take minutes to hours, so it **cannot** run in Vercel serverless functions or inside an HTTP request.
- **Postgres is the single source of truth:** state, queue, events, checkpoints and audit all live there. No Redis is needed at this scale (see §19).
- **Live agent activity** reaches the browser through **Supabase Realtime** on the `agent_events` table, filtered by RLS, so a user only sees their own events.
- **Generated code never runs on the API or worker host.** It runs only in a separate sandbox.

---

## 5. Backend architecture (FastAPI + worker)

```
researchos/backend/
  app/
    main.py                 # FastAPI app factory, CORS, middleware
    core/                   # settings (pydantic-settings), logging, errors, clerk_auth.py (JWKS verification)
    api/v1/                 # routers: projects, runs, approvals, literature, gaps, experiments,
                            #          executions, results, reports, kb, metrics, rules, audit, me
    schemas/                # Pydantic request/response + agent output models (the "contracts")
    db/                     # SQLAlchemy 2 (async, psycopg3) models + repositories (always owner-scoped)
    services/
      rag/                  # chunking, embedding, hybrid search, rerank, confidence, refusal (shared by A & B)
      ingestion/            # KB doc loaders (md/rst/mdx from official repos), paper PDF pipeline
      literature/           # arXiv, Semantic Scholar, OpenAlex, Crossref clients (+ rate limiting, caching)
      sandbox/              # sandbox provider interface + implementation
      energy/               # usage metering, CodeCarbon parsing, estimation methodology
      export/               # report → PDF / DOCX
      llm/                  # provider abstraction, model routing, token accounting, prompt logging
    agents/                 # one module per agent: prompt templates + output schema + node function
    orchestration/
      graph.py              # LangGraph StateGraph: stages, conditional edges, interrupts
      state.py              # typed workflow state (IDs of artifacts, not big blobs)
      controller.py         # Adaptive Research Controller node(s)
      checkpointer.py       # Postgres checkpointer (resume after crash / approval)
    symbolic/
      rules/*.yaml          # declarative, versioned, human-readable rules
      engine.py             # evaluates rules → RuleEvaluation records with explanations
    workers/run_worker.py   # job loop: claim (SELECT … FOR UPDATE SKIP LOCKED), run graph, heartbeat
  tests/
```

- **Async:** FastAPI and the DB access are async. CPU-heavy embedding work runs in a thread or process pool inside the worker.
- **Retries:** each LLM, API and sandbox call is wrapped with bounded retries and exponential backoff. A stage-level retry policy is owned by the controller.
- **Idempotency:** each stage execution has `(run_id, stage, attempt)`. Re-running a stage creates a new version and never overwrites the old one.

---

## 6. Frontend architecture & UI/UX direction

**Stack:** Next.js (App Router) + TypeScript + Tailwind + shadcn/ui + Framer Motion + Lucide. Clerk's `<SignIn/>`/`<SignUp/>`/`<UserProfile/>` are restyled with Clerk's `appearance` API to match the design system.

**Route map**
```
(marketing)/            landing
(auth)/sign-in, sign-up Clerk components
(app)/dashboard
(app)/projects/new
(app)/projects/[id]                 workspace overview (pipeline + activity)
(app)/projects/[id]/plan            research planning
(app)/projects/[id]/literature      paper explorer + side-by-side comparison
(app)/projects/[id]/synthesis
(app)/projects/[id]/gaps
(app)/projects/[id]/experiment
(app)/projects/[id]/code            code viewer, sandbox logs, executions
(app)/projects/[id]/results
(app)/projects/[id]/report          viewer + export
(app)/projects/[id]/monitor         agent execution timeline, controller findings, rule trace
(app)/approvals                     inbox across projects + history
(app)/knowledge                     "Ask the KB" (software RAG) with passages & confidence
(app)/history                       past runs, versions, audit trail
(app)/settings                      profile, model/energy preferences, budget limits
```

**Design direction: "scientific instrument."**
- Calm neutral canvas with a single confident accent (deep indigo), plus semantic colours for agent states (running, waiting for approval, failed, done).
- Type: Geist Sans for UI, Geist Mono for IDs, metrics and code, and a serif (Source Serif) for report reading.
- **The workspace is a three-pane layout:**
  1. Left: the **pipeline rail**, eight stages plus the controller, each showing live status and an approval badge.
  2. Centre: the **stage canvas**, the current stage's artifact.
  3. Right: the **evidence drawer**. Selecting any claim shows its cited passages, retrieval scores, rule checks that passed or failed, and the energy/tokens it cost.
- Motion is used only for meaning: stage transitions, streaming agent events, and approval state changes. `prefers-reduced-motion` is respected.
- Charts use shadcn charts (Recharts). Code is highlighted with Shiki, or shown in Monaco if you want inline editing before approval.
- A command palette (⌘K) is available. Every list has real loading, empty and error states. No mock data ships.

**Data layer:** typed API client generated from FastAPI's OpenAPI schema, with TanStack Query for caching and refetching, and Supabase Realtime for live events.

---

## 7. Database schema (initial)

All user-owned tables carry `owner_id text` (the Clerk user id). Under RLS, a row is visible only when `owner_id = auth.jwt()->>'sub'`. Child tables inherit access through `project_id`. Primary keys are `uuid`, timestamps are `timestamptz`, and artifacts are **versioned** (new row per revision, with a `status` field) rather than updated in place.

**Identity & projects**
- `profiles` (id = Clerk user id, email, display_name, role `researcher|admin`, preferences jsonb)
- `projects` (id, owner_id, title, description, domain, status, current_stage, budget jsonb, created_at)
- `research_questions` (id, project_id, text, version)

**Workflow & provenance**
- `workflow_runs` (id, project_id, status, graph_thread_id, config jsonb, **seed**, model_config jsonb, started_at, finished_at)
- `stage_executions` (id, run_id, stage enum, attempt, status, input_refs jsonb, output_ref, error, started_at, ended_at)
- `agent_events` (id bigserial, run_id, stage_execution_id, agent, type, message, payload jsonb, created_at) → **Realtime feed**
- `llm_calls` (id, stage_execution_id, provider, model, prompt_template_id, prompt_hash, input_tokens, output_tokens, latency_ms, request/response storage refs)
- `jobs` (id, kind, payload, status, attempts, locked_by, locked_until, run_after) is the work queue

**Research artifacts**
- `research_plans` (id, project_id, version, content jsonb, status)
- `papers` (id, source, external_id, doi, arxiv_id, title, authors jsonb, year, venue, abstract, url, pdf_path, license, metadata_verified bool) is a global metadata cache
- `project_papers` (project_id, paper_id, relevance, included, inclusion_reason)
- `paper_chunks` (id, paper_id, section, page, chunk_index, content, embedding halfvec(384), tsv tsvector)
- `paper_analyses` (id, project_id, paper_id, methodology, findings jsonb, limitations jsonb, conclusions, confidence)
- `paper_relations` (project_id, src_paper_id, dst_paper_id, relation `extends|contradicts|same_method|cites`, evidence_ids)
- `evidence_items` (id, project_id, paper_id, chunk_id, quote, char_span, kind) are the **atomic citable units**
- `syntheses` (id, project_id, version, status, content jsonb) + `claims` (id, parent_type, parent_id, text, claim_type) + `claim_evidence` (claim_id, evidence_id, stance `supports|contradicts`)
- `research_gaps` (id, project_id, version, title, description, gap_type, rationale, novelty_search jsonb, score, status)
- `experiments` (id, project_id, gap_id, version, hypotheses, variables, groups, datasets, baselines, metrics, methodology, reproducibility, status)
- `experiment_code` (id, experiment_id, version, storage_path, entrypoint, requirements, kb_citations jsonb, static_check jsonb, status)
- `code_executions` (id, code_id, sandbox_id, status, exit_code, logs_path, cpu_seconds, peak_mem_mb, wall_ms, energy_kwh, emissions_kg, **measurement_method**)
- `results` (id, execution_id, metrics jsonb (from results.json), artifacts jsonb)
- `result_analyses` (id, experiment_id, version, content jsonb, charts jsonb, status)
- `reports` (id, project_id, version, content jsonb, pdf_path, docx_path, status)

**Governance**
- `approvals` (id, project_id, run_id, gate, target_type, target_id, target_version, summary jsonb, status `pending|approved|rejected|revision_requested`, feedback, decided_by, decided_at)
- `controller_findings` (id, run_id, kind `failure|inconsistency|bias|quality`, severity, description, evidence jsonb, recommendation, approval_id)
- `rule_evaluations` (id, run_id, stage_execution_id, rule_id, rule_version, target_type, target_id, passed, severity, explanation, inputs jsonb)
- `audit_log` (id, actor_type `user|agent|system`, actor_id, action, entity_type, entity_id, diff jsonb, created_at) is append-only (no UPDATE/DELETE grants)

**Software KB (Corpus A)**
- `kb_sources` (id, name, repo_url, license, version/commit, ingested_at)
- `kb_documents` (id, source_id, title, url, path, heading_path, framework, version, checksum)
- `kb_chunks` (id, document_id, chunk_index, content, heading_path, token_count, embedding halfvec(384), tsv tsvector, metadata jsonb)
- `rag_queries` (id, owner_id, project_id?, corpus, query, answer, confidence jsonb, refused, retrieved jsonb)

**Indexes:** HNSW on every `embedding` column, GIN on every `tsv`, B-tree on all FKs and `(owner_id, created_at)`, and a partial index on `approvals(status='pending')`.
**Storage buckets (all private, signed URLs):** `papers`, `experiment-artifacts`, `reports`.

---

## 8. RAG ingestion & retrieval architecture

### 8.1 Software KB sources (Corpus A)
The plan is to ingest from **official documentation source repositories** (Markdown/reST/MDX) rather than scraping HTML. This is more reliable, version-pinned, and the licence is explicit.

| Source | Why include it | Typical licence* |
|---|---|---|
| Python docs (`cpython/Doc`) | The language foundation for all AI/ML code | PSF |
| PyTorch docs | Primary deep-learning framework | BSD-3 |
| TensorFlow / Keras guides (`tensorflow/docs`) | The second major DL framework (your list) | Apache-2.0 / CC-BY |
| scikit-learn user guide + API | Classical ML, metrics and baselines (most experiments here) | BSD-3 |
| Hugging Face Transformers / Datasets / Hub docs | LLMs, datasets for experiments | Apache-2.0 |
| LangChain + LangGraph docs | RAG and agent orchestration | MIT |
| FastAPI docs | Serving / deployment | MIT |
| pgvector + sentence-transformers docs | Vector DBs and embeddings | PostgreSQL / Apache-2.0 |
| NumPy / pandas (selected sections) | Data handling used in every experiment | BSD-3 |

*Each licence will be verified at ingestion time and stored in `kb_sources`. Selected sections only (guides, tutorials, API references for commonly used modules) keep the corpus focused and within Supabase's free-tier DB size.

### 8.2 Pipeline
1. **Fetch:** a pinned commit or version for each source.
2. **Parse:** MD/reST/MDX converted to a structured tree that keeps headings, code blocks and admonitions. Papers: PDF → text per page with sections detected.
3. **Chunk:** structure-aware. Split on headings, keep code blocks intact, target about 400–600 tokens with about 15% overlap, and prefix each chunk with its heading path ("PyTorch › torch.optim › Learning rate scheduling").
4. **Metadata:** framework, version, URL, heading path, has_code, and for papers: section, page and paper id.
5. **Embed:** a local open-source model (BAAI `bge-small-en-v1.5`, 384-d, via `fastembed`/ONNX). It is free, deterministic and reproducible, and its energy can be measured on our host.
6. **Store:** pgvector `halfvec` + a `tsvector` for keyword search. Checksums make re-ingestion incremental.

### 8.3 Retrieval
1. **Semantic:** top-k cosine (HNSW).
2. **Keyword:** Postgres full-text `ts_rank_cd`, which matters for exact API names like `torch.nn.CrossEntropyLoss`.
3. **Hybrid fusion:** Reciprocal Rank Fusion (k=60), run inside one SQL function.
4. **Rerank:** a cross-encoder (`bge-reranker-base` or MiniLM) on the top ~30. This is justified because API-doc questions have many near-duplicate chunks.
5. **Generate:** the LLM answers **only from numbered passages** and must cite `[n]` for every sentence.
6. **Validate citations:** every `[n]` must map to a retrieved passage. Each cited sentence is checked for support (cross-encoder/NLI score). Unsupported sentences are removed or flagged.

### 8.4 Confidence methodology (documented, calibrated)
- **Passage relevance** = sigmoid(reranker logit) ∈ [0,1].
- **Answer confidence** = a weighted combination of (a) max passage relevance, (b) the number of passages above τ, (c) the share of answer sentences with a validated citation, and (d) agreement between the top passages. Weights and thresholds are **calibrated on a hand-labelled evaluation set** (about 80 AI/ML Q&A pairs with gold passages). The formula is shown in the UI.
- **Refusal:** if max relevance < τ_min or fewer than *n* passages pass, the system answers "I don't have enough evidence in the knowledge base", shows the closest passages, and does not generate an answer.
- **Evaluation metrics reported:** Recall@k, MRR, nDCG@10, citation precision, refusal precision/recall.

---

## 9. How the agents communicate

- **No free-form agent-to-agent chat.** Agents communicate through a **typed shared state** (a blackboard pattern) managed by LangGraph. The state holds *IDs of versioned artifacts* (plan v2, synthesis v1…), and each agent reads its inputs from the DB and writes a new versioned artifact.
- **Every agent output is a Pydantic schema.** The LLM produces structured output, which is validated, then checked by symbolic rules (§13), then persisted.
- **Graph:** `plan → ◆ → literature → synthesis → gaps → ◆ → design → ◆ → coding → (◆) → execute → results → report → ◆`, with a **controller node after every stage** that decides on conditional edges: *continue / retry / revise / escalate to human / roll back*.
- **Events:** each step emits `agent_events` (started, tool_called, rule_failed, waiting_approval, completed…). The UI timeline and the provenance log come from these events.
- **Durability:** a LangGraph Postgres checkpointer, plus our own stage versions, lets a crashed worker or a paused approval resume exactly where it stopped.

---

## 10. Human-in-the-loop workflow

1. At a gate, the graph calls `interrupt()`. The worker persists the checkpoint, creates an `approvals` row (`pending`) with a **concise summary**: key decisions, cited evidence, confidence, failed or warning rules and cost so far. The job then ends, so no process sits waiting.
2. The researcher sees it in the **Approvals inbox** and in the workspace, then chooses:
   - **Approve:** the run resumes from the checkpoint.
   - **Reject:** the stage is marked rejected and the run pauses. The researcher can restart the stage or end the run.
   - **Request revision + feedback:** the stage re-runs with the feedback added to its context, which produces a new artifact version and a new approval.
   - **Edit then approve** (for plan and design): the edits are stored as a human-authored version.
3. Symbolic **approval preconditions** prevent bypassing a gate. For example, a code execution job is refused unless `experiments.status = approved` for that exact version.
4. Every decision lands in `approvals` and `audit_log`, which gives the full approval history with diffs between versions.

Gates: research plan, gap selection, experiment methodology, generated code (on by default, can be switched off in settings), controller plan changes, and final report.

---

## 11. Coding & secure execution

- The Coding agent writes code against a **fixed contract**: an entrypoint, `requirements.txt`, deterministic seeds, and a `results.json` schema (metrics per condition, per seed).
- The agent queries the **software KB** for the APIs it uses and stores those citations next to the code.
- **Pre-execution static checks** (symbolic): AST scan for forbidden imports and calls (`subprocess`, `socket`, `os.system`, file access outside the workspace), dependency allowlist, seed presence.
- **Sandbox:** a fresh isolated environment per run with **no network by default** (datasets are pre-staged by the worker from an allowlist: sklearn/OpenML/HF datasets), CPU/memory/time limits, no secrets in the environment, and teardown afterwards.
- **Loop:** smoke run (tiny subset), capture the error, then let the Coding agent repair it. This is capped (e.g. 3 attempts) by the controller. After that comes the full run.
- **Captured:** stdout/stderr, exit code, wall/CPU time, peak memory, `results.json`, generated files, and CodeCarbon output.

Realistic scope: experiments are **small-to-medium CPU ML experiments** (minutes, not GPU-days). This is honest for a student project and enough to demonstrate the pipeline end to end.

---

## 12. Adaptive Research Controller

It runs as a graph node after every stage, plus a periodic watchdog for stuck jobs.

| Detects | How | Action |
|---|---|---|
| Failures | Exceptions, timeouts, sandbox non-zero exit, empty retrieval | Bounded retry with backoff, then an alternative strategy (e.g. broaden queries), then escalate to a human |
| Inconsistencies | Rules: synthesis claims that contradict analyses; experiment metrics that don't match the gap; numbers in the report ≠ results | Flag + request revision |
| Biases | Source concentration (one venue/author group > X%), year skew, single-database retrieval, positive-results-only evidence, low counter-evidence search effort | Finding + suggested remedy (extra searches) |
| Quality | Low citation coverage, low retrieval confidence, too few papers | Suggest a plan revision |
| Plan drift | The stage output no longer serves an approved objective | **Plan-change proposal → approval required** |

**Rollback:** reverts the workflow pointer to the last *approved* artifact version (G8). Nothing is deleted, and the history stays intact.

---

## 13. Neuro-symbolic implementation (genuine interaction)

**Neural side:** the LLM and embedding models handle semantic understanding, extraction (methods, limitations, variables), synthesis and critique.
**Symbolic side:** declarative rules in versioned YAML, evaluated by a small Python engine over the **structured** neural outputs.

```yaml
- id: GAP-002
  description: A gap labelled "author_reported" must be backed by a verbatim limitation quote from at least one paper.
  applies_to: research_gap
  when: gap.gap_type == "author_reported"
  require: count(gap.evidence where evidence.kind == "limitation_quote" and evidence.quote_verified) >= 1
  severity: error
  on_fail: reclassify_as("inferred")
```

**The interaction loop:** neural output → symbolic evaluation → (a) a pass is persisted with its explanation; (b) a failure is fed back as a concrete violation message for the LLM to fix (bounded); (c) or a deterministic action runs (reclassify, block a gate). All evaluations are stored in `rule_evaluations` and shown in the UI as an explainable **reasoning trace**.

**Rule families:** workflow validation (stage order, approvals), evidence requirements (citation existence, quote verification, ≥2 independent sources for consensus), gap taxonomy, experiment constraints (baseline, metric/task compatibility, defined variables, budget), evaluation rules (number matching, significance claims), and consistency checks across stages.

**Gap taxonomy decided by rules, not by the LLM's say-so:**
- *Author-reported limitation*: a verified quote exists.
- *Inferred limitation*: the LLM's inference, explicitly labelled.
- *Candidate gap*: the limitation recurs across ≥2 papers and no direct resolution was found.
- *No prior work found (search-bounded)*: a candidate plus a logged targeted search (queries, sources, date) that returned no addressing work. The system **never** prints "novel".

---

## 14. Energy-aware implementation

| Quantity | Measured or estimated? | How |
|---|---|---|
| Tokens in/out per call, agent, stage, run | **Measured** | Provider API response |
| API latency, wall-clock per stage | **Measured** | Timers |
| Sandbox CPU time, peak memory | **Measured** | Sandbox/process stats |
| Host CPU utilisation during embedding/reranking | **Measured** | `psutil` |
| GPU utilisation | Measured *only if a GPU exists* | NVML. Otherwise shown as "not available". |
| Energy of local compute | **Estimated** (or measured where RAPL is available) | CodeCarbon. Its method (RAPL vs TDP-based) is stored in `measurement_method`. |
| CO₂e of local compute | **Estimated** | CodeCarbon × regional grid intensity (cited source) |
| Energy/CO₂e of LLM API calls | **Estimated, clearly labelled**, or omitted | Optional: EcoLogits methodology (documented assumptions). Without it, only tokens are reported. |

**Optimisation:**
- Model routing: a small model for extraction and classification, a large model for synthesis, gaps and design. This is configurable, and the saving is shown.
- Caching of embeddings, paper metadata and retrieval.
- Per-project token and compute budgets, enforced by a rule.
- Recommendations computed from the metrics, e.g. "Literature stage used 61% of tokens; reducing paper count 30→15 historically changed synthesis citation coverage by X".

**Dashboard:** cost vs research-quality metrics (citation coverage, confidence, experiment success). Every number in the UI is tagged *Measured* or *Estimated*.

---

## 15. Authentication & authorisation (Clerk × FastAPI × Supabase)

- **Frontend:** Clerk middleware protects `(app)` routes. API calls send the Clerk session JWT.
- **FastAPI:** verifies the JWT signature against Clerk's **JWKS** (cached), checks `iss`, `exp`, `nbf` and the authorised parties, and extracts `sub` and the role (Clerk `publicMetadata.role`). Dependencies `require_user` and `require_admin` enforce access.
- **DB access from the backend:** the service-role connection lives **only** on the server. Every repository method takes `owner_id` and filters by it. Tests assert cross-user access fails.
- **DB access from the browser (Realtime/reads only):** Supabase's **Clerk third-party auth integration**. The browser uses the anon key plus the Clerk token, and RLS policies use `auth.jwt()->>'sub'`. This gives defence in depth: even a frontend bug cannot read another user's rows.
- **Storage:** private buckets only, with short-lived signed URLs issued by the API after an ownership check.
- **Roles:** `researcher` (default) and `admin` (KB ingestion, rule management, system metrics).

---

## 16. External APIs & services

| Service | Purpose | Cost model |
|---|---|---|
| Clerk | Auth | Free tier, then usage-based |
| Supabase | DB, pgvector, storage, realtime | Free tier (DB size limit, pauses after inactivity), then paid |
| Vercel | Frontend hosting | Free (Hobby) |
| LLM provider (**your choice, §20**) | All agents | Usage-based (per token) |
| arXiv API | Paper search + PDFs | Free (polite rate limits) |
| Semantic Scholar Graph API | Search, citations, references | Free; a free API key raises rate limits |
| OpenAlex | Broad open metadata (bias check: second database) | Free |
| Crossref | DOI verification (anti-fabrication) | Free |
| Backend host (API + worker) | Always-on Python containers | Low monthly cost |
| Code sandbox | Isolated execution | Managed: usage-based with free credits. Self-hosted: VM cost. |

---

## 17. Security & deployment challenges

1. **Long-running agents vs serverless:** handled by the separate worker service. Vercel only serves the UI.
2. **Untrusted code execution:** sandbox isolation, no network, resource limits, no secrets, AST pre-checks, approval gate.
3. **Prompt injection from papers and docs:** retrieved text is wrapped as quoted data, agents have no tool authority derived from content, and outputs are validated by rules. Paper text can never trigger actions.
4. **Fabricated citations and results:** references are rendered from verified metadata (DOI/arXiv resolve), quotes are verified against stored chunks, and numbers are matched to `results.json`.
5. **Secrets:** only `NEXT_PUBLIC_*` publishable keys reach the browser. The service-role key, LLM keys and the Clerk secret stay server-side. `.env` is git-ignored and documented in ENVIRONMENT_VARIABLES.md.
6. **Cross-tenant leakage:** RLS plus owner-scoped repositories plus authorisation tests.
7. **Cost runaway:** per-project budgets, retry caps and a global kill-switch.
8. **External rate limits:** client-side rate limiting, caching and backoff.
9. **Supabase free tier:** DB size (mitigated by curated KB sections and `halfvec`), and the project **pauses after a period of inactivity**, which matters before your demo/viva.
10. **CORS/JWT config across 3 hosts:** an explicit allowlist and Clerk authorised parties.

---

## 18. Phase-wise implementation roadmap

Each phase ends with tests passing, docs updated, a DEVELOPMENT_LOG entry, and a git commit. Status in docs is always marked **Implemented / Partial / Planned**.

| Phase | Deliverable | Verifiable "done" |
|---|---|---|
| **0. Foundations** | `researchos/` monorepo, git, docs skeleton, Supabase migrations (core tables + RLS), Clerk in Next.js, FastAPI JWT verification, CI (lint, type-check, tests) | Authn/authz tests: user A cannot read user B's project (API **and** RLS) |
| **1. Design system & shell** | Tokens, typography, app shell, landing, Clerk pages, dashboard and project CRUD on real data | Component tests; create/list/delete a project end to end |
| **2. Software KB RAG** | Ingestion pipeline, hybrid search SQL, reranker, confidence, refusal, "Ask the KB" page with passages | Retrieval eval report (Recall@k, MRR), citation-validation tests, refusal tests |
| **3. Orchestration core** | Job queue + worker, LangGraph graph skeleton, checkpointer, agent_events + Realtime monitor, approvals framework, symbolic rule engine, LLM metering. **Planning agent end to end with ◆ approval.** | Workflow tests: interrupt/resume, revision loop, crash recovery |
| **4. Literature & Synthesis** | Scholarly clients, PDF pipeline, paper index (Corpus B), Literature + Synthesis agents, explorer/compare UI | Metadata verification tests, quote verification, claim citation tests |
| **5. Gap Identification** | Gap agent, novelty search, taxonomy rules, ◆ gap selection UI | Rule tests for each gap type; no "novel" label possible |
| **6. Experiment Design + Coding + Sandbox** | Design agent + ◆, Coding agent with KB citations, static checks, sandbox runner, repair loop, code/execution UI | Sandbox escape tests (network/file/subprocess blocked), timeout tests |
| **7. Results Analysis** | Stats, charts, number-matching rule, results dashboard | Tests showing a fabricated number is rejected |
| **8. Report** | Report agent, deterministic references, PDF/DOCX export, viewer, ◆ final review | Every citation and number in an exported report traces back |
| **9. Controller + Energy** | Full bias/inconsistency checks, plan-change proposals + ◆, rollback, energy dashboard + recommendations | Fault-injection tests (failing agent → retry → rollback) |
| **10. Hardening & evaluation** | Playwright E2E, security review, deployment, **evaluation for your report**: traceability (% of outputs with provenance), repeatability (re-run with the same seed/config), efficiency (tokens/energy per stage) | E2E green on deployed staging |

Testing tools: pytest + httpx (API), a local Supabase stack (Docker) for integration and RLS tests, Vitest + Testing Library (components), and Playwright + Clerk testing tokens (E2E).

---

## 19. Additional technologies requiring your approval

| Technology | What / why | Used by | Cost | Complexity | Simpler alternative |
|---|---|---|---|---|---|
| **LangGraph** (+ Postgres checkpointer) | Stateful graph, conditional edges, `interrupt()` for HITL, durable resume. The deck already names it. | orchestration | Free (OSS) | Medium | Hand-written state machine (more code, fewer guarantees) |
| **Postgres job queue** (no Redis) | Background workflow jobs via `SKIP LOCKED` | worker | Free | Low | Redis + arq/Celery (another service to host) |
| **fastembed** (ONNX) with bge-small + bge-reranker | Local embeddings and reranking, no torch install, reproducible | RAG | Free | Low | OpenAI/Voyage embeddings API (paid, less reproducible) |
| **Sandbox: E2B** (recommended) *or* self-hosted Docker (+gVisor) | Isolated code execution | Coding agent | E2B: usage-based with free credits. Docker: VM cost and more ops work. | Low (E2B) / High (Docker) | none that is safe |
| **PyMuPDF** | High-quality PDF text + page mapping | paper pipeline | Free, **AGPL** licence (fine for an academic open-source project) | Low | `pypdf` (lower quality, permissive licence) |
| **CodeCarbon** (deck names it) | Energy/CO₂ estimation | energy manager | Free | Low | psutil-only (no energy estimate) |
| **EcoLogits** (optional) | Documented estimate of LLM-API energy | energy manager | Free | Low | Report tokens only |
| **WeasyPrint + python-docx** | PDF and DOCX export | report | Free | Low (needs system libs in Docker) | Browser print-to-PDF (less control) |
| **scipy / pandas / matplotlib** | Statistics and report figures | results/report | Free | Low | – |
| **TanStack Query, react-hook-form + zod, Shiki (or Monaco), Recharts** | Data fetching, forms, code view, charts | frontend | Free | Low | Plain fetch/useState (more bugs) |
| **Docker** (local + deploy images) | Backend/worker images, local Supabase for tests | dev/deploy | Free | Medium | – |

---

## 20. Questions that need your decision

1. **RAG interpretation:** do you approve *two separate indexes on one engine* (software KB as the primary RAG, plus a per-project literature evidence index for papers)? Your abstract's "research-based RAG" and slide 15's G7 need papers to be retrievable, so keeping papers out of RAG entirely would break the academic claims.
2. **LLM provider and budget:** which provider (Anthropic Claude / OpenAI / Google Gemini / local open-source via Ollama), and roughly what monthly spend can you afford? My recommendation is Claude with a provider abstraction, routing a smaller model for extraction and a larger one for reasoning. Local models are free but too weak or slow for reliable structured multi-agent output on typical laptops.
3. **Sandbox:** E2B (managed, quick to set up) or self-hosted Docker on a VM?
4. **Backend host:** Railway, Render, or Fly.io for the always-on API + worker? (All require a small paid plan for an always-on worker.)
5. **Research scope:** may experiment-executing workflows be **limited to AI/ML research questions** with CPU-scale experiments? Literature-only workflows (plan → synthesis → gaps → report) can still accept any topic.
6. **Users:** single researcher per project, or do you need team sharing (your 4 team members on one project)? Sharing adds a `project_members` table and role-based RLS.
7. **Timeline:** when is the demo or final evaluation? That decides how deep phases 9–10 go.
8. **Environment:** is Docker Desktop installed on this Mac, and have you already created Clerk, Supabase and Vercel accounts?
9. **Deck version:** does the newer `EDITED FINAL PPT (updated).key` differ from the `.pptx` I read?
