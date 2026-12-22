-- =============================================================================
-- ResearchOS — Phase 3: orchestration core
--   * workflow_runs / stage_executions   — one run of the agent pipeline for a project
--   * agent_events                        — append-only activity stream (provenance log)
--   * llm_calls                           — every model call, with tokens and latency (metering)
--   * research_plans                      — versioned Planning-agent output (+ human edits)
--   * approvals                           — human-in-the-loop gates and decision history
--   * rule_evaluations                    — symbolic rule results (neuro-symbolic trace)
--   * jobs                                — durable work queue for the agent worker
--   * schema `langgraph`                  — LangGraph checkpoints (private, not API-exposed)
--
-- Users READ their own rows through RLS. All writes come from the worker / API in a
-- system transaction (service_role). Approval decisions are made only through the API,
-- which records the decision and enqueues the resume job in ONE transaction — a direct
-- table update would record a decision that never resumes the workflow.
-- =============================================================================

create schema if not exists langgraph;
revoke all on schema langgraph from public;

create type public.run_status as enum
  ('queued', 'running', 'waiting_approval', 'completed', 'failed', 'cancelled');
create type public.stage_status as enum
  ('running', 'succeeded', 'failed', 'waiting_approval', 'superseded');
create type public.approval_status as enum
  ('pending', 'approved', 'rejected', 'revision_requested', 'cancelled');
create type public.approval_gate as enum
  ('plan', 'gap', 'design', 'code', 'plan_change', 'report');

-- -----------------------------------------------------------------------------
-- workflow_runs
-- -----------------------------------------------------------------------------
create table public.workflow_runs (
  id               uuid primary key default gen_random_uuid(),
  project_id       uuid not null references public.projects (id) on delete cascade,
  owner_id         text not null references public.profiles (id) on delete cascade,
  status           public.run_status not null default 'queued',
  current_stage    public.research_stage,
  completed_through public.research_stage,
  question_version integer not null,
  seed             integer not null,
  config           jsonb not null default '{}'::jsonb,
  error            text,
  started_at       timestamptz,
  finished_at      timestamptz,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);

create index workflow_runs_project_idx on public.workflow_runs (project_id, created_at desc);
-- At most one unfinished run per project.
create unique index workflow_runs_one_active
  on public.workflow_runs (project_id)
  where status in ('queued', 'running', 'waiting_approval');

create trigger workflow_runs_set_updated_at
  before update on public.workflow_runs for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- stage_executions
-- -----------------------------------------------------------------------------
create table public.stage_executions (
  id          uuid primary key default gen_random_uuid(),
  run_id      uuid not null references public.workflow_runs (id) on delete cascade,
  project_id  uuid not null references public.projects (id) on delete cascade,
  owner_id    text not null,
  stage       public.research_stage not null,
  attempt     integer not null check (attempt >= 1),
  status      public.stage_status not null default 'running',
  output_type text,
  output_id   uuid,
  error       text,
  started_at  timestamptz not null default now(),
  ended_at    timestamptz,
  unique (run_id, stage, attempt)
);

create index stage_executions_run_idx on public.stage_executions (run_id, started_at);

-- -----------------------------------------------------------------------------
-- agent_events — the activity stream / provenance log (append-only)
-- -----------------------------------------------------------------------------
create table public.agent_events (
  id          bigint generated always as identity primary key,
  run_id      uuid not null references public.workflow_runs (id) on delete cascade,
  project_id  uuid not null references public.projects (id) on delete cascade,
  owner_id    text not null,
  stage       public.research_stage,
  agent       text not null,
  type        text not null,
  message     text not null,
  payload     jsonb not null default '{}'::jsonb,
  created_at  timestamptz not null default now()
);

create index agent_events_run_idx on public.agent_events (run_id, id);
create index agent_events_project_idx on public.agent_events (project_id, id);

create trigger agent_events_no_update_delete
  before update on public.agent_events for each row execute function app.audit_log_immutable();

-- -----------------------------------------------------------------------------
-- llm_calls — metering (feeds energy accounting in Phase 9)
-- -----------------------------------------------------------------------------
create table public.llm_calls (
  id                    bigint generated always as identity primary key,
  run_id                uuid references public.workflow_runs (id) on delete cascade,
  stage_execution_id    uuid references public.stage_executions (id) on delete cascade,
  project_id            uuid references public.projects (id) on delete cascade,
  owner_id              text not null,
  agent                 text not null,
  purpose               text not null,
  provider              text not null,
  model                 text not null,
  prompt_hash           text not null,
  input_tokens          integer,
  output_tokens         integer,
  cache_read_tokens     integer,
  cache_creation_tokens integer,
  latency_ms            integer not null,
  status                text not null check (status in ('ok', 'refused', 'error')),
  request_id            text,
  error                 text,
  created_at            timestamptz not null default now()
);

create index llm_calls_run_idx on public.llm_calls (run_id, id);
create index llm_calls_owner_idx on public.llm_calls (owner_id, created_at desc);

