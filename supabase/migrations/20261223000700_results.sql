-- =============================================================================
-- ResearchOS — Phase 7: results analysis
--   * result_analyses — versioned analyses of a successful full run: the deterministic
--                       statistics (descriptives, paired tests, Holm-adjusted p-values,
--                       warnings) and the Results Analysis agent's interpretation, checked
--                       by RES-001…007 (number matching, verdicts, significance claims).
-- =============================================================================

create table public.result_analyses (
  id             uuid primary key default gen_random_uuid(),
  project_id     uuid not null references public.projects (id) on delete cascade,
  owner_id       text not null references public.profiles (id) on delete cascade,
  run_id         uuid references public.workflow_runs (id) on delete set null,
  execution_id   uuid not null references public.executions (id) on delete cascade,
  experiment_id  uuid not null references public.experiments (id) on delete cascade,
  version        integer not null check (version > 0),
  statistics     jsonb not null,               -- computed by app/analysis/statistics.py
  content        jsonb not null,               -- agent draft: summary, findings, limitations, …
  rules_passed   boolean not null,
  model          text,
  created_at     timestamptz not null default now(),
  unique (project_id, version)
);
create index result_analyses_execution_idx on public.result_analyses (execution_id);

create trigger result_analyses_audit after insert or update or delete on public.result_analyses
  for each row execute function app.audit_row_change();

revoke all on public.result_analyses from anon, authenticated;
grant select on public.result_analyses to authenticated;
grant all on public.result_analyses to service_role;

alter table public.result_analyses enable row level security;
create policy result_analyses_select_own on public.result_analyses for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
