"""Make the seeded timeline coherent (sessions take time, dreams follow the sessions they
consolidate, memories date from their dream), then export the hypnogram data as JSON."""
import json, os, random, sys
from datetime import timedelta
import psycopg
from psycopg.rows import dict_row

random.seed(11)
OUT = sys.argv[1]
with psycopg.connect(os.environ["SOMNIA_SERVICE_DATABASE_URL"], autocommit=True, row_factory=dict_row) as c:
    sessions = c.execute("select s.id, s.repo, s.branch, s.started_at, d.name device from sessions s join devices d on d.id = s.device_id order by s.started_at").fetchall()
    runs = c.execute("select id, sessions_processed, status, requested_at, started_at, finished_at from dream_runs order by requested_at").fetchall()
    worked = [r for r in runs if r["sessions_processed"] > 0]
    idle = [r for r in runs if r["sessions_processed"] == 0]
    dream_at = {}
    for s, r in zip(sessions, worked):
        dur = timedelta(minutes=random.randint(35, 140))
        start, end = s["started_at"], s["started_at"] + dur
        c.execute("update sessions set ended_at = %s, last_event_at = %s where id = %s", (end, end, s["id"]))
        evs = [e["id"] for e in c.execute("select id from events where session_id = %s order by created_at", (s["id"],))]
        for i, eid in enumerate(evs):
            c.execute("update events set created_at = %s where id = %s", (start + dur * (i + 1) / (len(evs) + 1), eid))
        req = end + timedelta(minutes=random.randint(35, 70))
        ms = (r["finished_at"] - r["started_at"]) if r["finished_at"] and r["started_at"] else timedelta(milliseconds=12)
        c.execute("update dream_runs set requested_at=%s, available_at=%s, started_at=%s, finished_at=%s, logical_now=%s where id=%s",
                  (req, req, req + timedelta(seconds=40), req + timedelta(seconds=40) + ms, req, r["id"]))
        dream_at[s["id"]] = req + timedelta(seconds=41)
        c.execute("update checkpoints set created_at = %s where session_id = %s", (dream_at[s["id"]], s["id"]))
    for r in idle:  # nightly decay passes and pending requests sit between work
        t = sessions[-1]["started_at"] - timedelta(days=random.uniform(0, 12), hours=random.uniform(0, 4))
        fin = t + timedelta(seconds=40, milliseconds=20) if r["status"] == "succeeded" else None
        c.execute("update dream_runs set requested_at=%s, available_at=%s, started_at=%s, finished_at=%s where id=%s",
                  (t, t, (t + timedelta(seconds=40)) if fin else None, fin, r["id"]))
    for m in c.execute("select id, source_session_ids from memories").fetchall():
        src = [x for x in (m["source_session_ids"] or []) if x in dream_at]
        if src:
            first, last = min(dream_at[x] for x in src), max(dream_at[x] for x in src)
            c.execute("update memories set created_at=%s, updated_at=%s where id=%s", (first, last, m["id"]))

    sessions = c.execute("""select s.id, s.repo, s.branch, d.name device, s.started_at, s.ended_at,
        (select e.payload->>'content' from events e where e.session_id = s.id order by e.created_at limit 1) title
        from sessions s join devices d on d.id = s.device_id order by s.started_at""").fetchall()
    dreams = c.execute("""select requested_at, status, trigger, sessions_processed, memories_added, memories_merged,
        memories_superseded, memories_decayed, conflicts_flagged from dream_runs where status = 'succeeded' order by requested_at""").fetchall()
    mems = c.execute("""select content, type, confidence, created_at, source_session_ids[1] sid, superseded_by is not null superseded
        from memories where archived_at is null order by created_at""").fetchall()
    def iso(t): return t.isoformat() if t else None
    data = {
        "sessions": [{"id": str(s["id"]), "repo": s["repo"], "branch": s["branch"], "device": s["device"],
                      "start": iso(s["started_at"]), "end": iso(s["ended_at"]), "title": s["title"]} for s in sessions],
        "dreams": [{"at": iso(d["requested_at"]), "trigger": d["trigger"], "sessions": d["sessions_processed"],
                    "added": d["memories_added"], "merged": d["memories_merged"], "superseded": d["memories_superseded"],
                    "decayed": d["memories_decayed"], "conflicts": d["conflicts_flagged"]} for d in dreams],
        "memories": [{"content": m["content"], "type": m["type"], "confidence": round(m["confidence"], 2),
                      "at": iso(m["created_at"]), "session": str(m["sid"]) if m["sid"] else None, "superseded": m["superseded"]} for m in mems],
    }
    json.dump(data, open(OUT, "w"), indent=1)
    print(len(data["sessions"]), "sessions,", len(data["dreams"]), "dreams,", len(data["memories"]), "memories")
    for s in data["sessions"]: print(" ", s["start"][:16], s["device"], s["repo"], s["branch"], "|", (s["title"] or "")[:60])
