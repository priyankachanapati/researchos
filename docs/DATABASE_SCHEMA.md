# Database Schema

Source of truth: `supabase/migrations/*.sql`. Planned tables (all later phases) are listed in
[ARCHITECTURE_PROPOSAL.md §7](ARCHITECTURE_PROPOSAL.md).

## Implemented (migration `20261222000100_foundations`)

### Identity model
- `auth.jwt()` exposes the Clerk session token (Supabase Clerk third-party auth). The backend sets the
  same `request.jwt.claims` setting and `SET LOCAL ROLE authenticated` per transaction.
- `app.requesting_user_id()` returns `auth.jwt()->>'sub'` (the Clerk user id).
- `app.is_admin()` checks `auth.jwt()->'metadata'->>'role' = 'admin'`.
- Schema `app` holds helpers and is not exposed through the Supabase Data API.

### Tables

| Table | Key columns | Notes |
|---|---|---|
| `profiles` | `id text PK` (Clerk id, `^user_…`), email, display_name, avatar_url, preferences jsonb | Created on first `/v1/me` or project creation |
| `projects` | `id uuid`, `owner_id → profiles` (default from JWT), title (3–200), description (≤5000), domain `ai_ml\|general`, status enum, current_stage enum, budget jsonb | Index `(owner_id, created_at desc)` |
| `research_questions` | `id`, `project_id → projects` (cascade), `version`, text (10–2000), created_by | Unique `(project_id, version)`; revisions insert new rows |
| `audit_log` | `id bigint identity`, occurred_at, actor_type `user\|agent\|system`, actor_id, action, entity_type, entity_id, project_id, owner_id, diff jsonb | Trigger-written, append-only |

Enums: `project_status` (draft, active, paused, completed, archived),
`research_stage` (planning … report, the 8 agent stages), `actor_type`.

### Row Level Security

| Table | authenticated may | Policy |
|---|---|---|
| profiles | select / insert / update own | `id = requesting_user_id()` |
| projects | select / insert / update / delete own | `owner_id = requesting_user_id()` |
| research_questions | select / insert where parent project is owned | `exists(projects … owner_id = uid)` |
| audit_log | select own | `owner_id = requesting_user_id()` |

`anon` has **no** privileges on any table.

### Column-level grants (defence beyond RLS)
- `projects`: INSERT only `(title, description, domain, status, budget)`; UPDATE only
  `(title, description, status, budget)`. `owner_id` and `current_stage` cannot be written by users.
- `research_questions`: INSERT only `(project_id, version, text)`, with no UPDATE (versions are immutable).
- `profiles`: INSERT `(id, email, display_name, avatar_url)`, UPDATE `(email, display_name, avatar_url, preferences)`.

### Triggers
- `*_set_updated_at`: maintains `updated_at`.
- `projects_audit`, `research_questions_audit`: `app.audit_row_change()` (SECURITY DEFINER) writes
  an audit row. The actor is taken from the JWT, or from `app.actor_type`/`app.actor_id` set by the worker.
  UPDATE rows store only the changed columns; no-op updates are not logged.
- `audit_log_no_update_delete`, `audit_log_no_truncate`: reject any modification, including from
  privileged roles.

## Implemented (migration `20261222000200_software_kb`)

Extension `vector` (pgvector) in schema `extensions`.

| Table | Key columns | Notes |
|---|---|---|
| `kb_sources` | `id`, `slug` (unique), name, framework, repo_url, ref, commit_sha, version_label, license, homepage_url, document_count, chunk_count, last_ingested_at | One per curated source |
| `kb_documents` | `id bigint`, `source_id`, path, url, title, checksum, chunk_count | Unique `(source_id, path)` |
| `kb_chunks` | `id bigint`, `document_id`, `source_id`, chunk_index, heading_path, content, token_estimate, has_code, `embedding halfvec(384)`, `tsv` (generated, weighted A/B) | HNSW `halfvec_cosine_ops` (m=16, ef_construction=64); GIN on `tsv` |
| `rag_queries` | `id`, `owner_id` (JWT default), query, source_filter, status, refusal_reason, answer jsonb, confidence jsonb, passages jsonb, model, usage jsonb, latency_ms | The user's KB question history |

