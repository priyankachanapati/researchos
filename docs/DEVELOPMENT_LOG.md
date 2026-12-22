# Development Log

## 2026-12-22 — Architecture approved, Phase 0 (Foundations) complete

**Decisions**
- Architecture proposal approved "as written" (now `docs/ARCHITECTURE_PROPOSAL.md`). Recommended
  defaults adopted: two-index RAG, Claude via a provider abstraction, E2B sandbox, Postgres job queue
  (no Redis), LangGraph, local fastembed models, AI/ML scope for experiment execution, single owner
  per project.
- Still open: backend host, demo date, whether the Keynote deck differs from the `.pptx`.

**Built**
- Monorepo `researchos/` with git.
- Migration `20261222000100_foundations.sql`: profiles, projects, versioned research questions,
  trigger-written append-only audit log, RLS + column grants.
- FastAPI: Clerk JWT verification, RLS-scoped transactions, `/v1/me`, `/v1/projects` CRUD, question
  versions, audit endpoint.
- Next.js 16 + Clerk Core 3: `proxy.ts` protection, sign-in/up, authenticated shell, dashboard using real
  API data, typed API client.
- CI workflow (backend + frontend jobs).

**Issues found and fixed during testing**
- The ORM sent `current_stage = NULL` on insert. The column-level grant correctly rejected it, so the
  column is now marked DB-provided (`FetchedValue`).
- Next 16 `cacheComponents` needs runtime auth reads (`<Show>`, `<SignIn>`, `<UserButton>`) inside
  `<Suspense>`. Boundaries were added with sized placeholders.
- `@types/node@20` from the scaffold conflicted with Vitest 5, so it was bumped to `^24`.
- SQLAlchemy 2.1 deprecated `.distinct(col)`, so it was replaced with `distinct_on()`.

**Verification:** backend 37/37 tests, ruff, mypy strict. Frontend 6/6 tests, eslint, tsc, production
build. Runtime check: `/dashboard` is redirected to Clerk when signed out.

## 2026-12-22 — Phase 1 (Design system & app shell)

**Built:** design tokens + shadcn/ui (Radix/Nova), Clerk shadcn theme, landing page, branded auth,
sidebar shell, dashboard, projects library, new project, research workspace, settings. Backend
summary/activity/filter endpoints and the Svix-verified Clerk webhook.

