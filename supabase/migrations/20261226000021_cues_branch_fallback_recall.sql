-- Retrieval cues, negative applicability rules, and failure-gated repair procedures.
--
-- cues hold short trigger phrases describing when a memory should be retrieved; they are
-- folded into both full-text search and embedding text. avoid_when holds negative
-- applicability rules describing when a memory/procedure must not be applied.
-- on_failure_only marks repair procedures that are excluded from default proactive recall
-- and served only through the test-failure fallback endpoint.

alter table public.memories
    add column cues text[] not null default '{}',
    add column avoid_when text[] not null default '{}',
    add column on_failure_only boolean not null default false;

create index memories_failure_repair_active_idx
    on public.memories (user_id, repo)
    where (on_failure_only or type = 'procedure')
      and superseded_by is null and archived_at is null;

grant insert (cues, avoid_when, on_failure_only) on public.memories to authenticated;
grant update (cues, avoid_when, on_failure_only) on public.memories to authenticated;
