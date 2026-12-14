-- Dashboard curation: edit, merge and retire memories and project learnings.
--
-- 1. Dashboard curation of memories: users may edit wording and type of their own memories
--    (RLS still limits rows to user_id = auth.uid()). The API re-embeds edited content.
grant update (content, embedding, type) on public.memories to authenticated;

-- Merging duplicates touches superseded_by, which the API role may not update directly.
-- The keeper and every merged row are locked in id order (two concurrent merges cannot
-- deadlock) and must still be active once the lock is granted: a row another merge or an
-- archive just took fails the predicate, so it can never be absorbed twice. Memories of
-- different scopes, repos or branches cannot be merged into each other (the merged row
-- would disappear from the context of the repo it belongs to), except into a global keeper,
-- which every repo is served. Open conflicts that involve a merged row are closed when the
-- merge settles them (both sides now one memory) and redirected to the keeper otherwise.
create function public.somnia_merge_memories(
    p_keep uuid, p_merge uuid[], p_content text, p_embedding extensions.vector
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    merged uuid[] := array(select distinct unnest(p_merge));
    members uuid[];
    locked integer;
    keeper public.memories%rowtype;
    absorbed integer;
begin
    if p_keep = any(merged) or cardinality(merged) = 0 then
        raise exception 'merge needs a keeper and at least one other memory'
            using errcode = '22023';
    end if;
    members := array_append(merged, p_keep);
    select count(*) into locked from (
        select 1 from public.memories
        where id = any(members) and user_id = (select auth.uid())
          and superseded_by is null and archived_at is null
        order by id
        for update
    ) active;
    if locked <> cardinality(members) then
        return null;
    end if;
    select * into keeper from public.memories where id = p_keep;
    if keeper.scope <> 'global' and exists (
        select 1 from public.memories m
        where m.id = any(merged)
          and (m.scope, m.repo, m.branch) is distinct from (keeper.scope, keeper.repo, keeper.branch)
    ) then
        raise exception 'memories of different scopes, repos or branches cannot be merged'
            using errcode = '22023';
    end if;
    update public.memory_conflicts
        set status = 'resolved', resolution = 'keep_both', resolved_at = now()
        where user_id = keeper.user_id and status = 'open'
          and (existing_memory_id = any(merged) or candidate_memory_id = any(merged))
          and existing_memory_id = any(members) and candidate_memory_id = any(members);
    update public.memory_conflicts set
        existing_memory_id = case when existing_memory_id = any(merged)
            then p_keep else existing_memory_id end,
        candidate_memory_id = case when candidate_memory_id = any(merged)
            then p_keep else candidate_memory_id end
        where user_id = keeper.user_id and status = 'open'
          and (existing_memory_id = any(merged) or candidate_memory_id = any(merged));
    update public.memories k set
        content = coalesce(p_content, k.content),
        embedding = coalesce(p_embedding, k.embedding),
        confidence = greatest(
            k.confidence, (select max(m.confidence) from public.memories m where m.id = any(merged))
        ),
        use_count = k.use_count + (
            select sum(m.use_count)::integer from public.memories m where m.id = any(merged)
        ),
        last_used_at = greatest(
            k.last_used_at,
            (select max(m.last_used_at) from public.memories m where m.id = any(merged))
        ),
        source_session_ids = array(
            select unnest(k.source_session_ids)
            union
            select unnest(m.source_session_ids) from public.memories m where m.id = any(merged)
        ),
        updated_at = now()
    where k.id = p_keep;
    update public.memories set superseded_by = p_keep, updated_at = now()
        where id = any(merged) and superseded_by is null and archived_at is null;
    get diagnostics absorbed = row_count;
    if absorbed <> cardinality(merged) then
        raise exception 'a merged memory changed while merging' using errcode = '40001';
    end if;
    return p_keep;
end
$$;
revoke all on function public.somnia_merge_memories(uuid, uuid[], text, extensions.vector)
    from public;
grant execute on function public.somnia_merge_memories(uuid, uuid[], text, extensions.vector)
    to authenticated;

-- 2. Project learnings (profile entries) become curatable. The profile builder rewrites a
--    memory-backed entry whenever its memory changes, so user choices that must survive a
--    rebuild are recorded explicitly: section_pinned keeps a user-chosen section over the
--    classifier's, and user_retired keeps an entry the user removed from coming back.
--    Wording of a memory-backed entry is edited on its memory, the entry's source of truth.
alter table public.project_profile_entries
    add column section_pinned boolean not null default false,
    add column user_retired boolean not null default false;

grant update (content, section, confidence, section_pinned, user_retired, retired_at,
              updated_at, source_session_ids)
    on public.project_profile_entries to authenticated;
create policy profile_entries_owner_update on public.project_profile_entries for update
    to authenticated using (user_id = (select auth.uid()))
    with check (user_id = (select auth.uid()));
