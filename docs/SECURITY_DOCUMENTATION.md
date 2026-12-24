# Security Documentation

Threat model and planned controls: [ARCHITECTURE_PROPOSAL.md §15, §17](ARCHITECTURE_PROPOSAL.md).

## Implemented (Phase 0)

### Authentication
- **Frontend:** Clerk handles sign-up, sign-in and sessions. `src/proxy.ts` (Next 16's replacement for
  middleware) calls `auth.protect()` for every route except `/`, `/sign-in`, `/sign-up`.
- **Backend:** `app/core/auth.py` verifies each Clerk session JWT:
  - signature with the key selected by `kid` from Clerk's JWKS (cached 10 min; an unknown `kid` refetches, which handles key rotation)
  - algorithm pinned to RS256 (rejects `none`/HS256 algorithm-confusion)
  - `iss` equals `CLERK_ISSUER`; `exp`, `nbf`, `iat` required and checked
  - `azp`, when present, must be in `CLERK_AUTHORIZED_PARTIES`
  - `sub` must be a Clerk user id (`user_…`)
- Every failure returns a generic 401 with `WWW-Authenticate: Bearer`.

### Authorization
1. Repository queries filter by `owner_id = sub`.
2. Each request's transaction runs as Postgres role `authenticated` with the verified claims, so
   **RLS** is enforced even if layer 1 had a bug.
3. Column-level grants stop users writing `owner_id`, `current_stage`, or rewriting question versions.
4. Admin role comes only from Clerk `publicMetadata` (editable only by Clerk admins / backend API).

### Auditability
Database triggers record every insert, update and delete on projects and questions, with the
actor taken from the verified JWT. `audit_log` rejects UPDATE, DELETE and TRUNCATE for every role.

### Clerk webhook (Phase 1)
- `POST /v1/webhooks/clerk` verifies the Svix HMAC-SHA256 signature over `id.timestamp.body` with
  constant-time comparison. It accepts multiple signatures (secret rotation), rejects timestamps
  more than 5 min from now (replay protection), and caps bodies at 256 KB.
- Only verified events touch the database, through `system_transaction` (`service_role`), with the
  actor recorded as `clerk-webhook` in the audit log.
- `user.deleted` permanently deletes the user's profile, projects and questions. Audit rows are
  retained by design (append-only). They include the deleted rows' values, which matters for
  data-retention policy and is documented here deliberately.

### Secrets
- The browser only receives `NEXT_PUBLIC_*` values (Clerk publishable key, API URL).
- `DATABASE_URL`, `CLERK_SECRET_KEY` and future LLM/E2B keys are server-only and git-ignored (`.env*`).
- CORS allows only configured origins and no credentials (bearer tokens, not cookies).

### Knowledge base (Phase 2)
- The corpus is read-only for users (RLS plus grants), and only the `service_role` ingestion job writes it.
  Question history (`rag_queries`) is owner-only.
- **Prompt injection:** retrieved documentation is treated as data. `> [!AgentPrompt]` callouts
  (instructions aimed at AI assistants found in vendor docs) are stripped at ingestion. The answer
  model gets no tools, and its system prompt marks document content as non-instructions. The frontend
  never renders raw HTML from passages or answers.
- **No fabricated citations:** every citation is verified against the stored passage text. Unverified
  or uncited text is flagged in the UI and lowers the confidence score.
- Code includes during ingestion are resolved only inside the fetched checkout (no path traversal).
- `GROQ_API_KEY` and `GEMINI_API_KEY` are server-only (backend `.env`, git-ignored; never sent to the browser). LLM calls happen outside database transactions, with timeouts and
  bounded retries.

### Orchestration (Phase 3)
- **Agents never run in the API process.** The API only enqueues jobs; a separate worker executes them.
- **Approvals cannot be forged:** users have no write grants on workflow tables. A decision is accepted
  only through the API, which checks ownership, that the approval is still pending (row lock), and
  APPROVAL-001, then writes the decision and the resume job atomically.
