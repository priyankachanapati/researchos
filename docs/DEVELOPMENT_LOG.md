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

## 2026-12-23 — Phase 4 (Literature analysis and synthesis)

**Built:** see IMPLEMENTATION_PLAN.md (Phase 4), AGENT_ARCHITECTURE.md and RAG_ARCHITECTURE.md §7.

**Dependencies added (approved in §19):** `pymupdf` (AGPL; acceptable for this academic open-source
project). **External services added:** DataCite REST API for DOIs not registered at Crossref (free, no
key) — an extension of the approved "DOI verification" step, added after the live run below.

**Live run (real arXiv, Semantic Scholar, OpenAlex, Crossref; Groq), continued from approved plan v2**

| Measure | Result |
|---|---|
| Searches | 18 (6 queries × 3 databases); 12 succeeded, 6 Semantic Scholar requests refused (429, no API key), logged |
| Candidates | 73 unique after merging |
| Included | 8 verified papers (5 via arXiv, 3 via Crossref), all with open-access full text (6–18 pages) |
| Passages indexed | 344 |
| Quotes | 43 extracted, **43/43 found verbatim** |
| LIT rules | all passed |
| Synthesis | 7 claims: 3 consensus (2–3 papers each), 1 contradiction (both sides, different papers), 3 findings; first draft passed SYN-001…003; SYN-004 warned that sub-question Q2 was not addressed |
| Model use | 9 calls, all Groq `openai/gpt-oss-120b`, 25,185 input + 18,380 output tokens |
| Duration | 5 min 49 s (search ~1.5 min, analyses 3–36 s each as Groq throttled) |

**Issues found in the live run and fixed**
- Zenodo DOIs (`10.5281/…`) are registered at DataCite, not Crossref, so real records were rejected as
  "DOI not found". Verification now falls back to DataCite and excludes records typed as datasets or
  software ("registered at DataCite as Software, not a paper").
- Analyses and syntheses recorded the provider *chain* as their model; they now record the model that
  actually answered.
- The same sentence extracted as both a finding and a limitation appeared twice as evidence; evidence is
  now deduplicated per paper before synthesis.
- bge-small similarities cluster (0.81–0.88), so whole-percent "relevance" looked identical; the UI now
  shows the cosine similarity with three decimals.
- pgvector's `<=>` operator lives in the `extensions` schema; raw SQL outside the search function now
  qualifies it (`operator(extensions.<=>)`).

**Known limitations (not fixed in this phase)**
- One included paper was in Indonesian; there is no language filter yet.
- Without a Semantic Scholar key, a third of searches are lost to rate limits.
- Free-model synthesis quality is reasonable but claims still need human review; Phase 5's gap selection
  is the next human checkpoint.

## 2026-12-23 — Phase 5 (Gap identification)

**Built:** see IMPLEMENTATION_PLAN.md (Phase 5) and AGENT_ARCHITECTURE.md (Gap Identification agent).
No new dependencies or services.

**Live run (continued from synthesis v1; Groq; real arXiv, Semantic Scholar, OpenAlex)**

| Step | Result |
|---|---|
| Gap set v1 | 5 gaps in 4.6 s, no rule repairs; targeted searches ~90 s per gap |
| v1 labels | 1 author-reported, **4 "no prior work found"** |
| Review of v1 | Too strong. Gaps were scoped to "API documentation", and the yes/no judge marked related work in other settings as "does not address" (e.g. a 2023 analysis of fusion functions across domains for the "generalisability" gap) |
| Fix | Three-way judgement (addresses / partially / unrelated); `no_prior_work_found` now requires no result that even partly addresses the gap (GAP-004 v2); partial matches cap the label at `candidate` |
| Revision (via the UI, with feedback to state gaps in general terms) | Gap set v2: 5 gaps — **2 author-reported, 3 candidate, 0 no-prior-work**; e.g. 4 and 3 partly related results for the faithfulness and scalability gaps; a result directly addressing the "RRF constant k" gap |
| Selection | G1 (claim-level faithfulness) selected on this verification project; run completed through gaps |
| Model use | 12 calls, all Groq, 39,982 tokens |
| Searches | 90 targeted searches logged; 30 failed (Semantic Scholar 429 without an API key) |

