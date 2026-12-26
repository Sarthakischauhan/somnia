-- Git provenance and code staleness for memories.
--
-- file_paths anchors a memory to the repo-relative files it is about, and git_commit records
-- the commit it was written or last verified against. A client-side check (somnia-agent
-- verify) reports whether those files still exist and are unchanged: verified_at records a
-- passing check, stale_at/stale_reason a failing one. Stale memories stay stored and served,
-- marked, so the agent verifies them against current code.

alter table public.memories
    add column file_paths text[] not null default '{}',
    add column git_commit text,
    add column verified_at timestamptz,
    add column stale_at timestamptz,
    add column stale_reason text;

create index memories_file_paths_gin_idx
    on public.memories using gin (file_paths)
    where superseded_by is null and archived_at is null;

-- Direct writes and edits set provenance; rewriting a memory's anchors clears its stale mark.
grant insert (file_paths, git_commit) on public.memories to authenticated;
grant update (file_paths, git_commit, stale_at, stale_reason) on public.memories
    to authenticated;

-- Staleness verdicts (POST /v1/memories/staleness) record verified_at as well.
grant update (verified_at) on public.memories to authenticated;
