# Testing Documentation

## Running tests

```bash
# Backend: starts a disposable pgvector/Postgres 17 container on 127.0.0.1:54329
cd backend
eval "$(./scripts/test-db.sh)"     # exports TEST_DATABASE_URL
uv run ruff check . && uv run mypy app && uv run pytest
./scripts/test-db.sh stop          # optional cleanup

# Frontend
cd frontend
npm run lint && npm run typecheck && npm test && npm run build
```

Without `TEST_DATABASE_URL`, database tests are **skipped** (reported as `s`), not passed.

## How the database tests work
A fresh `researchos_test` database is created per run. `tests/db/supabase_shim.sql` recreates what
Supabase provides (roles `anon`/`authenticated`/`service_role`, `auth.jwt()`, default grants), then
every migration is applied in order. The shim is test-only and must never be applied to Supabase.

Clerk is simulated with a throwaway RSA key and an in-memory JWKS. Tokens are minted with the same claims Clerk
issues.

## Current suites (through Phase 10): 261 backend (+3 live E2B, skipped without a key) + 88 frontend tests + 6 end-to-end tests (+2 live), all passing

| Suite | What it proves |
|---|---|
| `test_auth.py` | Valid tokens accepted. Expired, wrong issuer, wrong azp, not-yet-valid, missing/invalid sub, unknown kid, forged signature, HS256 confusion and garbage are rejected. Protected routes return 401 without a token. |
| `test_projects_api.py` | CRUD, validation, status rules, question versioning, audit trail, and **user B cannot read, modify, delete or list user A's project** (all 404/empty). |
| `test_rls.py` | Directly in SQL, with no app code: other users see 0 rows with no WHERE clause, cannot update/delete, cannot insert into foreign projects, cannot spoof `owner_id` or create others' profiles. `anon` is denied. The audit log is append-only even for superusers. |
| `test_dashboard_api.py` | Summary counts only the caller's projects; the activity feed spans projects, shows deleted projects as untitled and excludes others' data; status/search filters, totals, pagination, LIKE wildcards treated literally. |
| `test_webhooks.py` | Svix signatures: valid, rotated list, tampered body/id/signature, missing headers, replay window. Lifecycle: created/updated sync the profile; deleted removes only that user's data and is audited as `clerk-webhook`; a forged request has no effect; disabled without a secret. |
| `rag/test_parsing_chunking.py` | Markdown/MyST/MDX/reST/notebook/sphinx-gallery parsing, JS blocks dropped, AgentPrompt callouts dropped, HTML embeds removed, FastAPI includes resolved, code fences never split, size limits, tiny-section merge, glob and URL mapping, source registry validity. |
| `rag/test_confidence_generation.py` | Confidence formulas, refusal threshold, calibration loading, citation verification (whitespace-normalised, out-of-range, fabricated), grounding metrics. Answer generation over a scripted provider chain: numbered-passage prompt, quote citations verified or flagged (fabricated, out of range), segment joining, insufficient evidence, Groq → Gemini fallback recorded in usage, all-providers-down error. |
| `rag/test_kb_api.py` | Real pipeline and SQL with deterministic fake models: incremental re-ingestion and deletions, hybrid search with scores and source filter, answered/refused/retrieval-only paths (refusal makes **no** generation call), private history, status, validation, users cannot write the corpus. |
| `orchestration/test_workflow.py` | Real LangGraph graph, Postgres checkpointer, job queue and rules with a scripted fake LLM: full plan → approve flow, rule-repair loop, revision with feedback, rejection, non-compliant plan blocked by APPROVAL-001, edit-then-approve, transient error retried, permanent error fails the run, **crash recovery** (lease expires mid-run, another worker resumes from the checkpoint), resume by a fresh runner, start guards, cancellation, cross-user privacy. |
| `orchestration/test_rules.py` | Every plan rule on passing and failing inputs, catalogue loading, rule versions and explanations, APPROVAL-001. |
| `orchestration/test_workflow_api.py` | HTTP flow with incremental event cursor, run detail and usage, approvals inbox and history, decision validation, APPROVAL-001 over HTTP, cancel, isolation (404 for other users), agents disabled without a key. |
| `test_llm_providers.py` | Provider chain without network: JSON-schema conversion (refs inlined, property names preserved, closed objects), Groq strict request shape, Groq and Gemini error classification (429, 5xx, auth, schema-invalid, timeout, safety block), fallback on every Groq failure kind, schema-invalid output falls back, retryable vs permanent when all fail, settings → chain. |
| `test_literature_units.py` | No network: arXiv Atom / Semantic Scholar / OpenAlex parsing (mocked HTTP), retry on 429, no personal data sent, DOI/arXiv normalisation, merge and dedupe, Crossref/DataCite/arXiv verification (title match, mismatch, DataCite software excluded), SSRF guard (http, credentials, private/loopback/link-local/IPv6, unsafe redirect), size cap and non-PDF rejection, PDF extraction (sections, pages, references dropped), quote location, quote verification and limitation downgrade, SYN rules and deterministic fixes. |
| `orchestration/test_literature_flow.py` | Real Postgres + graph with fake databases, fake verifier, generated PDFs and a scripted model: search log (3 × 3), unverifiable paper excluded with reason, full text vs abstract fallback, references not indexed, paraphrased quote flagged (LIT-003), synthesis repair rounds then reclassification and removal recorded, claims linked only to verified evidence, continue from approved plan (no re-planning, synthesis v2), too few papers stops the run (LIT-002), source outage logged not fatal, analysis failures recorded, HTTP API, and **another user cannot see cached papers, passages or evidence (RLS)**. |
| `test_gap_units.py` | Gap taxonomy on 10 evidence/search combinations (incl. partly related work → candidate) (incl. same paper twice ≠ recurrence, one database → candidate only, judgement unavailable → inferred), taxonomy rules reject unsupported labels, novelty wording blocked then removed, uncited gaps dropped, gap-selection rule. |
| `orchestration/test_gaps_flow.py` | Real Postgres + graph: gap set with repair rounds and recorded fixes, rule-assigned types (author-reported, search-bounded no-prior-work, inferred), logged targeted searches, per-gap rule trace, selection completes the run; addressing work found → no strong label; partly related work → candidate; unavailable judgement → no search-bounded label; revise → v2 with feedback, reject → run closed with review kept; start from synthesis (no re-planning or re-reading); RLS hides gaps from other users. |
| `test_experiment_units.py` | Static checks: clean code passes; 12 escape attempts blocked (socket, aliased subprocess, urllib, requests, threading, os.system, eval, `__import__`, rmtree, unknown package, /etc/passwd, ~/.ssh); missing seeds/results/smoke; results contract; DES rules; execution classification; E2B runner with a mocked SDK (network off, only SMOKE passed, sandbox destroyed on success, timeout and crash). |
| `test_dataset_export.py` | KB retrieval export: files, row/embedding alignment, float16 shapes, cache reuse. |
| `orchestration/test_experiment_flow.py` | Design → code (static repair, smoke) → code gate → full run; failing code blocked by CODEGATE-001 then revised, and code regenerated from the design still receives that request; design breaking DES-002 blocked by APPROVAL-001; full-run failure fails the run and keeps the record; missing sandbox fails clearly; unreachable sandbox retried then failed; code gate switched off; resume from design without redoing earlier stages; RLS hides experiments from other users. |
| `test_analysis_units.py` | Statistics against scipy (paired t-test over items, exact McNemar on binary items, seed fallback with warnings, Holm adjustment, identical / constant / single-unit inputs, alpha parsing, per-item design mismatch incl. Unicode hyphens); per_item contract; number matching (rounding, percentages, "p <" thresholds, "1" for 0.97 rejected, CI level); **a fabricated number is rejected (RES-001)**; verdicts vs tests (RES-002); significance claims incl. negations (RES-003); failed run (RES-004); warnings; the agent repairs a fabricated draft. |
| `orchestration/test_analysis_flow.py` | Real Postgres + graph: full run → analysis with per-item McNemar; a fabricated, over-claiming first draft is repaired (RES-001/002/003); all RES rules stored; re-analysis from `start_from: "analysis"` redoes nothing else; one-seed results give no test; a failed full run is never analysed and blocks `analysis` (409); RLS hides analyses. |
| `test_report_units.py` | References from metadata (citation order, numbering, unknown keys never rendered, APA authors incl. > 20, DOI / arXiv / URL); a faithful report passes REP-001…007; invented keys, author-year, numbered and internal (E14) citations blocked; untraceable numbers blocked while record numbers pass; short sections, unsupported significance, novelty (search-bounded wording allowed), warnings; an unadjusted p-value labelled "adjusted" rejected; scientific notation matched at its written precision; export escapes markup, numbers citations, is deterministic, renders a real PDF and a DOCX with figures and references; the footer states the review status; the agent repairs an invented citation and number. |
| `orchestration/test_report_flow.py` | Real Postgres + graph: an invented report fails REP-001/002/005 after its repairs, is never given references for unknown keys and cannot be approved (APPROVAL-001); revision with feedback builds on it; v2 approved completes the run and the project; `start_from: "report"` redoes nothing else; rejecting a later report closes the run and keeps the approved one. |
| `test_controller_units.py` | Every CTL rule on a healthy and a crafted failing review snapshot (venue, author, preprint, year, positive-only, single database, too few papers, citation coverage, full text, drift with the unaddressed sub-questions); only quality/drift errors propose plan changes; BUDGET-001; REP-008 (unsupported blocks, judge unavailable passes with a note); the sandbox usage wrapper measures CPU and memory and keeps failures visible; recommendations computed from the numbers. |
| `orchestration/test_controller_flow.py` | Real Postgres + graph: findings recorded and a plan change proposed behind the gate; revise with feedback; approve → new approved plan and a second literature review; decline → gaps; **fault injection**: transient failure retried, permanent failure → CTL-FAIL-001 with where to resume, next run resumes from the approved plan; rollback supersedes later approvals without deleting and redoes from design (409 during an active run); token budget stops a stage; a real CodeCarbon measurement; energy summary, findings list/dismiss and privacy over HTTP. |
| `sandbox/test_e2b_live.py` | **Live E2B** (needs `E2B_API_KEY`): outbound network blocked, no secrets in env, timeout enforced, data files and scientific stack available. |
| `test_schema_alignment.py` | ORM models match migrations; every public table has RLS enabled. |
| `frontend/src/lib/__tests__/validation-format.test.ts` | zod limits equal the API's, trimming, relative time, audit descriptions derived only from diffs, list query strings. |
| `frontend/src/components/research/__tests__/display.test.tsx` | Status badge, pipeline rail (not started / current / literature-only), activity timeline, stat cards show API counts verbatim. |
| `frontend/src/components/research/__tests__/interactions.test.tsx` | New-project form blocks invalid input and submits trimmed values. Archive and restore call the API; delete requires explicit confirmation and can be cancelled. |
| `frontend/src/components/knowledge/__tests__/knowledge.test.tsx` | Markdown block parsing, no raw HTML rendered, citation chips (verified/unverified), uncited text flagged, chip → passage navigation, citations on code blocks, confidence meter shows every component. |
| `frontend/src/components/workflow/__tests__/workflow.test.tsx` | Approval panel (approve, feedback required for revision, APPROVAL-001 disables approve, decided state), rule trace ordering and summary, run control (disabled without a key with the reason, start, waiting link, cancel), start guards, event timeline, plan document, pipeline rail waiting/complete states. |
| `frontend/src/components/literature/__tests__/literature.test.tsx` | Paper card (verification, full text, similarity, sources, DOI link, verified vs unverified quotes, author-stated vs inferred limitations, exclusion reason, lazy abstract), claim list (grouping, evidence, reclassification disclosed), run control continue/re-plan and the question-version guard. |
| `frontend/src/components/gaps/__tests__/gaps.test.tsx` | Gap card (assigned vs proposed type, reason, author-stated evidence, counter-evidence, warnings, logged search), selection panel (choose before approving, chosen id sent, feedback required, decided state), run control continue/redo and gap banner. |
| `frontend/src/components/experiments/__tests__/experiments.test.tsx` | Design view, execution card (results table, failures), code view (files, citations, attempts, smoke run), blocked code gate allowing revision. |
| `frontend/src/components/results/__tests__/results.test.tsx` | Formatting never shows a tiny p as 0; interval chart direct labels and hover tooltip (mean, 95% CI, n); comparison table states significance only from the adjusted p-value and shows why no test ran. |
| `frontend/src/components/reports/__tests__/reports.test.tsx` | Report prose: paragraphs, numbered citations link to references, markup shown as text; authenticated download returns the file and surfaces API errors. |
| `frontend/src/components/controller/__tests__/controller.test.tsx` | Findings (open vs closed, recommendation, dismiss), rollback only after confirmation and never during an active run, energy formatting of tiny estimates, token bars with tooltip, plan-change explanation at the plan gate, run card points to the plan. |
| `frontend/src/lib/__tests__/run-refresh.test.tsx` | When a polled run changes status or stage, the project's cached stage data (plans, gaps, experiments, report) is marked stale, so a tab opened right after a gate shows the new data; other projects are untouched. |
| `frontend/src/lib/__tests__/api.test.ts` | Bearer token attached, no call without a session, FastAPI error and validation messages surfaced, network failure and 204 handled. |

