-- The worker's global cost cap, atomic across workers. Before a tick that may call a
-- model, a worker reserves a worst-case amount; the reservation succeeds only if the
-- recorded spend plus every live reservation plus this one stays within the cap, decided
-- under one advisory lock so two workers cannot both take the last room. A tick settles
-- its reservation when done (its real cost is in model_usage by then). A reservation a
-- crashed worker never settled stops counting after an hour.

create table public.spend_reservations (
    id uuid primary key default gen_random_uuid(),
    usd numeric(12, 6) not null check (usd > 0),
    created_at timestamptz not null default now(),
    settled_at timestamptz
);
alter table public.spend_reservations enable row level security;
revoke all on public.spend_reservations from anon, authenticated;

create function public.somnia_reserve_spend(p_usd numeric, p_cap numeric)
returns uuid
language plpgsql
set search_path = ''
as $$
declare
    committed numeric;
    reserved uuid;
begin
    perform pg_advisory_xact_lock(hashtextextended('somnia:spend_cap', 0));
    select coalesce((select sum(cost_usd) from public.model_usage), 0)
         + coalesce((select sum(usd) from public.spend_reservations
                     where settled_at is null and created_at > now() - interval '1 hour'), 0)
    into committed;
    if committed + p_usd > p_cap then
        return null;
    end if;
    insert into public.spend_reservations (usd) values (p_usd) returning id into reserved;
    return reserved;
end
$$;
revoke all on function public.somnia_reserve_spend(numeric, numeric) from public, anon, authenticated;