Function `kb_hybrid_search(query_embedding, query_text, match_count, candidate_count, rrf_k, source_slugs)`
is SECURITY INVOKER with `hnsw.ef_search = 100`. It returns chunk ids with semantic/keyword ranks and scores and the
RRF score.

RLS: `kb_*` are readable by every authenticated user and writable only by `service_role` (ingestion).
`rag_queries` is owner-only for select and insert, with insert limited to the listed columns.

## Implemented (migration `20261222000300_orchestration`)

Enums: `run_status` (queued, running, waiting_approval, completed, failed, cancelled), `stage_status`,
`approval_status` (pending, approved, rejected, revision_requested, cancelled), `approval_gate`
(plan, gap, design, code, plan_change, report).

| Table | Purpose | Notes |
|---|---|---|
| `workflow_runs` | One research run of a project | Partial unique index: at most one queued/running/waiting run per project. Stores `seed`, `config`, `question_version`, `current_stage`, `completed_through`, `error` |
| `stage_executions` | One attempt of one stage | Unique `(run_id, stage, attempt)`; links to its output artifact |
| `agent_events` | Append-only activity log | `bigint` id used as the polling cursor; updates blocked by trigger |
| `llm_calls` | Metering of every model call | Tokens, latency, prompt hash, status |
| `research_plans` | Versioned plans | Unique `(project_id, version)`; `author_type` agent/user; `based_on`, `revision_feedback`, `rules_passed` |
| `approvals` | Human checkpoints | Unique `(run_id, gate, target_id)`; decision, feedback, decided_at |
| `rule_evaluations` | Symbolic rule trace | Rule id + version, verdict, severity, explanation, details per target |
| `jobs` | Worker queue | Lease (`locked_until`, `locked_by`), attempts/max_attempts, `run_after` backoff |