**Other issues found and fixed**
- Gap rationales and type reasons showed internal evidence labels ("E21–E24", "verified quote E4"); they
  are now replaced by paper references before saving.
- Gap-check searches were counted with the literature review's searches; searches now carry a purpose and
  the review only counts its own.

**Known limitations**
- Absence judgements still rely on the model reading titles and abstracts of 6 results per gap; the label
  is explicitly search-bounded and the evidence is shown, but it is not a systematic review.
- Without a Semantic Scholar key a third of targeted searches fail; failed databases are shown per gap.

## 2026-12-23 — Phase 6 (Experiment design, coding, sandbox)

**Built:** see IMPLEMENTATION_PLAN.md (Phase 6), AGENT_ARCHITECTURE.md and SECURITY_DOCUMENTATION.md.

**Dependencies added (approved in §19: "Sandbox: E2B (recommended)", confirmed by the user):**
`e2b-code-interpreter` 2.11 (with `e2b` 2.68).

**Decisions**
- **Offline data:** with the sandbox network off, experiments use a platform-provided catalogue. The
  knowledge base is exported with its *stored* embeddings and the labelled questions with query
  embeddings, so dense, sparse and fused retrieval can be compared with no model download.
- **No LLM inside experiments:** metrics must be computable from data (DES-002). Gaps about LLM
  behaviour (e.g. claim-level faithfulness) get a measurable proxy and an explicit statement of what is
  lost (`limitations_vs_gap`).
- **Two safety layers:** static AST checks before running, E2B isolation while running.
- **Failing code is not offered for approval:** CODEGATE-001; the researcher can still request a revision.

**Live run (design stage, Groq; E2B key not yet configured)**
- From selected gap G1 (claim-level faithfulness), the design agent produced v1 in 3.9 s (4,101 tokens):
  dense_only vs rrf_hybrid on `researchos-kb-retrieval`, coverage@10, precision@10 and latency, paired
  t-test, 3 seeds, ≤ 10 min; **7/7 DES rules passed on the first draft**; it states that retrieval
  coverage is only a proxy for claim-level faithfulness.
- Observation for the researcher: retrieval is deterministic, so the three seeds will not vary results.
- The run card correctly warns that code cannot run until `E2B_API_KEY` is set. The design is left
  pending for the researcher's decision.

**Issue found by tests and fixed:** the run card only recognised completed reviews when a run had stopped
at synthesis or gaps; runs that went further (design/coding) made it forget earlier stages.

## 2026-12-23 — Live E2B sandbox verification

With `E2B_API_KEY` configured, `tests/sandbox/test_e2b_live.py` ran against real E2B.

- **First run failed the network test**: a raw `socket.create_connection(("1.1.1.1", 443))` succeeded
  even with `allow_internet_access=False`. Investigation (same result with an explicit
  `network={"deny_out": ["0.0.0.0/0"]}`): E2B's egress layer completes the TCP handshake to outside IPs
  and then drops the connection. No data flows: HTTP to raw IPs gets no response (0 bytes), TLS
  handshakes fail, UDP DNS times out, HTTPS to hostnames and name resolution fail.
- The test was too naive (it treated a completed connect as "open"). It now asserts that no data can be
  exchanged over HTTP, HTTPS, raw TCP, TLS or UDP, and that names do not resolve.
- Result: **3/3 live tests pass** — no data exchange with the internet, no secrets in the sandbox
  environment, timeouts enforced, dataset files and the scientific stack available.

## 2026-12-23 — Live Phase 6 run: coding, smoke run, code gate, full run

