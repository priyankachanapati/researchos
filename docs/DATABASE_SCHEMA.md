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
