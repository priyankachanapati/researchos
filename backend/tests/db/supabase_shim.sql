-- TEST-ONLY: reproduces the parts of a Supabase Postgres instance that our
-- migrations and RLS policies depend on, so they can be tested against a plain
-- Postgres container. Never apply this to a real Supabase project — Supabase
-- already provides these roles and functions.
--
-- Mirrors Supabase:
--   * roles anon / authenticated (NOLOGIN, subject to RLS) and service_role (BYPASSRLS)
--   * auth.jwt() reading the `request.jwt.claims` GUC (as PostgREST / our backend sets it)
--   * default privileges: ALL on public tables granted to the three API roles

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin noinherit;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin noinherit;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then
    create role service_role nologin noinherit bypassrls;
  end if;
end
$$;

grant anon, authenticated, service_role to current_user;

create schema if not exists auth;
grant usage on schema auth to anon, authenticated, service_role;

create or replace function auth.jwt()
returns jsonb
language sql
stable
as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim', true), ''),
    nullif(current_setting('request.jwt.claims', true), '')
  )::jsonb
$$;

grant execute on function auth.jwt() to anon, authenticated, service_role;

grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;

-- Supabase installs extensions into the `extensions` schema and lets API roles use it.
create schema if not exists extensions;
grant usage on schema extensions to anon, authenticated, service_role;
