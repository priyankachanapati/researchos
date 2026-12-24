# Environment Variables

Never commit real values. `.env*` files are git-ignored, and only `*.env.example` templates are tracked.

## Frontend (`frontend/.env.local`, Vercel project settings)

| Variable | Exposed to browser | Required | Description |
|---|---|---|---|
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | yes (safe) | yes | Clerk publishable key |
| `CLERK_SECRET_KEY` | **no** | yes | Clerk secret key (used by `proxy.ts` on the server) |
| `NEXT_PUBLIC_CLERK_SIGN_IN_URL` | yes | yes | `/sign-in` |
| `NEXT_PUBLIC_CLERK_SIGN_UP_URL` | yes | yes | `/sign-up` |
| `NEXT_PUBLIC_CLERK_SIGN_IN_FALLBACK_REDIRECT_URL` | yes | no | `/dashboard` |
| `NEXT_PUBLIC_CLERK_SIGN_UP_FALLBACK_REDIRECT_URL` | yes | no | `/dashboard` |
| `NEXT_PUBLIC_API_URL` | yes | yes | FastAPI base URL |
| `CLERK_TELEMETRY_DISABLED` | no | no | `1` to opt out of Clerk SDK telemetry |

## Backend (`backend/.env`, backend host settings) — all server-only

| Variable | Required | Description |
|---|---|---|
| `ENVIRONMENT` | no | `development` \| `test` \| `production` (production hides `/docs`) |
| `DATABASE_URL` | yes | `postgresql+psycopg://…` Supabase connection string |
| `CLERK_ISSUER` | yes | Clerk Frontend API URL (`https://…clerk.accounts.dev`) |
| `CLERK_JWKS_URL` | no | Defaults to `$CLERK_ISSUER/.well-known/jwks.json` |
| `CLERK_AUTHORIZED_PARTIES` | recommended | Comma-separated allowed `azp` origins |
| `CORS_ORIGINS` | yes | Comma-separated frontend origins |
| `JWT_LEEWAY_SECONDS` | no | Clock-skew tolerance (default 5) |
| `KB_CACHE_DIR` | no | Sparse documentation checkouts (default `.kb-cache/repos`) |
| `MODEL_CACHE_DIR` | no | fastembed ONNX models (default `.kb-cache/models`) |
| `KB_RERANK_MODEL` | no | Cross-encoder (default `Xenova/ms-marco-MiniLM-L-6-v2`) |
| `GROQ_API_KEY` | for KB answers and agents (primary) | Groq key (`gsk_…`). |
| `GEMINI_API_KEY` | fallback | Google AI Studio key (`AIza…`). Used when Groq fails or is rate-limited; also works alone. Without either key, `/v1/kb/ask` returns evidence only (`retrieval_only`) and starting a research run returns 503 (the UI explains why). |
| `LLM_PRIMARY_MODEL` | no | Groq model, default `openai/gpt-oss-120b` (strict JSON-schema outputs) |
| `LLM_FALLBACK_MODEL` | no | Gemini model, default `gemini-3.5-flash-lite` |
| `LLM_REASONING_EFFORT` | no | `low` \| `medium` (default) \| `high`; Groq gpt-oss models only |
| `LLM_FALLBACK_THINKING` | no | Gemini thinking level: `none` \| `minimal` \| `low` (default) \| `medium` \| `high` |
| `SEMANTIC_SCHOLAR_API_KEY` | recommended | Free key; without it Semantic Scholar often answers 429 and is skipped (logged) |
| `OPENALEX_API_KEY` | optional | Free key; without it OpenAlex shares a small daily budget per IP address |
| `SCHOLARLY_CONTACT_EMAIL` | optional | Sent to OpenAlex/Crossref as a polite-pool contact only if set |
| `LIT_MAX_QUERIES` / `LIT_RESULTS_PER_QUERY` | no | Defaults 6 / 8 |
| `LIT_MAX_PAPERS` / `LIT_MIN_RELEVANCE` | no | Defaults 8 / 0.55 (cosine, bge-small) |
| `LIT_MAX_PDF_MB` / `LIT_MAX_PAGES` / `LIT_PASSAGES_PER_PAPER` | no | Defaults 25 / 40 / 6 |
| `E2B_API_KEY` | for running experiments | E2B key; generated code runs only in E2B sandboxes with outbound network disabled. Without it the coding stage stops with a clear error |
| `SANDBOX_TEMPLATE` | no | E2B template (default: the e2b-code-interpreter template with numpy, pandas, scipy, scikit-learn, matplotlib) |
| `SANDBOX_MAX_MINUTES` / `SANDBOX_SMOKE_TIMEOUT_S` | no | Full-run cap (default 10 min) and smoke-run timeout (default 180 s) |
| `MAX_CODE_ATTEMPTS` | no | Draft → check → smoke attempts before the code is offered for review (default 3) |
| `REQUIRE_CODE_APPROVAL` | no | `true` (default) keeps the ◆ code gate; `false` runs code that passed its checks automatically |
| `ENERGY_TRACKING` | no | `true` (default): CodeCarbon estimates local compute energy per worker job |
| `ENERGY_COUNTRY_ISO` | no | Grid carbon intensity for CodeCarbon (ISO 3166-1 alpha-3, default `IND`) |
| `RUN_TOKEN_BUDGET` | no | Model tokens per run before the next stage refuses to start (BUDGET-001), default 500000 |
| `MAX_PLAN_CHANGES` | no | Controller plan-change proposals per run (default 2; 0 = findings only) |
| `AGENTS_ENABLED` | no | Kill switch; `false` = no new runs (503) and the worker claims no jobs. Default `true` |
| `RATE_LIMIT_PER_MINUTE` / `EXPENSIVE_RATE_LIMIT_PER_MINUTE` | no | Per-user request limits (default 240 / 20; 0 = off) |
| `MAX_ACTIVE_RUNS_PER_USER` / `MAX_RUNS_PER_USER_PER_DAY` / `MAX_TOKENS_PER_USER_PER_DAY` | no | Per-user run and model-spend limits (default 2 / 30 / 2000000) |
| `WEASYPRINT_LIB_DIR` | no (macOS only) | Where Homebrew's pango/gobject live for PDF export; default `/opt/homebrew/lib`. Not used on Linux |
| `LLM_TIMEOUT_S` | no | Per-request timeout, default 120 |
| `LLM_MAX_OUTPUT_TOKENS` | no | Default 8192 |
| `CLERK_WEBHOOK_SIGNING_SECRET` | for user sync | Svix secret (`whsec_…`) of the Clerk webhook endpoint; the endpoint returns 503 when unset |

## Tests

| Variable | Description |
|---|---|
| `TEST_DATABASE_URL` | Admin URL of a disposable Postgres (printed by `backend/scripts/test-db.sh`) |

Later phases may add
possibly `SUPABASE_URL`/`SUPABASE_ANON_KEY` if browser Realtime is adopted. They will be documented here when introduced.

The worker (`python -m app.worker`) reads the same `backend/.env` as the API.
