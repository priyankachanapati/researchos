-- =============================================================================
-- ResearchOS — Phase 0: foundations
--   * helper schema `app` (not exposed through the Supabase Data API)
--   * identity: profiles (id = Clerk user id)
--   * research projects + research questions
--   * append-only audit log, written by triggers (cannot be bypassed by the API)
--   * Row Level Security keyed on the Clerk user id in the JWT `sub` claim
--
-- Identity model
--   Clerk issues the session JWT. Supabase's Clerk third-party-auth integration
--   exposes it to Postgres as auth.jwt(); the FastAPI backend sets the same
--   `request.jwt.claims` setting and switches to the `authenticated` role for
--   every user-scoped transaction, so RLS protects both paths.
--   Application role (researcher | admin) comes from the Clerk custom session
--   claim `metadata.role` (Clerk publicMetadata) — never from user-editable data.
-- =============================================================================

create schema if not exists app;
revoke all on schema app from public;
grant usage on schema app to authenticated, service_role;

-- -----------------------------------------------------------------------------
-- Helper functions
-- -----------------------------------------------------------------------------

-- Clerk user id of the caller, or NULL for unauthenticated / system contexts.
create or replace function app.requesting_user_id()
returns text
language sql
stable
set search_path = ''
as $$
  select nullif(auth.jwt() ->> 'sub', '')
$$;

-- True when the caller's Clerk publicMetadata.role is 'admin'.
create or replace function app.is_admin()
returns boolean
language sql
stable
set search_path = ''
as $$
  select coalesce(auth.jwt() -> 'metadata' ->> 'role', '') = 'admin'
$$;

revoke all on function app.requesting_user_id() from public;
revoke all on function app.is_admin() from public;
grant execute on function app.requesting_user_id() to authenticated, service_role;
grant execute on function app.is_admin() to authenticated, service_role;

create or replace function app.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- -----------------------------------------------------------------------------
-- Enumerations
-- -----------------------------------------------------------------------------

create type public.project_status as enum ('draft', 'active', 'paused', 'completed', 'archived');

-- The eight agent stages from the approved architecture, in pipeline order.
create type public.research_stage as enum (
  'planning',
  'literature',
  'synthesis',
  'gaps',
  'experiment_design',
  'coding',
  'results',
  'report'
);

create type public.actor_type as enum ('user', 'agent', 'system');

-- -----------------------------------------------------------------------------
-- profiles
-- -----------------------------------------------------------------------------

create table public.profiles (
  id            text primary key check (id ~ '^user_[A-Za-z0-9]+$'),
  email         text check (email is null or length(email) <= 320),
  display_name  text check (display_name is null or length(display_name) between 1 and 120),
  avatar_url    text check (avatar_url is null or length(avatar_url) <= 2048),
  preferences   jsonb not null default '{}'::jsonb check (jsonb_typeof(preferences) = 'object'),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()
);

comment on table public.profiles is 'One row per Clerk user. id is the Clerk user id (JWT sub).';

create trigger profiles_set_updated_at
  before update on public.profiles
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- projects
-- -----------------------------------------------------------------------------

