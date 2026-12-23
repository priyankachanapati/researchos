-- =============================================================================
-- ResearchOS — Phase 8: research reports
--   * reports — versioned report drafts for the ◆ final review: the Report agent's prose
--               (sections citing papers by key), the references rendered deterministically
--               from paper metadata, and the analysis/experiment they report on.
-- PDF and DOCX are rendered on request from the stored content (deterministic), so no
-- files are stored; see docs/SECURITY_DOCUMENTATION.md.
-- =============================================================================

create table public.reports (
  id                uuid primary key default gen_random_uuid(),
  project_id        uuid not null references public.projects (id) on delete cascade,
  owner_id          text not null references public.profiles (id) on delete cascade,
  run_id            uuid references public.workflow_runs (id) on delete set null,
  analysis_id       uuid references public.result_analyses (id) on delete set null,
  version           integer not null check (version > 0),
  status            text not null default 'pending_approval'
                      check (status in ('pending_approval', 'approved', 'superseded', 'rejected')),
  content           jsonb not null,               -- title, abstract, sections (prose with [P#] keys)
  references_list   jsonb not null default '[]'::jsonb,  -- rendered from papers, in citation order
  context           jsonb not null default '{}'::jsonb,  -- deterministic facts: tables, provenance
  rules_passed      boolean not null,
  revision_feedback text,
  model             text,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (project_id, version)
);
create trigger reports_set_updated_at before update on public.reports
  for each row execute function app.set_updated_at();
create trigger reports_audit after insert or update or delete on public.reports
  for each row execute function app.audit_row_change();

revoke all on public.reports from anon, authenticated;
grant select on public.reports to authenticated;
grant all on public.reports to service_role;

alter table public.reports enable row level security;
create policy reports_select_own on public.reports for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