Verification project, run continued from gap G1 (Groq `openai/gpt-oss-120b`, E2B, network off).

- **Design v1** approved by the researcher as is.
- **Code v1** (5.5 s, 8,444 tokens): 9/9 CODE rules, smoke run passed in E2B (13.8 s). Review of the code
  found three validity problems the rules cannot catch: the 15 off-topic questions (no gold documents)
  were scored, capping coverage near 0.81; the seeds changed nothing (deterministic retrieval), so three
  identical repeats would look like independent replicates; the hybrid's latency timer excluded dense
  scoring. One of two KB citations was correctly marked unverified (quote shortened with "…").
- **Researcher requested changes** at the code gate: score answerable questions only; one bootstrap
  resample of the answerable questions per seed (same resample for both conditions); time the hybrid end
  to end; note that TF-IDF stands in for BM25.
- **Code v2** (5.4 s, 9,824 tokens): all four changes made, 9/9 rules, citation verified, smoke run
  passed (11.9 s). Approved.
- **Full run**: succeeded in 12.4 s of a 600 s limit, exit 0, 6 result rows validated against the design.

| Seed | dense_only cov@10 | rrf_hybrid cov@10 | dense_only P@10 | rrf_hybrid P@10 | dense_only ms | rrf_hybrid ms |
|---|---|---|---|---|---|---|
| 42 | 1.000 | 0.935 | 0.147 | 0.139 | 0.38 | 3.26 |
| 43 | 0.984 | 0.935 | 0.145 | 0.142 | 0.36 | 3.20 |
| 44 | 0.919 | 0.887 | 0.131 | 0.132 | 0.35 | 3.52 |

These are raw measurements from three bootstrap resamples of 62 questions; no significance is claimed
(analysis is Phase 7). In this setup the TF-IDF + RRF hybrid did not beat dense-only retrieval and was
about 9× slower. TF-IDF is not BM25, and this is not the platform's own hybrid search (Postgres full-text
search + reranker), so it says nothing about that.

**Gap for Phase 7:** the results.json contract stores per-seed averages only; per-question values are
needed for the paired test the design names.

## 2026-12-23 — Phase 7 (Results analysis)

