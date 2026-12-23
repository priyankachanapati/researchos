-- =============================================================================
-- ResearchOS — Phase 5: research gap identification
--   * gap_sets       — versioned output of the Gap Identification agent (one per draft)
--   * research_gaps  — gaps with a rule-assigned type (taxonomy below), rationale,
--                      recency check and the logged targeted search ("search-bounded")
--   * gap_evidence   — supporting and counter evidence for each gap (evidence_items)
--   * literature_searches.purpose — 'review' (Phase 4) or 'gap_check' (targeted search)
--
-- Gap taxonomy (approved architecture §13), assigned by rules, never by the model:
--   author_reported       — backed by a verified quote in which the authors state the limitation
--   inferred              — the agent's inference, labelled as such
--   candidate             — recurs across >= 2 papers and the targeted search found no work addressing it
--   no_prior_work_found   — candidate + a logged targeted search in >= 2 databases found nothing addressing it
-- The system never labels a gap "novel"; the strongest label is search-bounded.
-- =============================================================================

alter table public.literature_searches
  add column purpose text not null default 'review' check (purpose in ('review', 'gap_check'));

create table public.gap_sets (
  id                uuid primary key default gen_random_uuid(),
  project_id        uuid not null references public.projects (id) on delete cascade,
  owner_id          text not null references public.profiles (id) on delete cascade,
  run_id            uuid references public.workflow_runs (id) on delete set null,
  synthesis_id      uuid references public.syntheses (id) on delete set null,
  version           integer not null check (version > 0),
  status            text not null default 'pending_selection'
                      check (status in ('pending_selection', 'selected', 'superseded', 'rejected')),
  selected_gap_id   uuid,
  revision_feedback text,
  content           jsonb not null default '{}'::jsonb,   -- {summary, actions, repairs, searched_at}
  rules_passed      boolean not null,
  model             text,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  unique (project_id, version)
);
create trigger gap_sets_set_updated_at before update on public.gap_sets
  for each row execute function app.set_updated_at();

create table public.research_gaps (
  id               uuid primary key default gen_random_uuid(),
  gap_set_id       uuid not null references public.gap_sets (id) on delete cascade,
  project_id       uuid not null references public.projects (id) on delete cascade,
  owner_id         text not null references public.profiles (id) on delete cascade,
  position         integer not null,
  title            text not null,
  description      text not null,
  rationale        text not null,
  gap_type         text not null
                     check (gap_type in ('author_reported', 'inferred', 'candidate', 'no_prior_work_found')),
  proposed_type    text not null,      -- what the model proposed; differs when the rules decided otherwise
  type_reason      text not null,      -- the rule-based explanation of gap_type
  sub_question_ids text[] not null default '{}',
  recency          jsonb not null default '{}'::jsonb,  -- {latest_supporting_year, latest_related_year, checked_on}
  novelty_search   jsonb not null default '{}'::jsonb,  -- {queries, sources_ok, sources_failed, searched_at, results:[...]}
  addressed_by     integer not null default 0,          -- search results judged to address the gap
  unique (gap_set_id, position)
);
create index research_gaps_set_idx on public.research_gaps (gap_set_id);

alter table public.gap_sets
  add constraint gap_sets_selected_gap_fk foreign key (selected_gap_id)
  references public.research_gaps (id) on delete set null;

create table public.gap_evidence (
  gap_id       uuid not null references public.research_gaps (id) on delete cascade,
  evidence_id  uuid not null references public.evidence_items (id) on delete cascade,
  owner_id     text not null references public.profiles (id) on delete cascade,
  role         text not null check (role in ('supports', 'counter')),
  primary key (gap_id, evidence_id)
);

create trigger gap_sets_audit after insert or update or delete on public.gap_sets
  for each row execute function app.audit_row_change();

revoke all on public.gap_sets, public.research_gaps, public.gap_evidence from anon, authenticated;
grant select on public.gap_sets, public.research_gaps, public.gap_evidence to authenticated;
grant all on public.gap_sets, public.research_gaps, public.gap_evidence to service_role;

alter table public.gap_sets enable row level security;
alter table public.research_gaps enable row level security;
alter table public.gap_evidence enable row level security;

create policy gap_sets_select_own on public.gap_sets for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy research_gaps_select_own on public.research_gaps for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy gap_evidence_select_own on public.gap_evidence for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
