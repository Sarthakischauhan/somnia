-- Extra sample state for screenshots: more devices, sessions spread across them, two weeks of model usage.
update devices set name = 'maya-mbp' where user_id = '00000000-0000-0000-0000-00000000d0e5';
insert into devices (id, user_id, name, token_hash, created_at) values
  ('00000000-0000-0000-0000-0000000de72a', '00000000-0000-0000-0000-00000000d0e5', 'studio-desktop', encode(sha256('local-demo-2'::bytea), 'hex'), now() - interval '20 days'),
  ('00000000-0000-0000-0000-0000000de73b', '00000000-0000-0000-0000-00000000d0e5', 'ci-runner-01',   encode(sha256('local-demo-3'::bytea), 'hex'), now() - interval '9 days')
on conflict do nothing;
with s as (select id, row_number() over (order by started_at) rn from sessions)
update sessions set device_id = case when s.rn % 3 = 1 then '00000000-0000-0000-0000-0000000de72a'::uuid
                                     when s.rn % 3 = 2 then device_id
                                     else '00000000-0000-0000-0000-0000000de73b'::uuid end
from s where sessions.id = s.id;
insert into model_usage (user_id, provider, model, operation, requests, input_tokens, output_tokens, cost_usd, created_at)
select '00000000-0000-0000-0000-00000000d0e5', 'openai', 'gpt-4o-mini', 'chat', r, i, o,
       round((i * 0.15 + o * 0.60) / 1e6, 8), now() - (d || ' days')::interval - (h || ' hours')::interval
from (select d, h, 2 + (random()*6)::int r, 2400 + (random()*9000)::int i, 300 + (random()*1800)::int o
      from generate_series(0, 13) d, generate_series(1, 3) h) x;
insert into model_usage (user_id, provider, model, operation, requests, input_tokens, cost_usd, created_at)
select '00000000-0000-0000-0000-00000000d0e5', 'openai', 'text-embedding-3-small', 'embedding', r, i,
       round(i * 0.02 / 1e6, 8), now() - (d || ' days')::interval - interval '2 hours'
from (select d, 8 + (random()*30)::int r, 6000 + (random()*30000)::int i from generate_series(0, 13) d) x;
