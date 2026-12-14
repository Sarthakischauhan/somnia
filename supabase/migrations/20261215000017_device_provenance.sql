-- Device provenance: a device minted inside a device-token transaction records which
-- device minted it, and revoking a device revokes everything it minted, transitively.
-- The API now refuses device tokens on mint and revoke; this holds the line in the
-- database too. Devices minted before this migration have no recorded provenance.

alter table public.devices
    add column created_by_device uuid references public.devices (id) on delete set null;
create index devices_created_by_device_idx on public.devices (created_by_device)
    where created_by_device is not null;

create or replace function public.somnia_create_device(p_name text, p_token_hash text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
    created uuid;
    minted_by uuid;
begin
    if (select auth.uid()) is null then
        raise exception 'sign-in required' using errcode = '42501';
    end if;
    if char_length(btrim(p_name)) not between 1 and 80
        or char_length(p_token_hash) <> 64 then
        raise exception 'invalid device' using errcode = '22023';
    end if;
    -- Set by the API for device-token requests; only a device of the same user counts.
    select d.id into minted_by from public.devices d
    where d.user_id = (select auth.uid())
      and d.id::text = nullif(current_setting('request.jwt.claims', true), '')::json->>'device_id';
    insert into public.devices (user_id, name, token_hash, created_by_device)
    values ((select auth.uid()), btrim(p_name), p_token_hash, minted_by)
    returning id into created;
    return created;
end
$$;
revoke all on function public.somnia_create_device(text, text) from public;
grant execute on function public.somnia_create_device(text, text) to authenticated;

create function public.somnia_revoke_minted_devices()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    -- Each cascaded update fires this trigger again, so the whole subtree goes.
    update public.devices
    set revoked_at = new.revoked_at
    where created_by_device = new.id and user_id = new.user_id and revoked_at is null;
    return null;
end
$$;
revoke all on function public.somnia_revoke_minted_devices() from public;

create trigger devices_revoke_minted
    after update of revoked_at on public.devices
    for each row
    when (old.revoked_at is null and new.revoked_at is not null)
    execute function public.somnia_revoke_minted_devices();
