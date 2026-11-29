"""Sample usage recorded with Somnia's own pricing, and seed timestamps spread over two weeks."""
import os, random
from datetime import datetime, timedelta, timezone
import psycopg
from somnia.memory.usage import UsageRecord

random.seed(7)
UID = "00000000-0000-0000-0000-00000000d0e5"
now = datetime.now(timezone.utc)
with psycopg.connect(os.environ["SOMNIA_SERVICE_DATABASE_URL"], autocommit=True) as c:
    c.execute("delete from model_usage")
    for d in range(14):
        for _ in range(random.randint(2, 5)):
            r = UsageRecord(provider="gemini", model="gemini-3.8-flash", operation="chat",
                            requests=random.randint(1, 4), input_tokens=random.randint(3000, 14000),
                            output_tokens=random.randint(300, 2200))
            c.execute("insert into model_usage (user_id, provider, model, operation, requests, input_tokens, output_tokens, cost_usd, created_at) values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                      (UID, r.provider, r.model, r.operation, r.requests, r.input_tokens, r.output_tokens, r.cost_usd,
                       now - timedelta(days=d, hours=random.uniform(0, 20))))
        e = UsageRecord(provider="gemini", model="gemini-embedding-001", operation="embedding",
                        requests=random.randint(6, 30), input_tokens=random.randint(4000, 28000))
        c.execute("insert into model_usage (user_id, provider, model, operation, requests, input_tokens, cost_usd, created_at) values (%s,%s,%s,%s,%s,%s,%s,%s)",
                  (UID, e.provider, e.model, e.operation, e.requests, e.input_tokens, e.cost_usd, now - timedelta(days=d, hours=1)))
    print("chat rate check:", UsageRecord(provider="gemini", model="gemini-3.8-flash", operation="chat", input_tokens=1_000_000, output_tokens=1_000_000).cost_usd)

    # Spread rows over the last two weeks: every timestamp column of a row moves by the same offset.
    def spread(table, key, offsets):
        cols = [r[0] for r in c.execute("select column_name from information_schema.columns where table_schema='public' and table_name=%s and data_type like 'timestamp%%'", (table,))]
        for rid, off in offsets:
            sets = ", ".join(f"{col} = {col} - %(o)s" for col in cols)
            c.execute(f"update public.{table} set {sets} where {key} = %(id)s", {"o": off, "id": rid})
        return cols
    sess = [r[0] for r in c.execute("select id from sessions order by started_at")]
    offs = {sid: timedelta(days=13 - i * 2, hours=random.uniform(0, 6)) for i, sid in enumerate(sess)}
    print("sessions:", spread("sessions", "id", offs.items()))
    for t in ("events", "checkpoints", "chunks", "tasks"):
        cols = [r[0] for r in c.execute("select column_name from information_schema.columns where table_schema='public' and table_name=%s", (t,))]
        if "session_id" in cols:
            rows = [(r[0], offs.get(r[1], timedelta(0))) for r in c.execute(f"select id, session_id from {t}")]
            spread(t, "id", rows)
    mem = [r[0] for r in c.execute("select id from memories order by created_at")]
    spread("memories", "id", [(m, timedelta(days=random.uniform(0, 12), hours=random.uniform(0, 8))) for m in mem])
    runs = [r[0] for r in c.execute("select id from dream_runs order by requested_at")]
    spread("dream_runs", "id", [(rid, timedelta(hours=(len(runs) - i) * 6 + random.uniform(0, 1))) for i, rid in enumerate(runs)])
    for t in ("memory_conflicts", "project_profiles", "project_profile_entries"):
        k = "id"
        rows = [r[0] for r in c.execute(f"select {k} from {t}")]
        spread(t, k, [(x, timedelta(days=random.uniform(0, 5))) for x in rows])
print("done")