- **Prompt injection:** the research question, description and researcher feedback are passed to the
  model in tagged blocks marked as data. The agent has no tools in Phase 3, and its output is
  constrained to a fixed schema and then checked by deterministic rules before a human sees it.
- **No fabricated literature:** the Planning agent outputs search queries only, never citations.
- LangGraph checkpoints live in a private `langgraph` schema not exposed to API roles.
- Every model call is recorded (`llm_calls`) with a prompt hash, not the prompt text.

### Literature (Phase 4)
- **SSRF-safe PDF download:** https only, credentials in URLs rejected, every hop (≤ 3 redirects) must resolve
  to public addresses only (no loopback, private, link-local, reserved), 25 MB cap enforced while streaming,
  `%PDF` signature required, 40-page parsing cap. Residual risk: DNS can change between the check and the
  connection (rebinding); acceptable for this threat model, noted for Phase 10.
- **Untrusted XML (arXiv):** parsed with the standard library, which never resolves external entities; expat
  2.10 limits entity expansion.
- **Anti-fabrication:** papers count only if their DOI resolves at Crossref/DataCite or their arXiv id at arXiv
  with a matching title; quotes count as evidence only if found verbatim in the stored text; claims are
  linked to evidence ids, never to model-written citations.
- **Prompt injection:** paper text is passed as labelled `<passage>`/`<evidence>` data blocks; agents have no
  tools.
- **Privacy:** the shared paper cache is visible to a user only through their own projects (RLS), so it cannot
  reveal other users' research topics. Only the plan's search queries are sent to scholarly APIs; no user
  data. A contact email is sent to OpenAlex/Crossref only if `SCHOLARLY_CONTACT_EMAIL` is set.
- **Copyright:** PDFs are not stored (SHA-256 only); extracted passages are kept for private analysis, and the
  UI shows short quotes with links to the publisher or arXiv.

### Gaps (Phase 5)
- Gap selection is accepted only through the API, atomically with the resume job, and only for a gap of the
  pending set (GAPSEL-001); users have no write access to gap tables.
- "Novel" is never claimed: novelty wording is blocked and removed; the strongest label is explicitly
  search-bounded (databases and date shown).
- Targeted searches send only the model-written gap queries to the scholarly APIs; search results are shown
  with "metadata not verified" (they are not used as evidence).

### Generated code (Phase 6)
- **Never on our servers:** generated code runs only in E2B microVM sandboxes, one fresh sandbox per run,
  destroyed afterwards (E2B also expires it at its timeout).
- **No network:** sandboxes are created with `allow_internet_access=False`. Verified live: no data can be
  exchanged with the internet (HTTP, HTTPS, TLS, UDP DNS and name resolution all fail). E2B's egress
  layer still completes a TCP handshake to outside IPs before dropping the connection, so a bare
  `connect()` succeeds but carries no data.
- **No secrets:** the sandbox receives only the code, dataset files and `SMOKE`; model and database keys
  never enter it.
- **Hard limits:** smoke runs 180 s, full runs ≤ `SANDBOX_MAX_MINUTES` (10 min by default).
- **Static checks first** (defence in depth): forbidden networking/process/threading/dynamic-code modules
  and calls, unknown packages and absolute paths outside the working directory block the code before it
  runs; findings are fed back to the agent.
- **Humans approve** the design and (by default) the code before the full run; failing code cannot be
  approved (CODEGATE-001).
- Live escape tests (`tests/sandbox/test_e2b_live.py`) check outbound network blocked, timeout enforced and
  no secrets in the environment; they run when `E2B_API_KEY` is set.

