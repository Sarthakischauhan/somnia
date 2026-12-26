-- Memory lifecycle: a procedure type, pinning, and a bi-temporal validity window.
--
-- pinned memories are exempt from decay (see the retrieval/decay change that follows).
-- valid_from/valid_until bound when a memory is served; expired rows stay stored and are
-- only filtered out of retrieval, never deleted.

alter table public.memories
    drop constraint memories_type_check,
    add constraint memories_type_check
        check (type in ('fact', 'decision', 'convention', 'gotcha', 'todo', 'procedure')),
    add column pinned boolean not null default false,
    add column valid_from timestamptz not null default now(),
    add column valid_until timestamptz,
    add constraint memories_valid_window check (valid_until is null or valid_until > valid_from);

create index memories_pinned_active_idx
    on public.memories (user_id, repo)
    where pinned and superseded_by is null and archived_at is null;

-- Owners may pin/unpin and set or clear the expiry of their own memories through the API
-- (RLS policy memories_owner_touch still limits rows to user_id = auth.uid()). valid_from,
-- confidence and source_session_ids stay outside the API role's UPDATE grants.
grant update (pinned, valid_until) on public.memories to authenticated;

-- Direct memory writes (POST /v1/memories) insert as the caller. Only the columns a caller
-- supplies are insertable; ids, counters and lifecycle timestamps keep their defaults.
grant insert (user_id, type, scope, repo, branch, content, embedding, confidence, pinned,
              valid_until)
    on public.memories to authenticated;
create policy memories_owner_insert on public.memories for insert
    to authenticated with check (user_id = (select auth.uid()));
