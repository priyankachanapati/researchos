-- =============================================================================
-- ResearchOS — Phase 4: literature evidence index (Corpus B) and synthesis
--   * papers / paper_chunks      — scholarly metadata cache and full-text passages
--   * project_papers             — which papers a project found, ranked, included or excluded
--   * literature_searches        — every query sent to every scholarly database (logged)
--   * paper_analyses             — Literature-agent extraction per paper per run
--   * evidence_items             — atomic citable units: a verified quote from a paper
--   * syntheses / claims / claim_evidence — Synthesis-agent output; every claim cites evidence
--   * paper_hybrid_search()      — hybrid retrieval over ONE project's papers
--
-- Corpus B never mixes with the software KB (Corpus A, kb_* tables).
--
-- Privacy: the paper cache is shared across projects to avoid refetching, but a user can
-- only SEE a paper (and its chunks) if it is linked to one of their own projects; otherwise
-- the cache would reveal what other users are researching. All writes come from the
-- worker (service_role); users read through RLS.
-- =============================================================================

create table public.papers (
  id                uuid primary key default gen_random_uuid(),
  dedupe_key        text not null unique,          -- doi:…, arxiv:…, s2:…, openalex:…
  doi               text,
  arxiv_id          text,
  s2_id             text,
  openalex_id       text,
  title             text not null check (length(btrim(title)) > 0),
  authors           jsonb not null default '[]'::jsonb,   -- [{"name": "…"}]
  year              integer,
  venue             text,
  abstract          text,
  url               text,
  pdf_url           text,
  open_access       boolean not null default false,
  license           text,
  citation_count    integer,
  sources           text[] not null default '{}',  -- databases that returned it
  metadata_verified boolean not null default false,
  verification      jsonb not null default '{}'::jsonb, -- {method, matched_title, similarity, checked_at}
  fulltext_status   text not null default 'pending'
                      check (fulltext_status in ('pending', 'full_text', 'abstract_only', 'failed')),
  fulltext_sha256   text,
  page_count        integer,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
create unique index papers_doi_key on public.papers (lower(doi)) where doi is not null;
create unique index papers_arxiv_key on public.papers (arxiv_id) where arxiv_id is not null;
create trigger papers_set_updated_at before update on public.papers
  for each row execute function app.set_updated_at();

create table public.paper_chunks (
  id             bigint generated always as identity primary key,
  paper_id       uuid not null references public.papers (id) on delete cascade,
  chunk_index    integer not null check (chunk_index >= 0),
  section        text not null default '',
  page           integer,                      -- 1-based; null for the abstract
  content        text not null check (length(content) > 0),
  token_estimate integer not null check (token_estimate > 0),
  embedding      extensions.halfvec(384) not null,
  tsv            tsvector generated always as (
                   setweight(to_tsvector('english', coalesce(section, '')), 'A') ||
                   setweight(to_tsvector('english', content), 'B')
                 ) stored,
  unique (paper_id, chunk_index)
);
create index paper_chunks_embedding_hnsw on public.paper_chunks
  using hnsw (embedding extensions.halfvec_cosine_ops) with (m = 16, ef_construction = 64);
create index paper_chunks_tsv_gin on public.paper_chunks using gin (tsv);
create index paper_chunks_paper_idx on public.paper_chunks (paper_id);

create table public.project_papers (
  project_id       uuid not null references public.projects (id) on delete cascade,
  paper_id         uuid not null references public.papers (id) on delete cascade,
  owner_id         text not null references public.profiles (id) on delete cascade,
  run_id           uuid references public.workflow_runs (id) on delete set null,
  relevance        real not null,               -- cosine(question, title+abstract)
  rank             integer not null,
  included         boolean not null,
  inclusion_reason text not null,
  found_by         jsonb not null default '[]'::jsonb,  -- [{"source": "arxiv", "query": "…"}]
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  primary key (project_id, paper_id)
);
create index project_papers_paper_idx on public.project_papers (paper_id);
create trigger project_papers_set_updated_at before update on public.project_papers
  for each row execute function app.set_updated_at();

create table public.literature_searches (
  id           bigint generated always as identity primary key,
  project_id   uuid not null references public.projects (id) on delete cascade,
  owner_id     text not null references public.profiles (id) on delete cascade,
  run_id       uuid references public.workflow_runs (id) on delete cascade,
  source       text not null check (source in ('arxiv', 'semantic_scholar', 'openalex')),
  query        text not null,
  status       text not null check (status in ('ok', 'error', 'skipped')),
  result_count integer not null default 0,
  error        text,
  latency_ms   integer,
  created_at   timestamptz not null default now()
);
create index literature_searches_run_idx on public.literature_searches (run_id);

create table public.paper_analyses (
  id            uuid primary key default gen_random_uuid(),
  project_id    uuid not null references public.projects (id) on delete cascade,
  owner_id      text not null references public.profiles (id) on delete cascade,
  run_id        uuid not null references public.workflow_runs (id) on delete cascade,
  paper_id      uuid not null references public.papers (id) on delete cascade,
  status        text not null check (status in ('ok', 'failed')),
  methodology   text,
  findings      jsonb not null default '[]'::jsonb,     -- [{statement, quote, evidence_id, verified}]
  limitations   jsonb not null default '[]'::jsonb,     -- [{statement, quote, stated_by_authors, evidence_id, verified}]
  conclusions   text,
  relevance_note text,
  based_on      text not null default 'abstract' check (based_on in ('abstract', 'full_text')),
  model         text,
  error         text,
  created_at    timestamptz not null default now(),
  unique (run_id, paper_id)
);
create index paper_analyses_project_idx on public.paper_analyses (project_id);

create table public.evidence_items (
  id           uuid primary key default gen_random_uuid(),
  project_id   uuid not null references public.projects (id) on delete cascade,
  owner_id     text not null references public.profiles (id) on delete cascade,
  run_id       uuid references public.workflow_runs (id) on delete cascade,
  paper_id     uuid not null references public.papers (id) on delete cascade,
  analysis_id  uuid references public.paper_analyses (id) on delete cascade,
  chunk_id     bigint references public.paper_chunks (id) on delete set null,
  kind         text not null check (kind in ('finding_quote', 'limitation_quote', 'method_quote', 'passage')),
  quote        text not null check (length(quote) > 0),
  page         integer,
  char_start   integer,
  char_end     integer,
  verified     boolean not null,      -- quote found verbatim (whitespace-normalised) in the paper text
  created_at   timestamptz not null default now()
);
create index evidence_items_project_idx on public.evidence_items (project_id);
create index evidence_items_paper_idx on public.evidence_items (paper_id);

create table public.syntheses (
  id           uuid primary key default gen_random_uuid(),
  project_id   uuid not null references public.projects (id) on delete cascade,
  owner_id     text not null references public.profiles (id) on delete cascade,
  run_id       uuid references public.workflow_runs (id) on delete set null,
  version      integer not null check (version > 0),
  content      jsonb not null,        -- {overview, themes, open_questions, actions}
  rules_passed boolean not null,
  model        text,
  created_at   timestamptz not null default now(),
  unique (project_id, version)
);

create table public.claims (
  id            uuid primary key default gen_random_uuid(),
  synthesis_id  uuid not null references public.syntheses (id) on delete cascade,
  project_id    uuid not null references public.projects (id) on delete cascade,
  owner_id      text not null references public.profiles (id) on delete cascade,
  position      integer not null,
  text          text not null,
  claim_type    text not null check (claim_type in ('consensus', 'contradiction', 'common_approach', 'finding')),
  proposed_type text not null,        -- what the model proposed; differs when a rule reclassified it
  sub_question_ids text[] not null default '{}',
  unique (synthesis_id, position)
);

create table public.claim_evidence (
  claim_id     uuid not null references public.claims (id) on delete cascade,
  evidence_id  uuid not null references public.evidence_items (id) on delete cascade,
  owner_id     text not null references public.profiles (id) on delete cascade,
  stance       text not null check (stance in ('supports', 'contradicts')),
  primary key (claim_id, evidence_id)
);

create trigger syntheses_audit after insert or update or delete on public.syntheses
  for each row execute function app.audit_row_change();
create trigger project_papers_audit after insert or update or delete on public.project_papers
  for each row execute function app.audit_row_change();

-- -----------------------------------------------------------------------------
-- Hybrid retrieval over ONE project's included papers (Corpus B).
-- SECURITY INVOKER: RLS on papers/paper_chunks/project_papers still applies.
-- -----------------------------------------------------------------------------
create or replace function public.paper_hybrid_search(
  target_project   uuid,
  query_embedding  extensions.halfvec(384),
  query_text       text,
  match_count      integer default 20,
  candidate_count  integer default 60,
  rrf_k            integer default 60
)
returns table (
  chunk_id             bigint,
  semantic_rank        integer,
  keyword_rank         integer,
  semantic_similarity  real,
  keyword_score        real,
  rrf_score            double precision
)
language sql
stable
security invoker
set search_path = public, extensions
set hnsw.ef_search = 100
as $$
  with scope as (
    select paper_id from public.project_papers where project_id = target_project and included
  ),
  semantic as (
    select c.id,
           row_number() over (order by c.embedding <=> query_embedding) as rank,
           1 - (c.embedding <=> query_embedding) as similarity
      from public.paper_chunks c
     where c.paper_id in (select paper_id from scope)
     order by c.embedding <=> query_embedding
     limit candidate_count
  ),
  keyword as (
    select c.id,
           row_number() over (order by ts_rank_cd(c.tsv, q.query, 32) desc, c.id) as rank,
           ts_rank_cd(c.tsv, q.query, 32) as score
      from public.paper_chunks c,
           websearch_to_tsquery('english', query_text) as q(query)
     where c.tsv @@ q.query
       and c.paper_id in (select paper_id from scope)
     order by score desc, c.id
     limit candidate_count
  )
  select coalesce(s.id, k.id),
         s.rank::integer,
         k.rank::integer,
         s.similarity::real,
         k.score::real,
         coalesce(1.0 / (rrf_k + s.rank), 0) + coalesce(1.0 / (rrf_k + k.rank), 0)
    from semantic s
    full outer join keyword k on k.id = s.id
   order by 6 desc, 1
   limit match_count
$$;

-- -----------------------------------------------------------------------------
-- Privileges & RLS
-- -----------------------------------------------------------------------------
revoke all on public.papers, public.paper_chunks, public.project_papers, public.literature_searches,
              public.paper_analyses, public.evidence_items, public.syntheses, public.claims,
              public.claim_evidence
  from anon, authenticated;

grant select on public.papers, public.paper_chunks, public.project_papers, public.literature_searches,
                public.paper_analyses, public.evidence_items, public.syntheses, public.claims,
                public.claim_evidence
  to authenticated;

grant all on public.papers, public.paper_chunks, public.project_papers, public.literature_searches,
             public.paper_analyses, public.evidence_items, public.syntheses, public.claims,
             public.claim_evidence
  to service_role;

revoke all on function public.paper_hybrid_search(uuid, extensions.halfvec, text, integer, integer, integer)
  from public, anon;
grant execute on function public.paper_hybrid_search(uuid, extensions.halfvec, text, integer, integer, integer)
  to authenticated, service_role;

alter table public.papers enable row level security;
alter table public.paper_chunks enable row level security;
alter table public.project_papers enable row level security;
alter table public.literature_searches enable row level security;
alter table public.paper_analyses enable row level security;
alter table public.evidence_items enable row level security;
alter table public.syntheses enable row level security;
alter table public.claims enable row level security;
alter table public.claim_evidence enable row level security;

create policy project_papers_select_own on public.project_papers for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy papers_select_linked on public.papers for select to authenticated
  using (exists (select 1 from public.project_papers pp
                  where pp.paper_id = papers.id and pp.owner_id = (select app.requesting_user_id())));
create policy paper_chunks_select_linked on public.paper_chunks for select to authenticated
  using (exists (select 1 from public.project_papers pp
                  where pp.paper_id = paper_chunks.paper_id and pp.owner_id = (select app.requesting_user_id())));
create policy literature_searches_select_own on public.literature_searches for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy paper_analyses_select_own on public.paper_analyses for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy evidence_items_select_own on public.evidence_items for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy syntheses_select_own on public.syntheses for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy claims_select_own on public.claims for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
create policy claim_evidence_select_own on public.claim_evidence for select to authenticated
  using (owner_id = (select app.requesting_user_id()));
