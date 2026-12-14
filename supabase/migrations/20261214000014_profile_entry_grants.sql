-- Narrow what the API role may change on project-profile entries.
--
-- Migration 13 let authenticated update confidence and source_session_ids, which only the
-- learnings merge writes (it folds the merged entries' confidence and sessions into the
-- keeper). Curation itself edits wording, section and retirement. Those two columns are now
-- written by somnia_absorb_learnings, a security definer function limited to the caller's own
-- entries, so the API role can no longer set them directly.
revoke update (confidence, source_session_ids) on public.project_profile_entries from authenticated;

create function public.somnia_absorb_learnings(p_keep uuid, p_confidence real, p_sessions uuid[])
returns void
language sql
security definer
set search_path = ''
as $$
    update public.project_profile_entries k set
        confidence = greatest(k.confidence, p_confidence),
        source_session_ids = array(
            select unnest(k.source_session_ids) union select unnest(p_sessions)
        ),
        updated_at = now()
    where k.id = p_keep and k.user_id = (select auth.uid());
$$;
revoke all on function public.somnia_absorb_learnings(uuid, real, uuid[]) from public;
grant execute on function public.somnia_absorb_learnings(uuid, real, uuid[]) to authenticated;
