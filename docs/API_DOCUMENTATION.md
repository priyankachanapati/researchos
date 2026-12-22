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
