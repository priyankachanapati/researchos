-- =============================================================================
-- ResearchOS — Phase 6: experiment design, generated code, sandboxed execution
--   * experiments      — versioned designs for a selected gap (◆ design approval)
--   * experiment_code  — versioned code drafts: files, KB citations, static checks,
--                        repair attempts (◆ code approval)
--   * executions       — every sandbox run (smoke and full): status, exit code, output
--                        tails, results.json, duration, sandbox id
-- Code never runs on the application servers: only in an isolated E2B sandbox with
-- outbound network disabled (see docs/SECURITY_DOCUMENTATION.md).
-- =============================================================================

create table public.experiments (
  id                uuid primary key default gen_random_uuid(),
  project_id        uuid not null references public.projects (id) on delete cascade,
  owner_id          text not null references public.profiles (id) on delete cascade,
  run_id            uuid references public.workflow_runs (id) on delete set null,
  gap_id            uuid references public.research_gaps (id) on delete set null,
  version           integer not null check (version > 0),
  status            text not null default 'pending_approval'
                      check (status in ('pending_approval', 'approved', 'superseded', 'rejected')),
  content           jsonb not null,
  rules_passed      boolean not null,
  revision_feedback text,
  model             text,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (project_id, version)
);
create trigger experiments_set_updated_at before update on public.experiments
  for each row execute function app.set_updated_at();

create table public.experiment_code (
  id                uuid primary key default gen_random_uuid(),
  experiment_id     uuid not null references public.experiments (id) on delete cascade,
  project_id        uuid not null references public.projects (id) on delete cascade,
  owner_id          text not null references public.profiles (id) on delete cascade,
  run_id            uuid references public.workflow_runs (id) on delete set null,
  version           integer not null check (version > 0),
  status            text not null default 'pending_approval'
                      check (status in ('pending_approval', 'approved', 'superseded', 'rejected')),
  files             jsonb not null,               -- [{path, content}]
  entrypoint        text not null,
  notes             text not null default '',
  kb_citations      jsonb not null default '[]'::jsonb,  -- [{used_for, quote, verified, source, url, ...}]
  static_checks     jsonb not null default '[]'::jsonb,  -- rule-style findings of the last attempt
  attempts          jsonb not null default '[]'::jsonb,  -- repair history: [{attempt, problems}]
  ready             boolean not null,            -- static checks passed and the smoke run succeeded
  revision_feedback text,
  model             text,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (experiment_id, version)
);
create trigger experiment_code_set_updated_at before update on public.experiment_code
  for each row execute function app.set_updated_at();

create table public.executions (
  id            uuid primary key default gen_random_uuid(),
  code_id       uuid not null references public.experiment_code (id) on delete cascade,
  project_id    uuid not null references public.projects (id) on delete cascade,
  owner_id      text not null references public.profiles (id) on delete cascade,
  run_id        uuid references public.workflow_runs (id) on delete set null,
  kind          text not null check (kind in ('smoke', 'full')),
  attempt       integer not null default 1,
  status        text not null check (status in ('succeeded', 'failed', 'timeout', 'invalid_results', 'error')),
  exit_code     integer,
  stdout_tail   text not null default '',
  stderr_tail   text not null default '',
  results       jsonb,                          -- validated results.json
  problems      jsonb not null default '[]'::jsonb,
  sandbox_id    text,
  provider      text not null,                  -- e2b | fake (tests)
  duration_ms   integer,
  timeout_s     integer not null,
  created_at    timestamptz not null default now()
);
create index executions_code_idx on public.executions (code_id);

create trigger experiments_audit after insert or update or delete on public.experiments
  for each row execute function app.audit_row_change();
create trigger experiment_code_audit after insert or update or delete on public.experiment_code
  for each row execute function app.audit_row_change();

revoke all on public.experiments, public.experiment_code, public.executions from anon, authenticated;
grant select on public.experiments, public.experiment_code, public.executions to authenticated;
grant all on public.experiments, public.experiment_code, public.executions to service_role;

alter table public.experiments enable row level security;
alter table public.experiment_code enable row level security;
alter table public.executions enable row level security;

create policy experiments_select_own on public.experiments for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy experiment_code_select_own on public.experiment_code for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy executions_select_own on public.executions for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