-- -----------------------------------------------------------------------------
-- research_plans — versioned; a human edit is a new version authored by the user
-- -----------------------------------------------------------------------------
create table public.research_plans (
  id            uuid primary key default gen_random_uuid(),
  project_id    uuid not null references public.projects (id) on delete cascade,
  run_id        uuid references public.workflow_runs (id) on delete set null,
  version       integer not null check (version >= 1),
  content       jsonb not null,
  status        text not null default 'draft'
                  check (status in ('draft', 'pending_approval', 'approved', 'rejected', 'superseded')),
  author_type   public.actor_type not null,
  author_id     text not null,
  based_on      uuid references public.research_plans (id),
  revision_feedback text,
  rules_passed  boolean not null default false,
  created_at    timestamptz not null default now(),
  unique (project_id, version)
);

create index research_plans_project_idx on public.research_plans (project_id, version desc);

-- -----------------------------------------------------------------------------
-- approvals — HITL gates
-- -----------------------------------------------------------------------------
create table public.approvals (
  id              uuid primary key default gen_random_uuid(),
  project_id      uuid not null references public.projects (id) on delete cascade,
  run_id          uuid not null references public.workflow_runs (id) on delete cascade,
  owner_id        text not null,
  gate            public.approval_gate not null,
  target_type     text not null,
  target_id       uuid not null,
  target_version  integer not null,
  status          public.approval_status not null default 'pending',
  summary         jsonb not null default '{}'::jsonb,
  feedback        text check (feedback is null or length(feedback) <= 4000),
  decided_by      text,
  decided_at      timestamptz,
  created_at      timestamptz not null default now(),
  unique (run_id, gate, target_id)
);

create index approvals_owner_pending_idx on public.approvals (owner_id, created_at desc) where status = 'pending';
create index approvals_project_idx on public.approvals (project_id, created_at desc);

-- -----------------------------------------------------------------------------
-- rule_evaluations — symbolic checks over neural outputs
-- -----------------------------------------------------------------------------
create table public.rule_evaluations (
  id                  bigint generated always as identity primary key,
  run_id              uuid references public.workflow_runs (id) on delete cascade,
  stage_execution_id  uuid references public.stage_executions (id) on delete cascade,
  project_id          uuid not null references public.projects (id) on delete cascade,
  owner_id            text not null,
  rule_id             text not null,
  rule_version        integer not null,
  target_type         text not null,
  target_id           uuid not null,
  passed              boolean not null,
  severity            text not null check (severity in ('error', 'warning', 'info')),
  explanation         text not null,
  details             jsonb not null default '{}'::jsonb,
  created_at          timestamptz not null default now()
);

create index rule_evaluations_target_idx on public.rule_evaluations (target_type, target_id);

-- -----------------------------------------------------------------------------
-- jobs — durable queue (claimed with FOR UPDATE SKIP LOCKED by the worker)
-- -----------------------------------------------------------------------------
create table public.jobs (
  id            bigint generated always as identity primary key,
  kind          text not null,
  run_id        uuid references public.workflow_runs (id) on delete cascade,
  payload       jsonb not null default '{}'::jsonb,
  status        text not null default 'queued' check (status in ('queued', 'running', 'succeeded', 'failed')),
  attempts      integer not null default 0,
  max_attempts  integer not null default 3,
  run_after     timestamptz not null default now(),
  locked_by     text,
  locked_until  timestamptz,
  last_error    text,
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

create index jobs_ready_idx on public.jobs (run_after, id) where status = 'queued';
create index jobs_running_idx on public.jobs (locked_until) where status = 'running';

create trigger jobs_set_updated_at
  before update on public.jobs for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- Audit (who changed runs, plans and approvals — including the worker as 'agent')
-- -----------------------------------------------------------------------------
create trigger workflow_runs_audit after insert or update or delete on public.workflow_runs
  for each row execute function app.audit_row_change();
create trigger research_plans_audit after insert or update or delete on public.research_plans
  for each row execute function app.audit_row_change();
create trigger approvals_audit after insert or update or delete on public.approvals
  for each row execute function app.audit_row_change();

-- -----------------------------------------------------------------------------
-- Privileges & RLS
-- -----------------------------------------------------------------------------
revoke all on public.workflow_runs, public.stage_executions, public.agent_events, public.llm_calls,
              public.research_plans, public.approvals, public.rule_evaluations, public.jobs
  from anon, authenticated;

grant select on public.workflow_runs, public.stage_executions, public.agent_events, public.llm_calls,
                public.research_plans, public.approvals, public.rule_evaluations
  to authenticated;

grant all on public.workflow_runs, public.stage_executions, public.agent_events, public.llm_calls,
             public.research_plans, public.approvals, public.rule_evaluations, public.jobs
  to service_role;

alter table public.workflow_runs enable row level security;
alter table public.stage_executions enable row level security;
alter table public.agent_events enable row level security;
alter table public.llm_calls enable row level security;
alter table public.research_plans enable row level security;
alter table public.approvals enable row level security;
alter table public.rule_evaluations enable row level security;
alter table public.jobs enable row level security;  -- no policies: invisible to API roles

create policy workflow_runs_select_own on public.workflow_runs for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy stage_executions_select_own on public.stage_executions for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy agent_events_select_own on public.agent_events for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy llm_calls_select_own on public.llm_calls for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy rule_evaluations_select_own on public.rule_evaluations for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy research_plans_select_own on public.research_plans for select to authenticated
  using (exists (select 1 from public.projects p
                  where p.id = research_plans.project_id and p.owner_id = (select app.requesting_user_id())));
create policy approvals_select_own on public.approvals for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
