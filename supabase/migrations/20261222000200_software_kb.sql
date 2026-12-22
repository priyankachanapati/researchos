-- =============================================================================
-- ResearchOS — Phase 2: Software AI/ML knowledge base (primary RAG, "Corpus A")
--   * pgvector halfvec(384) embeddings (BAAI/bge-small-en-v1.5)
--   * Postgres full-text search (english) for keyword retrieval
--   * kb_hybrid_search(): semantic + keyword candidates fused with Reciprocal Rank Fusion
--   * rag_queries: per-user question/answer history with confidence + citations
--
-- The KB is a shared, curated corpus: every signed-in user may read it; only the
-- ingestion pipeline (service_role) writes it. Academic papers never go here —
-- they belong to the per-project literature evidence index (Phase 4).
-- =============================================================================

create schema if not exists extensions;
create extension if not exists vector with schema extensions;

-- -----------------------------------------------------------------------------
-- Sources: one row per curated documentation source, pinned to a version.
-- -----------------------------------------------------------------------------
create table public.kb_sources (
  id                uuid primary key default gen_random_uuid(),
  slug              text not null unique check (slug ~ '^[a-z0-9][a-z0-9-]{1,40}$'),
  name              text not null,
  framework         text not null,
  repo_url          text not null,
  ref               text not null,              -- tag, or branch name for untagged repos
  commit_sha        text,                       -- exact commit actually ingested
  version_label     text not null,              -- human-readable version (e.g. "2.16")
  license           text not null,
  homepage_url      text not null,
  document_count    integer not null default 0,
  chunk_count       integer not null default 0,
  last_ingested_at  timestamptz,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);

create trigger kb_sources_set_updated_at
  before update on public.kb_sources
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- Documents: one row per source file; checksum makes re-ingestion incremental.
-- -----------------------------------------------------------------------------
create table public.kb_documents (
  id           bigint generated always as identity primary key,
  source_id    uuid not null references public.kb_sources (id) on delete cascade,
  path         text not null,
  url          text not null,
  title        text not null,
  checksum     text not null,
  chunk_count  integer not null default 0,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  unique (source_id, path)
);

create trigger kb_documents_set_updated_at
  before update on public.kb_documents
  for each row execute function app.set_updated_at();

-- -----------------------------------------------------------------------------
-- Chunks: structure-aware passages with embeddings and a generated tsvector.
-- -----------------------------------------------------------------------------
create table public.kb_chunks (
  id            bigint generated always as identity primary key,
  document_id   bigint not null references public.kb_documents (id) on delete cascade,
  source_id     uuid not null references public.kb_sources (id) on delete cascade,
  chunk_index   integer not null check (chunk_index >= 0),
  heading_path  text not null default '',
  content       text not null check (length(content) > 0),
  token_estimate integer not null check (token_estimate > 0),
  has_code      boolean not null default false,
  embedding     extensions.halfvec(384) not null,
  tsv           tsvector generated always as (
                  setweight(to_tsvector('english', coalesce(heading_path, '')), 'A') ||
                  setweight(to_tsvector('english', content), 'B')
                ) stored,
  unique (document_id, chunk_index)
);

create index kb_chunks_embedding_hnsw on public.kb_chunks
  using hnsw (embedding extensions.halfvec_cosine_ops) with (m = 16, ef_construction = 64);
create index kb_chunks_tsv_gin on public.kb_chunks using gin (tsv);
create index kb_chunks_source_idx on public.kb_chunks (source_id);
create index kb_documents_source_idx on public.kb_documents (source_id);

-- -----------------------------------------------------------------------------
-- Hybrid retrieval: top-N semantic (cosine, HNSW) and top-N keyword (ts_rank_cd)
-- candidates fused with Reciprocal Rank Fusion: score = Σ 1 / (k + rank).
-- SECURITY INVOKER, so RLS on the tables still applies.
-- -----------------------------------------------------------------------------
create or replace function public.kb_hybrid_search(
  query_embedding  extensions.halfvec(384),
  query_text       text,
  match_count      integer default 30,
  candidate_count  integer default 60,
  rrf_k            integer default 60,
  source_slugs     text[] default null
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
  with filtered_sources as (
    select id from public.kb_sources
     where source_slugs is null or slug = any (source_slugs)
  ),
  semantic as (
    select c.id,
           row_number() over (order by c.embedding <=> query_embedding) as rank,
           1 - (c.embedding <=> query_embedding) as similarity
      from public.kb_chunks c
     where c.source_id in (select id from filtered_sources)
     order by c.embedding <=> query_embedding
     limit candidate_count
  ),
  keyword as (
    select c.id,
           row_number() over (order by ts_rank_cd(c.tsv, q.query, 32) desc, c.id) as rank,
           ts_rank_cd(c.tsv, q.query, 32) as score
      from public.kb_chunks c,
           websearch_to_tsquery('english', query_text) as q(query)
     where c.tsv @@ q.query
       and c.source_id in (select id from filtered_sources)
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
-- rag_queries: a user's KB questions with the evidence and scores shown to them.
-- -----------------------------------------------------------------------------
create table public.rag_queries (
  id              uuid primary key default gen_random_uuid(),
  owner_id        text not null default app.requesting_user_id()
                    references public.profiles (id) on delete cascade,
  query           text not null check (length(btrim(query)) between 3 and 1000),
  source_filter   text[],
  status          text not null check (status in ('answered', 'refused', 'retrieval_only', 'error')),
  refusal_reason  text,
  answer          jsonb,            -- {segments: [{text, citations: [...]}], ...}
  confidence      jsonb not null,   -- score + components + thresholds (documented methodology)
  passages        jsonb not null,   -- the ranked passages shown to the user
  model           text,
  usage           jsonb,            -- token counts, latency (feeds energy accounting, Phase 9)
  latency_ms      integer,
  created_at      timestamptz not null default now()
);

create index rag_queries_owner_created_idx on public.rag_queries (owner_id, created_at desc);

-- -----------------------------------------------------------------------------
-- Privileges & RLS
-- -----------------------------------------------------------------------------
revoke all on public.kb_sources, public.kb_documents, public.kb_chunks, public.rag_queries from anon;
revoke all on public.kb_sources, public.kb_documents, public.kb_chunks, public.rag_queries from authenticated;

grant select on public.kb_sources, public.kb_documents, public.kb_chunks to authenticated;
grant select on public.rag_queries to authenticated;
grant insert (query, source_filter, status, refusal_reason, answer, confidence, passages, model, usage, latency_ms)
  on public.rag_queries to authenticated;
grant all on public.kb_sources, public.kb_documents, public.kb_chunks, public.rag_queries to service_role;

revoke all on function public.kb_hybrid_search(extensions.halfvec, text, integer, integer, integer, text[]) from public, anon;
grant execute on function public.kb_hybrid_search(extensions.halfvec, text, integer, integer, integer, text[])
  to authenticated, service_role;

alter table public.kb_sources enable row level security;
alter table public.kb_documents enable row level security;
alter table public.kb_chunks enable row level security;
alter table public.rag_queries enable row level security;

create policy kb_sources_read on public.kb_sources for select to authenticated using (true);
create policy kb_documents_read on public.kb_documents for select to authenticated using (true);
create policy kb_chunks_read on public.kb_chunks for select to authenticated using (true);

create policy rag_queries_select_own on public.rag_queries
  for select to authenticated
  using (owner_id = (select app.requesting_user_id()));

create policy rag_queries_insert_own on public.rag_queries
  for insert to authenticated
  with check (owner_id = (select app.requesting_user_id()));
