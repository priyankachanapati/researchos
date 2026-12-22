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

## Required Clerk configuration
Clerk Dashboard → Sessions → Customize session token:
```json
{ "metadata": "{{user.public_metadata}}", "email": "{{user.primary_email_address}}" }
```
To make a user an admin, set their public metadata to `{"role": "admin"}`.
Enable the Supabase integration in Clerk and add Clerk as a third-party auth provider in Supabase
(needed for browser-side Realtime under RLS from Phase 3).

## Known gaps (tracked)
- Rate limiting on the API → Phase 10.
- Code-execution sandbox, prompt-injection handling → Phases 3–6.
