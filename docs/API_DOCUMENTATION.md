# API Documentation

Base URL: `NEXT_PUBLIC_API_URL` (local: `http://localhost:8000`). Interactive OpenAPI docs are served at
`/docs` outside production.

All `/v1` endpoints require `Authorization: Bearer <Clerk session token>`. Errors use
`{"detail": "..."}`. Requests for another user's resources return **404**, never 403, so ids cannot be
probed.

## Health
| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/health` | none | `{"status":"ok"}` (liveness) |
| GET | `/health/ready` | none | 200 `{"status":"ok","database":true}` or 503 |

## Identity
| Method | Path | Description |
|---|---|---|
| GET | `/v1/me` | Returns the caller's profile, creating it on first call. Role comes from Clerk `publicMetadata.role`. |

## Projects
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/v1/projects` | `limit` 1–100 (50), `offset` ≥0, repeated `status=`, `q` (title/description search, ≤200 chars) | `{items: Project[], total, limit, offset}`, most recently updated first |
| POST | `/v1/projects` | `{title, description?, domain?: "ai_ml"\|"general", research_question?}` | 201 `Project` |
| GET | `/v1/projects/{id}` | | `Project` or 404 |
| PATCH | `/v1/projects/{id}` | `{title?, description?, status?: "draft"\|"paused"\|"archived"}` | `Project`; 422 for workflow-owned values |
| DELETE | `/v1/projects/{id}` | | 204 (cascades to questions; audit rows are kept) |
| GET | `/v1/projects/{id}/questions` | | `ResearchQuestion[]`, newest version first |
| POST | `/v1/projects/{id}/questions` | `{text}` (10–2000 chars) | 201 new version |
| GET | `/v1/projects/{id}/audit` | `limit` 1–200 | `AuditEntry[]`, newest first |

`Project`: `id, title, description, domain, status, current_stage, created_at, updated_at,
research_question: {id, version, text, created_at} | null` (latest version).

Unknown body fields are rejected with 422.

## Dashboard
| Method | Path | Description |
|---|---|---|
| GET | `/v1/dashboard/summary` | `{total_projects, by_status: {draft, active, paused, completed, archived}, research_question_versions, last_activity_at}`, computed live from the caller's rows |
| GET | `/v1/activity?limit=1–100` | Audit entries across the caller's projects, newest first, each with `project_id` and the project's current `project_title` (`null` if deleted) |

