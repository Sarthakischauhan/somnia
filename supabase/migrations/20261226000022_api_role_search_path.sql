-- The API connects as `somnia_api` and switches to `authenticated` per request; `set role`
-- keeps the login role's search_path. Without `extensions` on it, pgvector operators such as
-- `<=>` do not resolve, so vector search fails with "operator does not exist".
-- Applies to new sessions: restart the API after `supabase db push`.
alter role somnia_api set search_path = public, extensions;