Schema `langgraph` holds the LangGraph checkpoint tables (created by the worker's `setup()`); public
access is revoked.

**Access:** `authenticated` has SELECT only on the seven user-facing tables, with owner RLS policies
(`research_plans` via the owning project). All writes go through the backend's `service_role`
transactions, so the audit log attributes them to the agent or the user. `jobs` has RLS enabled and no
policies (backend only). Audit triggers cover `workflow_runs`, `research_plans` and `approvals`.

## Implemented (migration `20261223000400_literature`)

| Table | Purpose | Notes |
|---|---|---|
| `papers` | Scholarly metadata cache shared across projects | Unique `dedupe_key`, partial unique on `lower(doi)` and `arxiv_id`; `sources[]`, `metadata_verified` + `verification` jsonb, `fulltext_status` (pending/full_text/abstract_only/failed), PDF SHA-256 (the PDF itself is not stored) |
| `paper_chunks` | Full-text passages with embeddings | `halfvec(384)` HNSW, weighted `tsv` GIN; section and page per chunk |
| `project_papers` | A project's ranked candidates | PK `(project_id, paper_id)`; relevance, rank, `included`, `inclusion_reason`, `found_by`; earlier runs' rows are marked superseded |
| `literature_searches` | One row per query per database | status ok/error/skipped, result count, error, latency |
| `paper_analyses` | Literature-agent output per run and paper | Unique `(run_id, paper_id)`; findings/limitations jsonb reference `evidence_items`; `based_on` abstract/full_text; actual model |
| `evidence_items` | Atomic citable units | kind finding_quote / limitation_quote / method_quote / passage; `verified`; page and char span |
| `syntheses` | Versioned Synthesis-agent output | Unique `(project_id, version)`; content: overview, themes, open questions, rule actions, repairs |
| `claims` | Claims of a synthesis | `claim_type` and the model's `proposed_type`; sub-question ids |
| `claim_evidence` | Claim ↔ evidence links | stance supports/contradicts |

Function `paper_hybrid_search(target_project, query_embedding, query_text, match_count, candidate_count,
rrf_k)` is SECURITY INVOKER and searches only the project's included papers.

**Access:** SELECT-only grants to `authenticated` with owner policies; `papers` and `paper_chunks` are
visible only through a `project_papers` link owned by the user. Writes come from the worker
(`service_role`). Audit triggers on `syntheses` and `project_papers`.

## Implemented (migration `20261223000500_gaps`)

| Table | Purpose | Notes |
|---|---|---|
| `gap_sets` | Versioned Gap-agent output | Unique `(project_id, version)`; status pending_selection / selected / superseded / rejected; `selected_gap_id`; `revision_feedback`; content (summary, rule actions, repairs) |
| `research_gaps` | Gaps of a set | `gap_type` (author_reported / inferred / candidate / no_prior_work_found) assigned by rules, `proposed_type`, `type_reason`; `recency` and `novelty_search` jsonb (queries, sources ok/failed, date, judged results); `addressed_by` |
| `gap_evidence` | Gap ↔ evidence links | role supports / counter |

`literature_searches.purpose` distinguishes the review (`review`) from targeted gap checks (`gap_check`).
SELECT-only grants with owner policies; audit trigger on `gap_sets`.

## Implemented (migration `20261223000600_experiments`)

| Table | Purpose | Notes |
|---|---|---|
| `experiments` | Versioned designs for a selected gap | Unique `(project_id, version)`; status pending_approval / approved / superseded / rejected; content = the design (+ repairs); `rules_passed` |
| `experiment_code` | Versioned code drafts | Unique `(experiment_id, version)`; files, entrypoint, notes, checked KB citations, static-check results, repair attempts, `ready` |
| `executions` | Every sandbox run | kind smoke / full; status succeeded / failed / timeout / invalid_results / error; exit code, stdout/stderr tails, validated results, problems, sandbox id, provider, duration, timeout |

SELECT-only grants with owner policies; audit triggers on `experiments` and `experiment_code`.

## Implemented (migration `20261223000700_results`)

| Table | Purpose | Notes |
|---|---|---|
| `result_analyses` | Versioned analyses of a successful full run | Unique `(project_id, version)`; `execution_id`, `experiment_id`; `statistics` (computed: descriptives, comparisons, Holm-adjusted p-values, warnings, hypothesis → comparisons); `content` (the agent's interpretation + repairs); `rules_passed` |

SELECT-only grant with an owner policy; audit trigger. Rule results (RES-001…007) live in
`rule_evaluations` with `target_type = result_analysis`.

## Implemented (migration `20261223000800_reports`)

| Table | Purpose | Notes |
|---|---|---|
| `reports` | Versioned report drafts for the ◆ final review | Unique `(project_id, version)`; status pending_approval / approved / superseded / rejected; `content` (title + sections citing papers by key, repairs); `references_list` (rendered from paper metadata, citation order); `context` (the deterministic facts it was written from: papers, claims, gap, design, code, execution, analysis, seed); `rules_passed`; `revision_feedback`; `analysis_id` |

SELECT-only grant with an owner policy; audit and updated_at triggers. PDF/DOCX are rendered on request,
not stored.

## Implemented (migration `20261223000900_controller_energy`)

| Table | Purpose | Notes |
|---|---|---|
| `controller_findings` | What the controller detected | kind failure / inconsistency / bias / quality / drift; severity; `code` (CTL-…); description, evidence, recommendation; status open / addressed / dismissed (the owner may change only `status`); `approval_id` of the plan-change gate it led to |
| `energy_measurements` | Local compute per worker job | `duration_s` measured; `energy_kwh`, `emissions_kg` estimated by CodeCarbon; `method`, `country_iso`, `details` (CPU mode, assumed TDP, power); `stages` the job ran |
| `executions` (+columns) | Sandbox usage | `cpu_seconds`, `peak_mem_mb` measured inside the sandbox |
