-- =============================================================================
-- ResearchOS — Phase 10: evaluation
--   * executions.kind gains 'repeat': the approved code re-run with the same seeds and data in a
--     fresh sandbox to measure repeatability (compared with the full run it repeats).
-- =============================================================================

alter table public.executions drop constraint executions_kind_check;
alter table public.executions add constraint executions_kind_check
  check (kind in ('smoke', 'full', 'repeat'));
alter table public.executions add column repeats_execution_id uuid
  references public.executions (id) on delete set null;
