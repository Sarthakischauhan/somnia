-- POST /v1/memories may supersede an existing memory (supersedes_id). superseded_by is not
-- writable by the API role, and memory_conflicts is read-only for it, so the supersede and
-- its resolved provenance row go through one owner-checked SECURITY DEFINER function.

create function public.somnia_supersede_memory(p_old uuid, p_new uuid)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
    old_row public.memories%rowtype;
    new_row public.memories%rowtype;
begin
    if p_old = p_new then
        raise exception 'a memory cannot supersede itself' using errcode = '22023';
    end if;
    perform 1 from public.memories
        where id in (p_old, p_new) and user_id = (select auth.uid())
        order by id for update;
    select * into old_row from public.memories
        where id = p_old and user_id = (select auth.uid());
    select * into new_row from public.memories
        where id = p_new and user_id = (select auth.uid());
    if old_row.id is null or new_row.id is null then
        return false;
    end if;
    if old_row.superseded_by is not null or old_row.archived_at is not null
        or new_row.superseded_by is not null or new_row.archived_at is not null then
        return false;
    end if;
    update public.memories set superseded_by = p_new, updated_at = now() where id = p_old;
    insert into public.memory_conflicts (user_id, repo, existing_memory_id, candidate_memory_id,
        outcome, rationale, status, resolution, resolved_at)
    values (old_row.user_id, old_row.repo, p_old, p_new, 'superseded',
        'superseded by a directly written memory', 'resolved', 'keep_candidate', now());
    return true;
end
$$;
revoke all on function public.somnia_supersede_memory(uuid, uuid) from public;
grant execute on function public.somnia_supersede_memory(uuid, uuid) to authenticated;