## Webhooks
| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/v1/webhooks/clerk` | Svix signature (`svix-id`, `svix-timestamp`, `svix-signature`) | `user.created`/`user.updated` upsert the profile; `user.deleted` deletes the profile and cascades to the user's projects. 400 on a bad signature or a timestamp more than 5 min off; 503 if `CLERK_WEBHOOK_SIGNING_SECRET` is unset; other event types are acknowledged with 204. |

## Knowledge base (software AI/ML RAG)
| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/v1/kb/status` | | `{sources: KBSource[], total_chunks, generation_enabled, answer_model, thresholds}` |
| POST | `/v1/kb/search` | `{query (3–1000), sources?: slug[], top_k? (1–20, default 8)}` | `{query, passages: Passage[], confidence, candidates_considered, timings_ms}` (no LLM call) |
| POST | `/v1/kb/ask` | `{query, sources?}` | 201 `AskResponse`, stored in the caller's history |
| GET | `/v1/kb/history?limit=1–100` | | `[{id, query, status, confidence_score, confidence_label, created_at}]` |
| GET | `/v1/kb/history/{id}` | | `AskResponse` (404 for other users' questions) |

`AskResponse.status`:
- `answered`: grounded answer in `answer.segments[]`, each `{text, citations: [{passage_rank, cited_text, start_char, end_char, verified}]}`
- `refused`: below the relevance threshold, or the model reported insufficient evidence; see `refusal_reason`
- `retrieval_only`: generation not configured; evidence only
- `error`: the answer model failed; evidence is still returned

`Passage` carries the content, heading path, source/version/licence, document URL and every
score: `semantic_rank`, `semantic_similarity`, `keyword_rank`, `keyword_score`, `rrf_score`,
`rerank_logit` and `relevance`. `confidence` carries `{method, kind, score, label, components,
weights, thresholds, below_refusal_threshold}`. The methodology is in RAG_ARCHITECTURE.md §4.

## Workflows, plans and approvals (Phase 3)

Errors from workflow actions use `{"detail": "..."}` or, when there is structured context,
`{"detail": {"message": "...", "details": {...}}}`.

| Method | Path | Response / notes |
|---|---|---|
| GET | `/v1/system/capabilities` | `{agents_enabled, agent_model, kb_answers_enabled}`; agents are enabled when `GROQ_API_KEY` and/or `GEMINI_API_KEY` is set; `agent_model` names the provider chain, e.g. `groq/openai/gpt-oss-120b → gemini/gemini-3.5-flash-lite` |
| GET | `/v1/rules` | Symbolic rule catalogue: id, version, applies_to, severity, title, description, rationale |
| POST | `/v1/projects/{id}/runs` | 201 `Run` (status `queued`, random `seed`). 503 agents not configured · 404 · 409 archived project or a run already active · 422 no research question |
| GET | `/v1/projects/{id}/runs` | Runs, newest first |
| GET | `/v1/runs/{id}` | `{run, stages[], usage{calls,input_tokens,output_tokens,total_latency_ms,by_model}, pending_approval_id}` |
| POST | `/v1/runs/{id}/cancel` | Cancels an active run, withdraws pending approvals, fails queued jobs. 409 if already finished |
| GET | `/v1/runs/{id}/events?after_id=&limit=` | Events with `id > after_id`, ascending (incremental polling; limit ≤ 500) |
| GET | `/v1/projects/{id}/plans` | Plan versions, newest first |
| GET | `/v1/plans/{id}` | `{plan, evaluations[] (rule trace with titles), approval}` |
| GET | `/v1/approvals?status=pending\|decided\|all&limit=` | The caller's approvals with `project_title` |
| POST | `/v1/approvals/{id}/decision` | Body `{decision: "approve"\|"reject"\|"request_revision", feedback?, edited_plan?}` (extra fields rejected). 422 feedback missing for a revision, `edited_plan` on a non-approve decision, invalid or non-compliant edited plan, or **APPROVAL-001** (`details: {rule, failing_rules}`) · 409 no longer pending |

All of these are owner-scoped and RLS-protected; another user's ids return 404.

## Literature review and synthesis (Phase 4)

| Method | Path | Response / notes |
|---|---|---|
| POST | `/v1/projects/{id}/runs` | Body (optional) `{"start_from": "auto" \| "planning" \| "literature"}`. `auto` continues from the approved plan for the current question version; `literature` without one → 409 |
| GET | `/v1/projects/{id}/literature` | Latest review: `{run_id, papers[{paper, relevance, rank, included, inclusion_reason, found_by, analysis}], searches[], evaluations[] (LIT-*)}` |
| GET | `/v1/projects/{id}/papers/{paper_id}/abstract` | `{abstract}` (only for papers linked to the project) |
| GET | `/v1/projects/{id}/syntheses` | Synthesis versions, newest first |
| GET | `/v1/syntheses/{id}` | `{synthesis, claims[{text, claim_type, proposed_type, sub_question_ids, evidence[{quote, paper_ref, page, verified, url, stance, kind}]}], evaluations[] (SYN-*)}` |
| POST | `/v1/projects/{id}/evidence/search` | Body `{query (3–500 chars), top_k ≤ 20}` → hybrid search over the project's included papers |

All owner-scoped; another user's ids return 404.

## Research gaps (Phase 5)

| Method | Path | Response / notes |
|---|---|---|
| POST | `/v1/projects/{id}/runs` | `start_from` also accepts `"gaps"` (needs a synthesis for the current question; else 409). `auto` picks the furthest completed stage |
| GET | `/v1/projects/{id}/gap-sets` | Gap-set versions, newest first |
| GET | `/v1/gap-sets/{id}` | `{gap_set, gaps[{gap_type, proposed_type, type_reason, recency, novelty_search, addressed_by, evidence[{role, author_stated, quote, paper_ref, …}], evaluations[]}], evaluations[] (gap-set rules), approval}` |
| POST | `/v1/approvals/{id}/decision` | For the gap gate: `{"decision": "approve", "selected_gap_id": "…"}` (GAPSEL-001: missing or foreign gap → 422), or `request_revision` with feedback, or `reject`. `edited_plan` is rejected for this gate |

## Experiments (Phase 6)

| Method | Path | Response / notes |
|---|---|---|
| GET | `/v1/system/capabilities` | now also `sandbox_enabled` (E2B key configured) |
| POST | `/v1/projects/{id}/runs` | `start_from` also `"design"` (needs a selected gap) and `"coding"` (needs an approved design); `auto` picks the furthest |
| GET | `/v1/projects/{id}/experiments` | Design versions, newest first |
| GET | `/v1/experiments/{id}` | `{experiment, gap_title, evaluations (DES-*), approval, code[] (versions), latest_execution}` |
| GET | `/v1/experiment-code/{id}` | `{code (files, citations, attempts, ready), evaluations (CODE-*), approval, executions[]}` |
| POST | `/v1/approvals/{id}/decision` | Design gate: approve blocked by APPROVAL-001 while DES errors fail. Code gate: approve blocked by CODEGATE-001 unless the code is ready |

## Results analysis (Phase 7)

| Method | Path | Response / notes |
|---|---|---|
| POST | `/v1/projects/{id}/runs` | `start_from` also `"analysis"` (409 unless the approved design has a successful full run); `auto` picks it when one exists |
| GET | `/v1/projects/{id}/analyses` | Analysis versions, newest first: `{id, version, execution_id, experiment_id, rules_passed, model, created_at}` |
| GET | `/v1/analyses/{id}` | `{analysis (statistics, content), experiment_title, experiment_version, design, execution, evaluations (RES-*)}`; 404 for other users |

## Reports (Phase 8)

| Method | Path | Response / notes |
|---|---|---|
| POST | `/v1/projects/{id}/runs` | `start_from` also `"report"` (409 unless the latest successful run has an analysis); `auto` picks it when one exists |
| GET | `/v1/projects/{id}/reports` | Report versions, newest first: `{id, version, status, analysis_id, rules_passed, model, created_at}` |
| GET | `/v1/reports/{id}` | `{report (content, references_list, revision_feedback), numbered (sections with [n] citations), evaluations (REP-*), approval, provenance, statistics}` |
| GET | `/v1/reports/{id}/export?format=pdf\|docx` | The rendered file (`application/pdf` or DOCX), `Content-Disposition: attachment`, `Cache-Control: no-store`; 404 for other users |
| POST | `/v1/approvals/{id}/decision` | Final review (`gate = report`): approve blocked by APPROVAL-001 while REP errors fail; approve completes the run and marks the project completed; revise writes a new version with the feedback; reject closes the run |

## Controller and energy (Phase 9)

| Method | Path | Response / notes |
|---|---|---|
| GET | `/v1/projects/{id}/findings` | Controller findings, newest first (kind, severity, code, description, evidence, recommendation, status, approval_id) |
| PATCH | `/v1/findings/{id}` | `{status: open \| dismissed \| addressed}`; only the owner (RLS), only the status column |
| POST | `/v1/projects/{id}/rollback` | `{to: literature \| gaps \| design \| coding \| analysis \| report}` → 201 run started at `to`; approved work after it superseded; 409 while a run is active |
| GET | `/v1/projects/{id}/energy` | `{totals, stages[], models[], runs[], sandbox[], methods, recommendations[]}`; every figure's method is named |
| POST | `/v1/approvals/{id}/decision` | Plan change (`gate = plan_change`): approve blocked by APPROVAL-001 while PLAN errors fail; approve repeats the literature review with the new plan; reject continues with the current plan |