## End-to-end (Playwright, Phase 10): 6 tests + 2 live tests, passing

Run against the running app (frontend :3000, API :8000): `cd frontend && npm run e2e`. The global setup
loads `.env.local`, gets a Clerk **testing token** for the development instance (`@clerk/testing`) and
makes sure the dev-only test user `researchos-e2e+clerk_test@example.com` exists (Clerk Backend API, no
password; sign-in uses a one-time ticket). Keys are read from `.env.local` and never printed.

| Spec | What it proves |
|---|---|
| `e2e/public.spec.ts` | Landing page renders with the security headers; signed-out visitors are sent to sign in; the API answers 401 with `no-store` without a session. |
| `e2e/signed-in.spec.ts` | A real browser signs in through Clerk, creates a project through the form, opens Research plan, Results, Report, Energy and Agent activity (each empty state), finds the project in the list and deletes it after confirming (the API must answer 204; leftovers of earlier interrupted runs are deleted too), and loads the approvals inbox and the knowledge base. |
| `e2e/live.spec.ts` (opt-in: `npm run e2e:live`) | Uses the real providers through the API and the worker: the knowledge base returns a grounded answer, and a new project's research run produces a plan with rule checks and stops at the plan approval gate; the run is then cancelled and the project deleted. About 30 s, a few thousand LLM tokens. |

`e2e/helpers.ts` reads the test user's project list straight from the API (with the browser session's
token) before deleting through the UI. An earlier version counted links while the list was still loading,
saw none and passed without deleting anything; test projects accumulated until the live test hit the
2-active-runs limit.

Not covered end to end: the stages after planning (literature to report) in one browser run. They call
scholarly APIs and E2B and take many minutes; they are covered by the flow tests and were verified live
(DEVELOPMENT_LOG.md).

## Retrieval evaluation (offline, real models)
`uv run python -m app.rag.cli eval [--write-calibration]` runs the labelled set
`app/rag/eval/kb_eval.jsonl` against the real corpus and models. It reports Hit@k, MRR and nDCG for the
semantic, keyword, hybrid and reranked rankings, and calibrates the refusal and support thresholds.
Results are in [RAG_EVALUATION.md](RAG_EVALUATION.md).