create table public.projects (
  id             uuid primary key default gen_random_uuid(),
  owner_id       text not null default app.requesting_user_id()
                   references public.profiles (id) on delete cascade,
  title          text not null check (length(btrim(title)) between 3 and 200),
  description    text check (description is null or length(description) <= 5000),
  domain         text not null default 'ai_ml' check (domain in ('ai_ml', 'general')),
  status         public.project_status not null default 'draft',
  current_stage  public.research_stage,
  budget         jsonb not null default '{}'::jsonb check (jsonb_typeof(budget) = 'object'),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

comment on column public.projects.domain is
  'ai_ml = full pipeline incl. experiment execution; general = literature-only workflow.';

create index projects_owner_created_idx on public.projects (owner_id, created_at desc);

create trigger projects_set_updated_at
  before update on public.projects
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- research_questions (versioned: a revision inserts a new row)
-- -----------------------------------------------------------------------------

create table public.research_questions (
  id          uuid primary key default gen_random_uuid(),
  project_id  uuid not null references public.projects (id) on delete cascade,
  version     integer not null check (version >= 1),
  text        text not null check (length(btrim(text)) between 10 and 2000),
  created_by  text not null default app.requesting_user_id(),
  created_at  timestamptz not null default now(),
  unique (project_id, version)
);

create index research_questions_project_idx on public.research_questions (project_id, version desc);

-- -----------------------------------------------------------------------------
-- audit_log (append-only)
-- -----------------------------------------------------------------------------

create table public.audit_log (
  id           bigint generated always as identity primary key,
  occurred_at  timestamptz not null default now(),
  actor_type   public.actor_type not null,
  actor_id     text not null,
  action       text not null check (action in ('insert', 'update', 'delete')),
  entity_type  text not null,
  entity_id    uuid,
  project_id   uuid,
  owner_id     text,
  diff         jsonb not null default '{}'::jsonb
);

create index audit_log_owner_idx on public.audit_log (owner_id, occurred_at desc);
create index audit_log_project_idx on public.audit_log (project_id, occurred_at desc);

-- Writes one audit row per change. SECURITY DEFINER so the row is written even
-- though API roles have no INSERT privilege on audit_log; actor identity is
-- taken from the verified JWT, never from client input. Background workers set
-- `app.actor_type` / `app.actor_id` (e.g. agent / 'planning-agent').
create or replace function app.audit_row_change()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_user        text := app.requesting_user_id();
  v_actor_type  text := nullif(current_setting('app.actor_type', true), '');
  v_actor_id    text := nullif(current_setting('app.actor_id', true), '');
  v_row_new     jsonb := case when tg_op = 'DELETE' then null else to_jsonb(new) end;
  v_row_old     jsonb := case when tg_op = 'INSERT' then null else to_jsonb(old) end;
  v_row         jsonb := coalesce(v_row_new, v_row_old);
  v_project     uuid;
  v_owner       text;
  v_diff        jsonb;
begin
  if tg_table_name = 'projects' then
    v_project := (v_row ->> 'id')::uuid;
    v_owner   := v_row ->> 'owner_id';
  else
    v_project := (v_row ->> 'project_id')::uuid;
    select p.owner_id into v_owner from public.projects p where p.id = v_project;
  end if;

  if tg_op = 'UPDATE' then
    -- record only the columns that changed
    select coalesce(jsonb_object_agg(n.key, jsonb_build_object('old', v_row_old -> n.key, 'new', n.value)), '{}'::jsonb)
      into v_diff
      from jsonb_each(v_row_new) n
     where n.value is distinct from v_row_old -> n.key
       and n.key <> 'updated_at';
    if v_diff = '{}'::jsonb then
      return null;  -- no-op update, nothing to audit
    end if;
  else
    v_diff := jsonb_build_object(case when tg_op = 'INSERT' then 'new' else 'old' end, v_row);
  end if;

  insert into public.audit_log (actor_type, actor_id, action, entity_type, entity_id, project_id, owner_id, diff)
  values (
    coalesce(v_actor_type, case when v_user is null then 'system' else 'user' end)::public.actor_type,
    coalesce(v_actor_id, v_user, 'system'),
    lower(tg_op),
    tg_table_name,
    (v_row ->> 'id')::uuid,
    v_project,
    v_owner,
    v_diff
  );
  return null;
end;
$$;

revoke all on function app.audit_row_change() from public;

create trigger projects_audit
  after insert or update or delete on public.projects
  for each row execute function app.audit_row_change();

create trigger research_questions_audit
  after insert or update or delete on public.research_questions
  for each row execute function app.audit_row_change();

-- Append-only enforcement that also applies to privileged roles.
create or replace function app.audit_log_immutable()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  raise exception 'audit_log is append-only (% rejected)', tg_op
    using errcode = 'insufficient_privilege';
end;
$$;

create trigger audit_log_no_update_delete
  before update or delete on public.audit_log
  for each row execute function app.audit_log_immutable();

create trigger audit_log_no_truncate
  before truncate on public.audit_log
  for each statement execute function app.audit_log_immutable();

-- -----------------------------------------------------------------------------
-- Privileges — Supabase grants ALL on public tables to anon/authenticated by
-- default and relies on RLS. We additionally remove anon access entirely and
-- restrict authenticated to the columns it may write.
-- -----------------------------------------------------------------------------

revoke all on public.profiles, public.projects, public.research_questions, public.audit_log from anon;
revoke all on public.profiles, public.projects, public.research_questions, public.audit_log from authenticated;

grant select on public.profiles to authenticated;
grant insert (id, email, display_name, avatar_url) on public.profiles to authenticated;
grant update (email, display_name, avatar_url, preferences) on public.profiles to authenticated;

grant select, delete on public.projects to authenticated;
grant insert (title, description, domain, status, budget) on public.projects to authenticated;
grant update (title, description, status, budget) on public.projects to authenticated;

grant select on public.research_questions to authenticated;
grant insert (project_id, version, text) on public.research_questions to authenticated;

grant select on public.audit_log to authenticated;

grant all on public.profiles, public.projects, public.research_questions to service_role;
grant select, insert on public.audit_log to service_role;

-- -----------------------------------------------------------------------------
-- Row Level Security
-- -----------------------------------------------------------------------------

alter table public.profiles enable row level security;
alter table public.projects enable row level security;
alter table public.research_questions enable row level security;
alter table public.audit_log enable row level security;

-- profiles: a user sees and edits only their own profile
create policy profiles_select_own on public.profiles
  for select to authenticated
  using (id = (select app.requesting_user_id()));

create policy profiles_insert_own on public.profiles
  for insert to authenticated
  with check (id = (select app.requesting_user_id()));

create policy profiles_update_own on public.profiles
  for update to authenticated
  using (id = (select app.requesting_user_id()))
  with check (id = (select app.requesting_user_id()));

-- projects: owner-only
create policy projects_select_own on public.projects
  for select to authenticated
  using (owner_id = (select app.requesting_user_id()));

create policy projects_insert_own on public.projects
  for insert to authenticated
  with check (owner_id = (select app.requesting_user_id()));

create policy projects_update_own on public.projects
  for update to authenticated
  using (owner_id = (select app.requesting_user_id()))
  with check (owner_id = (select app.requesting_user_id()));

create policy projects_delete_own on public.projects
  for delete to authenticated
  using (owner_id = (select app.requesting_user_id()));

-- research_questions: access follows the parent project
create policy research_questions_select_own on public.research_questions
  for select to authenticated
  using (exists (
    select 1 from public.projects p
     where p.id = research_questions.project_id
       and p.owner_id = (select app.requesting_user_id())
  ));

create policy research_questions_insert_own on public.research_questions
  for insert to authenticated
  with check (exists (
    select 1 from public.projects p
     where p.id = research_questions.project_id
       and p.owner_id = (select app.requesting_user_id())
  ));

-- audit_log: users read the audit trail of their own data; nobody writes directly
create policy audit_log_select_own on public.audit_log
  for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
