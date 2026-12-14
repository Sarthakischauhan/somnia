-- Hybrid retrieval: full-text index and scope-indexable candidate scans.
--
-- 1. Full-text search for the hybrid (vector + FTS) memory path. A stored generated tsvector
--    keeps the expression in one place (queries and the index can never drift apart) and
--    avoids re-parsing content per query. The GIN index is partial on active rows, the
--    only rows retrieval reads. Adding a stored column rewrites public.memories once.
--    Chunks get no column: retrieval only ranks the caller's undreamt chunks on one
--    branch (a small set bounded by the dream trigger), so it parses them on the fly
--    instead of rewriting the append-heavy chunks table.
alter table public.memories
    add column content_tsv tsvector
        generated always as (to_tsvector('english'::regconfig, content)) stored;
create index memories_content_tsv_idx on public.memories using gin (content_tsv)
    where superseded_by is null and archived_at is null;

-- 2. Scope filters. Retrieval reads one user's active memories for (repo, branch) plus that
--    user's global memories. The repo/branch half uses memories_active_idx
--    (user_id, repo, branch); global memories may carry any repo, so they get their own
--    partial index instead of being found by scanning every repo of the user.
create index memories_global_active_idx on public.memories (user_id)
    where scope = 'global' and superseded_by is null and archived_at is null;

-- 3. Vector index: HNSW is kept (m = 16, ef_construction = 64, pgvector's defaults, already
--    built by the core schema). IVFFlat would need representative rows at build time to
--    train its lists and a rebuild as the table grows from empty; HNSW is incremental.
--    Candidate scans are exact over the caller's scope (see somnia.memory.candidates), so
--    filtered HNSW scans can no longer return fewer rows than requested.
