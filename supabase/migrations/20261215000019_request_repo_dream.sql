-- POST /v1/dream-runs with a repo: a manual dream of one repo. Coalesces with a pending
-- dream of the same repo, like the event triggers (somnia_enqueue_repo_dream).

create function public.somnia_request_user_dream(p_repo text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    requested uuid;
begin
    if (select auth.uid()) is null then
        raise exception 'sign-in required' using errcode = '42501';
    end if;
    if p_repo is null or char_length(btrim(p_repo)) not between 1 and 200 then
        raise exception 'invalid repo' using errcode = '22023';
    end if;
    insert into public.dream_runs (user_id, repo, trigger, status)
    values ((select auth.uid()), btrim(p_repo), 'manual', 'requested')
    on conflict (user_id, repo) where status = 'requested' and repo is not null
    do update set coalesced = public.dream_runs.coalesced + 1
    returning id into requested;
    return requested;
end
$$;
revoke all on function public.somnia_request_user_dream(text) from public, anon;
grant execute on function public.somnia_request_user_dream(text) to authenticated;