**Built:** deterministic statistics (`app/analysis/statistics.py`, scipy added as approved in the
proposal's stack), number matching (`app/analysis/numbers.py`), the Results Analysis agent, RES-001…007,
`result_analyses` (migration `…0700_results`), the `analyse` graph node and `start_from: "analysis"`,
analyses API, and the Results tab (interval charts with a palette validated for colour-vision
deficiency in light and dark mode, statistics table, verdicts, warnings, rule trace). The results
contract gained optional `per_item` values so tests can pair items rather than a few seeds.

**Design decision:** the agent never computes; it receives the statistics and only interprets them.
Verdicts are checked against the tests (RES-002), so "supported" is impossible without a significant
result in the predicted direction.

**Live run (Groq, verification project, existing E2B results: 3 seeds, no per-item values)**
- v1: the first draft wrote "95%" (the CI level) and was repaired, so RES-001 rejected a legitimate
  label. The final text also claimed the tests "match" the design, although the design asked for a
  per-query test and only seed-level values existed.
- Fixes: the confidence level is a known statistic and may be written as a percentage; the statistics
  now warn when the design names a per-item test but only seeds are available. Two more live misses
  were fixed and tested: the model wrote "95 %" with a narrow no-break space, and the design wrote
  "per‑query" with a non-breaking hyphen (U+2011).
- v2 hit a Groq rate limit on the second repair; Gemini answered (fallback worked), but "95" still
  failed, which led to the fixes above.
- **v3: all RES errors passed on the first draft.** Latency increase significant (3.32 vs 0.364 ms,
  Holm-adjusted p = 0.0035); coverage (0.919 vs 0.968, adjusted p = 0.070) and precision (0.138 vs
  0.141, adjusted p = 0.37) not significant and reported as inconclusive because only three seed-level
  pairs exist; the per-item mismatch appears as a limitation. RES-007 warns about low power.

**Reviewing the output found** one phrase the rules cannot catch: H3's interpretation says the t-test
"matches the design", which is true of the test but not of its unit; the limitations state the
mismatch correctly.

## 2026-12-23 — Per-question re-run and code-feedback carry-over

**Re-run:** the researcher re-ran the code from the approved design so the analysis could test per
question. The fresh code (v3) wrote `per_item` values but scored the 15 off-topic questions again: the
v2 code-gate request ("answerable questions only") was lost, because code written from a design never
saw earlier code feedback. The researcher requested the change again; v4 did exactly that and passed
its smoke run; approved.

**Platform fix:** `run_coding` now passes every earlier code-gate request for the same design to the
coding agent ("Earlier requests for this design's code, which still apply"), so a fix asked for once is
not silently dropped when code is regenerated. Tested in `test_experiment_flow.py`.

**Full run + analysis v4 (62 answerable questions, paired by question, all RES rules passing):**

| Metric | dense_only | rrf_hybrid | Δ (95% CI) | Test | Holm-adjusted p |
|---|---|---|---|---|---|
| coverage@10 | 0.968 | 0.935 | −0.032 (−0.077, 0.013) | exact McNemar (2 vs 0 discordant) | 0.5 |
| precision@10 | 0.550 | 0.479 | −0.071 (−0.109, −0.033) | paired t-test (Wilcoxon p = 0.0007) | 0.0009 |
| latency (ms) | 5.52 | 9.00 | +3.48 (3.38, 3.58) | paired t-test | < 0.0001 |

In this setup the TF-IDF + RRF hybrid had significantly lower precision@10 and higher latency than
dense-only retrieval; coverage did not differ significantly (only 2 discordant questions, so that
test has little power). Caveats found by reading the code: absolute latencies are inflated because the
float16 chunk embeddings are converted on every query in both conditions (the difference is still the
hybrid's overhead); TF-IDF stands in for BM25, which v4's notes no longer mention and the analysis
therefore did not list as a limitation; precision now counts gold chunks per the design's definition
(v2 counted distinct documents), so v2 and v4 precision values are not comparable.

**UI:** the statistics card no longer doubles the full stop after the design's test text.

## 2026-12-23 — Phase 8 (Report)

**Built:** Report Generation agent, deterministic report context, references from metadata, REP-001…007,
`reports` (migration `…0800_reports`), PDF (WeasyPrint) and DOCX (python-docx) export with matplotlib
figures (all three approved in the proposal), the ◆ final review, `start_from: "report"`, reports API and
the Report tab. Exports are rendered on request instead of stored in a bucket (documented in security).
On macOS, WeasyPrint needs Homebrew's pango; `uv run` drops `DYLD_*` variables, so the app sets the
library path itself before importing WeasyPrint (`WEASYPRINT_LIB_DIR`).

**Live run (verification project, analysis v4):** v1 failed REP-002 once (an untraceable "59" in the
abstract); the repair request was too large for Groq's free tier (HTTP 413) and Gemini answered; v1
passed all REP rules with 8 references. PDF (5 pages) and DOCX exported in 1.7 s and 0.2 s.

**Reading the report found what the rules missed (all fixed, with tests):**
- Internal evidence labels ("E21–E24", "E14") from the stored gap text (written before the Phase 5 fix)
  were copied into the report. The context now strips them and REP-001 rejects them.
- The abstract gave the unadjusted p-value labelled "Holm-adjusted". A value labelled adjusted must now
  match an adjusted p-value. This exposed a real bug: scientific-notation numbers were matched with an
  absolute tolerance of 1e-15, so any two tiny p-values matched; they are now matched at the precision
  written.
- One attribution ([P8]: "benefits for queries with mixed lexical and semantic cues") went beyond that
  paper's evidence, because the agent saw only titles for papers outside the claims. Each paper now comes
  with up to four verified finding/limitation quotes, and the prompt forbids attributing from a title.
- The export footer said the text "was reviewed at a human approval gate" even for an unreviewed draft;
  it now states the actual review status.

Report v1 stays at the final review: it predates these fixes.

**Revisions at the final review (live):**
- v2 (feedback: remove internal labels, label adjusted p-values correctly, attribute only from evidence,
  mention TF-IDF): all four fixed; all REP rules passed on the first draft. Reading it found three
  statements the rules cannot check: [P8] still overstated (kept from v1), a "no significant gain"
  finding credited to [P5] that belongs to [P1], and "a single CPU core", which is not in the record.
- v3 (targeted feedback on those three): exactly related work, methodology and discussion changed; the
  other six sections are identical to v2; all REP rules pass.

**Observations:**
- Attribution errors (a sentence not entailed by its cited paper's evidence) and qualitative
  embellishments pass every REP rule; they need an evidence-entailment check (planned with Phase 9's
  inconsistency detection).
- With per-paper evidence in the prompt, report requests exceed Groq's free-tier request size (HTTP 413)
  and every report is written by the Gemini fallback.
- **v3 approved at the final review.** The run completed (`completed_through = report`), the project is
  marked completed, v1 and v2 are superseded, and the exported PDF/DOCX state the approval. Phase 8 ✅.

## 2026-12-23 — Phase 9 (Adaptive Research Controller and energy)

**Decision (researcher):** model-call energy is reported as tokens and latency only, not estimated.
EcoLogits (optional in the proposal) does not list Groq as a provider and its registration of Gemini
3.5 Flash-Lite could not be confirmed; an unregistered model returns an error rather than an estimate.
CodeCarbon (approved in the proposal) estimates local compute.

**Built:** controller findings and plan-change proposals behind the ◆ `plan_change` gate, failure
findings with where to resume, rollback, the token budget (BUDGET-001), CodeCarbon per worker job,
sandbox CPU time and peak memory measured inside E2B by a platform wrapper, the energy summary with
recommendations, the Controller panel and the Energy tab. Carried from Phase 8: REP-008 attribution
judge, and a report prompt about 40% smaller (first draft ≈ 3.4k tokens, revision ≈ 5.1k, from 5.5k/7.2k).

**Findings while building:**
- On this Mac CodeCarbon estimates CPU power from load × an assumed TDP of 85 W (no power counters
  without root), which overstates an Apple M3; the method and assumed TDP are stored with every
  measurement and shown in the dashboard.
- The test fixture's four-paper review trips CTL-QUAL-001, so the controller proposed a plan change in
  every flow test; the shared test runner now disables proposals (findings are still recorded) and
  dedicated tests exercise the gate.
- On the live verification project every controller rule passes (8 papers, 2 databases, 75% citation
  coverage, 100% full text, 80% of sub-questions addressed), so no finding is shown, which is correct.
- Energy tab on the live project: 207,936 measured tokens over 50 calls; 10 failed calls (Groq 413 ×3,
  404 ×2, invalid output ×2, rate limit ×1, Gemini 503 ×2) are surfaced as a recommendation.

## 2026-12-24 — Phase 9 live run (new project: feature scaling for k-NN)

The researcher chose a new project and allowed gates whose checks pass to be approved, stopping on
anything wrong. Question: does feature standardization improve k-NN accuracy on small tabular datasets?

- **Plan v1** (all PLAN rules) approved. **Literature:** 61 papers found, 8 verified and included, 6 of 8
  in full text, 24 verified quotes. **Controller (live):** all 10 CTL rules passed on computed values
  (largest venue 14%, 12% preprints, 2017–2026, 3 databases, 3 limitations + 1 contradiction, 100% of
  sub-questions addressed, 75% citation coverage, 75% full text): no findings, no plan change.
- **Gap:** #3 "Inconsistent conclusions about optimal scaler for k-NN" (inferred) selected as testable.
- **Design v1** passed all DES rules but used `diabetes`, a regression dataset; revised to iris, wine,
  breast_cancer, digits (v2) and approved.
- **Code:** v1 wrote one entry per dataset for the same (condition, seed) (later entries would overwrite
  earlier ones) and reused fold numbers as item ids across datasets. Platform fix: the results contract
  now rejects a repeated (condition, seed). v2 put the seed in item ids (60 non-independent units);
  CODE-004 also flagged "/fold" inside an f-string id as an absolute path (fixed: only a leading piece
  counts). v3 exhausted its repairs under the old check and rewrote the code with invalid condition
  names (blocked by CODEGATE-001). v4, with precise feedback, was correct (20 dataset×fold ids averaged
  over seeds) and approved.
- **Full run:** 8 s in E2B; sandbox CPU 1.65 s and peak memory 158 MB measured. **Analysis:**
  standardization 0.967 and min-max 0.968 vs unscaled 0.894 accuracy, paired t-test over 20 units,
  Holm-adjusted p = 0.024 for both; all RES rules passed after one repair.
- **Report:** Groq accepted every report request (prompt trimming worked; no 413). The attribution
  judge (REP-008) ran on every draft and judged all cited sentences supported. v1 failed REP-001/REP-004
  on three false positives (fixed, with tests): an interval "[0,1]" read as a numbered citation; a cited
  paper's own "significantly" read as a claim about this experiment; a clause after ";" losing the
  metric named earlier. Reading v1 also found an invented result no rule can see (a scaler-vs-scaler
  comparison that was never run), a test described as "per dataset", and Table 1 misdescribed; v2 fixed
  all of these, passed all REP rules (1 sentence only partly supported) and was approved.
- **Energy:** 12 worker jobs measured, 1,060 s, 1.12 Wh and 0.75 g CO₂e estimated (literature job 0.69
  Wh); project total 207,225 tokens over 49 calls, 8 failed (Groq 413/rate limit, Gemini 503) and
  recovered by fallback or the job retry.

**Not exercised live:** a plan-change proposal (the review was healthy). It is covered by
`test_controller_flow.py`. **Open:** invented claims without numbers or citations pass every rule; only
the human review caught one.

## 2026-12-24 — Phase 10: evaluation, and REP-009 for invented experiment claims

**Researcher's decisions:** backend on Render; the assistant creates a private GitHub repo, pushes and
applies Supabase migrations, asking before each step.

**Evaluation** (`app/evaluation/`, `docs/EVALUATION.md`): traceability 100% (A) and 96.7% (B); statistics
and report rendering reproduce exactly; re-running each approved experiment in a fresh sandbox reproduced
every quality metric exactly (A: coverage and precision 12/12; B: accuracy 9/9), latency varied up to 7.5%.
A metric first named "gate decisions by a human" was renamed "gates decided explicitly": in project B
the assistant decided gates on the researcher's instruction.

**REP-009:** the same judge call now checks uncited statements about the experiment against the record.
First attempt failed honestly: re-judging project B's first report passed the invented scaler
comparison, because the record included the analysis' own prose, which contained the same invention, and
the design's planned "per dataset" test. The record now holds computed facts only (conditions, datasets,
set-up steps without planned statistics, the complete list of tests computed, table contents). Re-judged
live: B v1 fails on exactly its 5 bad sentences, A v1 on one real overstatement; all approved reports pass.
The larger judge prompt exceeds Groq's free-tier request size, so Gemini answers it.

## 2026-12-24 — Phase 10: hardening, deployment files, security review

- **Hardening:** two-tier per-user rate limits (429 + Retry-After), per-user run/day/token limits, kill
  switch (`AGENTS_ENABLED`), security headers on the website and the API. Tested over HTTP and on Postgres.
- **Deployment files:** `backend/Dockerfile` (one image for API and worker; WeasyPrint libraries, models
  baked in, non-root) and `render.yaml` (Blueprint: web service + background worker, Singapore, all secrets
  `sync: false`); DEPLOYMENT_GUIDE §5 rewritten for Render, including copying the KB tables to Supabase.
  The image was built and smoke-tested locally (health 200, headers present, WeasyPrint loads).
- **Incident:** the local image build filled Docker Desktop's virtual disk; the development Postgres
  container could not restart ("No space left on device") and the worker stopped. The database lives on a
  volume, so nothing was lost: removing the 4.6 GB local image freed the space and the data checked intact
  (2 projects, 5 reports, 7,756 KB chunks). Docker's build cache (about 20 GB, shared with other projects
  on this Mac) was not touched.
- **Security review:** see SECURITY_DOCUMENTATION.md. pip-audit found wcmatch (fixed by upgrading E2B to
  2.68.1, live sandbox tests 3/3) and Pillow (no fix released; not reachable from ResearchOS; accepted).

## 2026-12-24 — Deployment deferred; local readiness and end-to-end verification

**Researcher's decision:** no deployment for now. The priority is a stable application that runs and is
demonstrated locally. Deployment files (Dockerfile, `render.yaml`, `deploy/oracle/`) stay, unused; the
Supabase cloud project keeps its migrations and knowledge-base data.

- **`scripts/local.sh`**: `doctor` (tools, Docker, pango, env files and keys checked by presence only),
  `start` (database → API → worker → website, waiting for each; `FRONTEND_MODE=prod` for an optimised
  build), `status`, `logs`, `stop` (each service in its own process group, so no orphaned Next.js or
  uvicorn processes remain; verified). Logs go to the git-ignored `.local/logs/`.
- **Bug: stale stage data.** After the worker reached the plan gate, the Research plan tab showed "No research
  plan yet" for up to 30 s: the overview had cached the empty plan list when the project was created, and
  the global 30-second freshness kept it. Found by the new live E2E test. `useProjectRuns` now refreshes
  the project's stage queries whenever a run's status or stage changes (unit test added).
- **Bug in the E2E suite:** the cleanup loop counted project links before the list had loaded, saw none and
  passed. 6 test projects had accumulated, and the live test then hit `MAX_ACTIVE_RUNS_PER_USER` (2). The
  helper now reads the list from the API and requires a 204 for every delete; all leftovers were removed.
- **Live E2E (opt-in, `npm run e2e:live`):** grounded KB answer; new project → Start research → plan with
  rule checks at the plan gate in about 17 s → cancel → delete. Both pass.
- UI copy that still said stages "arrive in Phases 4–6" (and similar) was rewritten.
- `docs/LOCAL_RUN_AND_DEMO.md`: setup, commands, tests, troubleshooting and a demonstration checklist.
- Verified: backend 261 passed (3 live E2B skipped), frontend 88, lint, type-check, E2E 6 + live 2, against
  the stack started by `scripts/local.sh` with the production website build.

## 2026-12-24 — Fix: literature stage failed on a PDF containing NUL bytes

Found by the researcher's first local demo run ("Does a random forest classify small tabular datasets more
accurately than logistic regression?"). A table in *Random Forests for Big Data* extracted with NUL
(0x00) and other control characters; PostgreSQL text columns reject NUL, so saving its passages raised a
`DataError` and the stage failed after its retries. The run's error then showed the whole SQL statement,
passage text and an embedding vector.

- `fulltext.strip_control_chars` removes C0 control characters (keeping tab/newline) from PDF blocks,
  abstracts, titles and, as a last guard, every passage at insert time. Re-extracting that PDF with the fix
  gave 75 passages with no control characters.
- `orchestration/errors.public_error`: database errors are shown as one short line ("Database error while
  saving results (…). Details are in the worker log."); the full traceback stays in the worker log.
- Tests: 2 new unit tests (backend 263 passed).
