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
| `ANTHROPIC_API_KEY` | for KB answers and agents | Claude API key. Without it, `/v1/kb/ask` returns evidence only (`retrieval_only`) and starting a research run returns 503 (the UI explains why). |
| `KB_ANSWER_MODEL` | no | Default `claude-opus-5-5` |
| `KB_ANSWER_EFFORT` | no | `low` \| `medium` (default) \| `high` |
| `AGENT_MODEL` | no | Research agents' model, default `claude-opus-5-5` |
| `AGENT_EFFORT` | no | `low` \| `medium` \| `high` (default) \| `xhigh` |
| `CLERK_WEBHOOK_SIGNING_SECRET` | for user sync | Svix secret (`whsec_…`) of the Clerk webhook endpoint; the endpoint returns 503 when unset |

## Tests

| Variable | Description |
|---|---|
| `TEST_DATABASE_URL` | Admin URL of a disposable Postgres (printed by `backend/scripts/test-db.sh`) |

Later phases will add `E2B_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY` and
possibly `SUPABASE_URL`/`SUPABASE_ANON_KEY` if browser Realtime is adopted. They will be documented here when introduced.

The worker (`python -m app.worker`) reads the same `backend/.env` as the API.
