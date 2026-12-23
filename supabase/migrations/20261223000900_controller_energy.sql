-- =============================================================================
-- ResearchOS — Phase 9: Adaptive Research Controller and energy reporting
--   * controller_findings  — what the controller detected after a stage (failure,
--                            inconsistency, bias, quality, drift), with evidence and a
--                            recommendation; a plan-change proposal links its approval.
--   * energy_measurements  — per worker job: local compute energy/CO2e estimated by
--                            CodeCarbon (method stored), duration measured.
--   * executions           — sandbox CPU time and peak memory, measured inside the sandbox.
-- LLM-call energy is not estimated (decision 2026-12-23): tokens and latency are measured.
-- =============================================================================

create table public.controller_findings (
  id              uuid primary key default gen_random_uuid(),
  project_id      uuid not null references public.projects (id) on delete cascade,
  owner_id        text not null references public.profiles (id) on delete cascade,
  run_id          uuid references public.workflow_runs (id) on delete set null,
  stage           public.research_stage,
  kind            text not null check (kind in ('failure', 'inconsistency', 'bias', 'quality', 'drift')),
  severity        text not null check (severity in ('info', 'warning', 'error')),
  code            text not null,                 -- CTL-… rule id
  title           text not null,
  description     text not null,
  evidence        jsonb not null default '{}'::jsonb,
  recommendation  text not null default '',
  status          text not null default 'open' check (status in ('open', 'addressed', 'dismissed')),
  approval_id     uuid references public.approvals (id) on delete set null,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index controller_findings_project_idx on public.controller_findings (project_id, created_at desc);
create trigger controller_findings_set_updated_at before update on public.controller_findings
  for each row execute function app.set_updated_at();
create trigger controller_findings_audit after insert or update or delete on public.controller_findings
  for each row execute function app.audit_row_change();

create table public.energy_measurements (
  id              uuid primary key default gen_random_uuid(),
  project_id      uuid not null references public.projects (id) on delete cascade,
  owner_id        text not null references public.profiles (id) on delete cascade,
  run_id          uuid references public.workflow_runs (id) on delete set null,
  job_id          bigint,
  scope           text not null check (scope in ('worker_job')),
  stages          text[] not null default '{}',
  duration_s      double precision not null,      -- measured
  energy_kwh      double precision,               -- estimated (CodeCarbon)
  emissions_kg    double precision,               -- estimated (CodeCarbon × grid intensity)
  method          text not null,                  -- e.g. codecarbon 3.3.3 cpu_load (TDP 85 W) + RAM
  country_iso     text,
  details         jsonb not null default '{}'::jsonb,
  created_at      timestamptz not null default now()
);
create index energy_measurements_project_idx on public.energy_measurements (project_id, created_at);

alter table public.executions
  add column cpu_seconds double precision,       -- measured in the sandbox (getrusage)
  add column peak_mem_mb double precision;

revoke all on public.controller_findings, public.energy_measurements from anon, authenticated;
grant select on public.controller_findings, public.energy_measurements to authenticated;
grant update (status) on public.controller_findings to authenticated;
grant all on public.controller_findings, public.energy_measurements to service_role;

alter table public.controller_findings enable row level security;
alter table public.energy_measurements enable row level security;
create policy controller_findings_select_own on public.controller_findings for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy controller_findings_update_own on public.controller_findings for update to authenticated
  using (owner_id = (select app.requesting_user_id()))
  with check (owner_id = (select app.requesting_user_id()));
create policy energy_measurements_select_own on public.energy_measurements for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
