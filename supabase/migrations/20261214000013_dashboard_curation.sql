-- Dashboard curation: edit, merge and retire memories and project learnings.
--
-- 1. Dashboard curation of memories: users may edit wording and type of their own memories
--    (RLS still limits rows to user_id = auth.uid()). The API re-embeds edited content.
grant update (content, embedding, type) on public.memories to authenticated;

-- Merging duplicates touches superseded_by, which the API role may not update directly.
create function public.somnia_merge_memories(
    p_keep uuid, p_merge uuid[], p_content text, p_embedding extensions.vector
)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    keeper public.memories%rowtype;
    found_count integer;
begin
    if p_keep = any(p_merge) or cardinality(p_merge) = 0 then
        raise exception 'merge needs a keeper and at least one other memory'
            using errcode = '22023';
    end if;
    select * into keeper from public.memories
        where id = p_keep and user_id = (select auth.uid())
          and superseded_by is null and archived_at is null
        for update;
    if not found then
        return null;
    end if;
    select count(*) into found_count from public.memories
        where id = any(p_merge) and user_id = keeper.user_id
          and superseded_by is null and archived_at is null;
    if found_count <> cardinality(array(select distinct unnest(p_merge))) then
        return null;
    end if;
    update public.memories k set
        content = coalesce(p_content, k.content),
        embedding = coalesce(p_embedding, k.embedding),
        confidence = greatest(
            k.confidence, (select max(m.confidence) from public.memories m where m.id = any(p_merge))
        ),
        use_count = k.use_count + (
            select sum(m.use_count)::integer from public.memories m where m.id = any(p_merge)
        ),
        last_used_at = greatest(
            k.last_used_at,
            (select max(m.last_used_at) from public.memories m where m.id = any(p_merge))
        ),
        source_session_ids = array(
            select unnest(k.source_session_ids)
            union
            select unnest(m.source_session_ids) from public.memories m where m.id = any(p_merge)
        ),
        updated_at = now()
    where k.id = p_keep;
    update public.memories set superseded_by = p_keep, updated_at = now()
        where id = any(p_merge);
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