## Reports and exports (Phase 8)
- Exports are rendered on request from the stored report (`GET /v1/reports/{id}/export`) after an RLS
  read, returned with `Cache-Control: no-store`, and never written to disk or storage; another user gets
  404. (The proposal's private storage bucket is not needed while exports are regenerated on demand.)
- All model-written text is HTML-escaped before WeasyPrint renders it; the HTML has no scripts and no
  external resources (figures are embedded PNGs generated by matplotlib), so rendering fetches nothing.
- References are rendered from verified paper metadata only; citation keys the model invents are never
  rendered (REP-001 blocks the report).

## Controller and energy (Phase 9)
- Researchers may change only the `status` of their own findings (column grant + RLS); everything else
  is written by the worker.
- Rollback never deletes: it marks approvals superseded (audited) and starts a normal run, subject to
  the same start guards (one active run per project).
- The sandbox usage wrapper is platform code written next to the generated code; it adds no network,
  secret or file access beyond writing `_researchos_usage.json` in the working directory.
- CodeCarbon runs offline (`OfflineEmissionsTracker`, no API calls, no files written).

## Abuse and cost limits (Phase 10)
- **Rate limits per user** (sliding 60 s window, `app/core/ratelimit.py`): every authenticated request
  counts against `RATE_LIMIT_PER_MINUTE` (240); model calls, searches, starting runs, rollback and exports
  also count against `EXPENSIVE_RATE_LIMIT_PER_MINUTE` (20). Over the limit: 429 with `Retry-After`.
  Authentication runs first, so anonymous floods are rejected at 401 without touching the database.
  The window is per API process: with N instances the effective limit is N×; the deployment runs one.
- **Runs and model spend per user:** at most `MAX_ACTIVE_RUNS_PER_USER` (2) active runs,
  `MAX_RUNS_PER_USER_PER_DAY` (30) runs and `MAX_TOKENS_PER_USER_PER_DAY` (2,000,000) model tokens in 24
  hours (429 with the reason); per run, BUDGET-001 (`RUN_TOKEN_BUDGET`).
- **Kill switch:** `AGENTS_ENABLED=false` makes new runs return 503 and the worker stop claiming jobs
  (queued jobs wait); everything already stored stays readable.

## Security review (Phase 10, 2026-12-24)
- **Code scan:** no SQL built from strings (all queries through SQLAlchemy expressions or bound
  parameters); no `dangerouslySetInnerHTML`; no server-only environment variables in client code; no
  keys in tracked files; every model-written text is escaped before rendering (report HTML/PDF, KB answers).
- **Headers:** the website sends `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `X-Frame-Options:
  DENY`, a `Permissions-Policy` and a CSP limited to `frame-ancestors 'none'; object-src 'none';
  base-uri 'self'` (a full script CSP is not set because Clerk loads scripts from its own domains); the API
  sends `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- **Dependencies:** `npm audit --omit=dev`: 0 vulnerabilities. `pip-audit` on the locked backend
  dependencies: wcmatch 12.0.4 (CVE-2026-141598, glob denial of service) removed by upgrading E2B to
  2.68.1, which no longer depends on it (sandbox tests re-run live: 3/3). **Open, accepted:** Pillow
  13.0.0, CVE-2026-137940 (crash in `ImageMath` integer division on a crafted TIFF), no fixed release
  yet. ResearchOS never opens user-supplied images or uses `ImageMath`: Pillow only handles the PNGs that
  matplotlib draws from computed statistics. Re-check when a fix is released.
- **Container:** non-root user, no secrets in the image, secrets only from the host's environment.
- **Known residual risks:** PDF fetching resolves DNS before connecting (rebinding window, Phase 0 note);
  rate limits are per API process; model-judged checks (REP-008/009) can err and stay a second line
  behind the human final review.

## Required Clerk configuration
Clerk Dashboard → Sessions → Customize session token:
```json
{ "metadata": "{{user.public_metadata}}", "email": "{{user.primary_email_address}}" }
```
To make a user an admin, set their public metadata to `{"role": "admin"}`.
Enable the Supabase integration in Clerk and add Clerk as a third-party auth provider in Supabase
(needed only if browser-side Supabase Realtime is adopted; Phase 3 uses authenticated API polling).

## Known gaps (tracked)
- Rate limiting on the API → done in Phase 10 (in process; see "Abuse and cost limits").
- Prompt-injection hardening for retrieved papers → Phase 4 (done: data blocks, no tools).
- Per-user limits on runs and model spend → done in Phase 10.
