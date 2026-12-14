-- Hybrid retrieval: scope-indexable candidate scans (and why there is no full-text index).
--
-- 1. Full-text search needs no new column and no index here. A stored generated tsvector column
--    would rewrite public.memories and every index on it (HNSW included) under an ACCESS
--    EXCLUSIVE lock, and an expression GIN index on to_tsvector('english', content) was
--    measured and cannot serve retrieval: the API runs as a role subject to row-level security,
--    and the @@ operator is not leakproof, so Postgres will not use it as an index condition
--    below the policy's user_id qual (service role: 0.02 ms through the index; the same query as the
--    API role on a 20,000-memory repo: 212 ms, a scope-index scan that re-evaluates
--    to_tsvector for every row). The index would only cost writes, so it is not created.
--    See the PR for the EXPLAIN output.

-- 2. Scope filters. Retrieval reads one user's active memories for (repo, branch) plus that
--    user's global memories. The repo/branch half uses memories_active_idx
--    (user_id, repo, branch); global memories may carry any repo, so they get their own
--    partial index instead of being found by scanning every repo of the user.
create index memories_global_active_idx on public.memories (user_id)
    where scope = 'global' and superseded_by is null and archived_at is null;

-- 3. Vector index: HNSW is kept (m = 16, ef_construction = 64, pgvector's defaults, already
--    built by the core schema). IVFFlat would need representative rows at build time to train its
--    lists and a rebuild as the table grows from empty; HNSW is incremental. Retrieval and
--    similar-memory lookups scan the caller's scope exactly (see somnia.memory.candidates), so
--    HNSW now serves only the dream-time nearest-neighbour lookups (nearest_active).