**Dependencies added (all within the approved stack/§19):** shadcn/ui + `radix-ui`, `cn`
(shadcn's official class merger), `lucide-react`, `motion` (Framer Motion), `next-themes` (theme
switching, pulled in by shadcn's toaster), `sonner`, `@tanstack/react-query`, `react-hook-form`,
`zod`, `@hookform/resolvers`, `@clerk/ui` (Clerk's shadcn theme); dev: Testing Library, jsdom,
`@vitejs/plugin-react`. `shadcn` CLI moved to devDependencies (only its CSS is used at build time).

**Issues found and fixed**
- motion 15 types reject untyped bezier arrays, so a shared typed `EASE_OUT` was added.
- React Compiler lint flagged `watch()` (replaced with `useWatch`) and shadcn's `use-mobile` hook
  (rewritten with `useSyncExternalStore`).
- Webhook settings were read from a global, so they now come from `app.state.settings`, keeping
  tests and deployments consistent.

**Browser verification:** done the same day with a Clerk *keyless* development instance (user-approved).
`@clerk/nextjs` 7 no longer self-provisions keyless keys, so the official Clerk CLI
(`npx clerk@latest init --accountless`) was run in an isolated scratch project, and only its two dev keys
were copied into the git-ignored `frontend/.env.local`. The user signed up themselves. Five UI fixes
came out of it (see IMPLEMENTATION_PLAN Phase 1).

**Local stack added:** `backend/scripts/dev-db.sh` (local `researchos_dev` database with migrations) and
`.claude/launch.json` (frontend + backend dev servers).

## 2026-12-22 — Phase 2 (Software AI/ML knowledge base, primary RAG)

**Built**
- Migration `…0200_software_kb` (pgvector, kb_sources/documents/chunks, `kb_hybrid_search`, rag_queries, RLS).
- `app/rag/`: source registry (10 official sources, pinned), sparse git fetch, parsers for 6 formats,
  structure-aware chunker, fastembed bge-small embeddings, incremental ingestion, hybrid retrieval,
  cross-encoder reranking, documented confidence and refusal, Claude grounded generation with
  native citations and mechanical citation verification, evaluation and calibration CLI.
- API `/v1/kb/{status,search,ask,history}`. UI `/knowledge`: ask box with source filters, cited answers
  (verified/unverified chips, uncited text flagged), confidence breakdown, evidence cards with
  per-score "why this passage", refusal state, history, sources table.

**Dependencies added (approved in §19):** `fastembed` (ONNX runtime, local models), `anthropic` (Claude
SDK 2.24). Frontend: shadcn `hover-card`, `collapsible`.

**Issues found and fixed**
- Admonitions lost their trailing colon ("Tip:" → "Tip"). Fixed with a shared label helper.
- Merged tiny sections took the tiny section's heading. The merged chunk now uses the larger section's heading.
- Parser changes were invisible to incremental ingestion, so `PIPELINE_VERSION` is now part of the checksum.
- Hugging Face docs contain `> [!AgentPrompt]` callouts, instructions addressed to AI assistants. These are now
  dropped at ingestion, so they cannot be retrieved and act as prompt injection.
- Citation sentinel on a closing code fence broke fence parsing (found by a component test).
- Passages kept the source's hard line wraps, so paragraphs are now reflowed.
- uvicorn `--reload` watched the documentation cache and restarted mid-request during ingestion, so reload
  is now limited to `app/`. Models are now warmed up in the background at startup.
- **Negative result:** AND keyword semantics looked like a weakness, so an OR variant was implemented. Measured
  on identical labels, it improved keyword-only recall but *lowered* the reranker's candidate-pool recall
  and the fusion ranking, with production Hit@5 unchanged. It was withdrawn (it only ran on the local dev DB).
- Reranker ablation: bge-reranker-base gave no Hit@5 gain at ~10× CPU, so MiniLM was kept
  (configurable via `KB_RERANK_MODEL`).
- Support-threshold calibration switched from F1 (degenerate under class imbalance) to Youden's J.

**Evaluation:** 77 labelled questions. Production Hit@5 = 0.919, MRR@10 = 0.802. Refusal answers 97%
of answerable questions and refuses 93% of off-topic ones (τ_refuse = 0.35). See RAG_EVALUATION.md.

## 2026-12-22 — Phase 3 (Orchestration core, Planning agent, human checkpoints)

**Built:** see IMPLEMENTATION_PLAN.md (Phase 3) and AGENT_ARCHITECTURE.md.

**Dependencies added (approved in §19):** `langgraph` 1.3, `langgraph-checkpoint-postgres` 3.3.

**Decisions**
- **Polling instead of Supabase Realtime for live events (deviation).** Realtime under RLS needs the
  Clerk ↔ Supabase third-party-auth integration and a browser Supabase client with the anon key. Locally
  we run plain Postgres (no Realtime server), so it could not be tested. The events endpoint takes an
  `after_id` cursor, so the browser fetches only new events every 1.5 s while a run is active and stops
  when it ends. Same RLS guarantees, one fewer moving part. Realtime can be added in Phase 10 if needed.
- Workflow state holds only ids; every artifact is a versioned row, so plans, decisions and rule traces
  stay queryable and audited, and checkpoints stay small.
- Approval decisions are atomic and API-only. A first version let users update `approvals` directly
  under RLS and enqueued the resume job in a separate transaction; both were removed in review.
- Planning effort defaults to `high` (intelligence-sensitive step); configurable via `AGENT_EFFORT`.

**Issues found and fixed**
- `research_plans.author_type` was mapped without enum values, so inserting `'agent'` failed. It now
  uses a shared `ActorType` enum.
- A privacy test queried a non-existent attribute; it was fixed to load the run by primary key.
- Ruff rejected `# fmt: skip` inside expressions (RUF028); the markers were removed and lines reformatted.

## 2026-12-23 — LLM providers: Claude replaced by Groq (primary) + Gemini (fallback)

**Why:** no Claude API key is available to the project team; Groq and Google Gemini offer free tiers.
This deviates from the approved architecture (§19 named Claude) at the user's explicit request.

**Changed**
- `app/llm/client.py`: `GroqProvider` (strict `json_schema`), `GeminiProvider` (`response_json_schema`),
  and `FallbackLLM`, which tries them in order, validates every reply with Pydantic and meters every
  attempt with its provider. Agents and the KB use the same chain.
- KB answers: Claude's native citations are replaced by schema-constrained *quote citations*
  (passage number + verbatim quote), still verified mechanically against the stored passage.
- Settings: `GROQ_API_KEY`, `GEMINI_API_KEY`, `LLM_PRIMARY_MODEL`, `LLM_FALLBACK_MODEL`,
  `LLM_REASONING_EFFORT`, `LLM_TIMEOUT_S`, `LLM_MAX_OUTPUT_TOKENS`. Removed `ANTHROPIC_API_KEY`,
  `KB_ANSWER_*`, `AGENT_*`.
- Dependencies: added `groq` 1.7 and `google-genai` 3.12; removed `anthropic`.

**Defaults chosen from the providers' docs (2026-12):** Groq lists strict structured outputs for the
`openai/gpt-oss` models; Gemini lists `gemini-3.5-flash-lite` as its current stable Flash model. Free-tier
quotas change often; both models are configurable.

**Issue found by the new tests:** the schema cleaner removed JSON Schema keywords such as `title`
everywhere, including a *property* named `title`, which would have made providers omit the plan title.
Property names are now never filtered.

**Trade-offs:** plan and answer quality from free models is expected to be lower than the original
design; the symbolic rules and quote verification limit the damage (non-compliant plans cannot be
approved, unverifiable quotes are flagged). Gemini's free tier may use prompts to improve Google's
products; avoid confidential research questions on it.

## 2026-12-23 — Live verification with real providers

Local stack, real `GROQ_API_KEY` and `GEMINI_API_KEY`, driven from the browser.

| Check | Result |
|---|---|
| Planning run, Groq `openai/gpt-oss-120b` | Plan v1 in 6.2 s (5,032 tokens), 8/8 rules passed |
| Request changes (switch to the Postgres/pgvector stack, StackAPI is a library not a dataset, replace FEVER) | Plan v2 in 4.4 s, all three points applied, 8/8 rules passed |
| Approve | Run completed through Planning; project paused at planning |
| KB question (pgvector cosine distance and indexes), Groq | Answered in 3.4 s; 100% of the text cited, 100% of quotes verified; confidence High |
| Forced fallback (worker started with a non-existent Groq model) | Attempt 1: Groq 404 → Gemini 503 (overloaded) → retry scheduled. Attempt 2: Groq 404 → Gemini 3.5 Flash-Lite plan in 6.9 s, all checks passed |
| Reject | Plan v3 rejected with a reason, run closed, approved v2 untouched |
| Secrets | No key in any log, the database error records or git |

**Findings and fixes**
- Free-model quality: plan v1 listed "StackAPI" (a client library) as a dataset and FEVER as a
  faithfulness metric. The rules cannot catch factual errors like these; the human checkpoint did.
- `gemini-3.8-flash` was unreliable on the free tier during testing (2 of 5 calls succeeded: 503 high
  demand, 504 deadline, ~35 s otherwise). `gemini-3.5-flash-lite` answered 3 of 3 probes in 0.7–9 s
  and produced schema-valid plans, so it is now the default fallback (`LLM_FALLBACK_MODEL` to change).
  Gemini thinking is set to `low` by default (`LLM_FALLBACK_THINKING`).
- The `llm.call` event now names the provider and the failure kind, so fallbacks are visible in the
  activity log.
- Tests read the developer's `backend/.env`, so real keys leaked into test settings (and broke the
  "no key" tests). Test settings now ignore `.env`.
- The plan tab opened on the newest version even when it was rejected; it now opens on the version
  awaiting a decision, else the approved one.
