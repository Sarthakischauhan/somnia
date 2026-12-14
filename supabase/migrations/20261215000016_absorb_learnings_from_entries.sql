-- Close the gap migration 14 left: somnia_absorb_learnings took the confidence and the source
-- sessions as arguments, so the API role could still set its own entry's confidence and
-- source_session_ids through it (the column revoke only covered direct updates).
--
-- The function now takes the merged entries instead and reads both values from them: only
-- the caller's own entries in the keeper's profile that the merge has already retired
-- (user_retired) count, never the keeper itself. Nothing the caller passes becomes a value.
drop function public.somnia_absorb_learnings(uuid, real, uuid[]);

create function public.somnia_absorb_learnings(p_keep uuid, p_merged uuid[])
returns void
language sql
security definer
set search_path = ''
as $$
    with merged as (
        select m.confidence, m.source_session_ids
        from public.project_profile_entries m
        join public.project_profile_entries k on k.profile_id = m.profile_id
        where k.id = p_keep and k.user_id = (select auth.uid())
          and m.id = any(p_merged) and m.id <> p_keep
          and m.user_id = (select auth.uid()) and m.user_retired and m.retired_at is not null
    )
    update public.project_profile_entries k set
        confidence = greatest(k.confidence, (select max(confidence) from merged)),
        source_session_ids = array(
            select unnest(k.source_session_ids)
            union select unnest(source_session_ids) from merged
        ),
        updated_at = now()
    where k.id = p_keep and k.user_id = (select auth.uid()) and exists (select 1 from merged);
$$;
revoke all on function public.somnia_absorb_learnings(uuid, uuid[]) from public;
grant execute on function public.somnia_absorb_learnings(uuid, uuid[]) to authenticated;
