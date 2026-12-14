# somnia

Somnia is a shared memory service for coding agents. Agents post what they do. A worker
redacts, chunks, and embeds those events. A scheduled dream consolidates each session into
durable memories and a checkpoint. The next agent on the same repo and branch starts from a
ranked, token-budgeted context.

The store is Supabase Postgres with pgvector. Harness integrations for Claude Code, Codex,
and Grok Build live in [`plugins/`](plugins/README.md), on top of the
[`somnia-agent`](agent/README.md) CLI (hook ingest, session-start context, checkpoints, and
an MCP server). Any other agent that can send HTTP can use the [API](#api-reference).

To run it locally, start at [Setup](#setup).

## Resume on another agent

Somnia saves a rolling checkpoint after completed tools and assistant turns from its
installed hooks. Check **Session handoffs** in the dashboard. On the receiving device,
log in to the same Somnia account, open the same repo and branch, and run
`somnia-agent resume` or ask your agent to run it. The checkpoint includes the goal,
last recorded result, file paths and Git ref. Use the same worktree or transfer local
changes before switching machines.

[Install the Symphony addon](plugins/symphony/README.md) for automatic capture and the
`somnia_resume` tool.

## How a turn becomes memory

1. The agent sends `Authorization: Bearer smn_…`. The API hashes the token, resolves the
   device, and runs the request as that user under row-level security.
2. The agent opens a session and posts events, checkpoints, and tasks. Event writes return
   `202`. The `events` table is the outbox.
3. `somnia-worker` claims unprocessed events, redacts secrets, chunks the text, and stores
   embeddings.
4. On an interval, or when `pg_cron` requests one, a dream summarizes new sessions, writes a
   checkpoint, and adds, merges, or supersedes memories. Idle memories decay. Rows are not
   hard-deleted.
5. `GET /v1/context` returns the open checkpoint plus the memories that fit `token_budget`,
   ranked by similarity, confidence, and recency. Tracked open tasks are included independently of ranking.

## Architecture

The PostgreSQL events table acts as the durable outbox. API ingestion commits the batch
before returning `202`. Worker embedding, extraction and dreaming run independently.
Sessions, explicit open tasks and token-budgeted memories are assembled for handoff.
Ambiguous contradictions can use a bounded Symphony Core Harness run with a read-only,
user-scoped evidence tool. Single-call operations use Core AI and Pydantic validation.
See the [refactor report](benchmarks/refactor.md) for measurements and rollout details.

```mermaid
flowchart LR
    subgraph agents [Agents]
        laptop[Laptop]
        ci[CI]
    end
    subgraph api [somnia-api]
        auth[Resolve device token]
        write[POST sessions, events, checkpoints, tasks]
        read[GET status and context]
    end
    subgraph data [Postgres and pgvector]
        events[(sessions and events)]
        chunks[(chunks)]
        memories[(memories)]
        checkpoints[(checkpoints)]
        tasks[(tasks)]
        dreamRuns[(dream runs)]
    end
    subgraph worker [somnia-worker]
        ingest[Redact, chunk, embed]
        dream[Summarize, merge, decay]
    end
    model[LLM and embedder]
    cron[pg_cron]

    laptop -->|device token| auth
    ci -->|device token| auth
    auth --> write
    auth --> read
    write --> events
    write --> tasks
    write --> checkpoints
    read --> memories
    read --> checkpoints
    read --> tasks
    read -.->|query embedding| model
    events --> ingest --> chunks
    ingest -.-> model
    events --> dream
    dream --> memories
    dream --> checkpoints
    dream --> dreamRuns
    dream -.-> model
    cron -->|request dream| dreamRuns
```

Solid arrows are data. Dotted arrows are model calls. The API role is `somnia_api`, which
switches to `authenticated` for the request. The worker is the only process with the service
role. The worker uses Symphony Core AI for chat inference. Deterministic providers live in tests.

### Request path

Every request resolves `Authorization: Bearer smn_…` through the `SECURITY DEFINER` function
`somnia_resolve_device(sha256(token))`. Only `somnia_api` may call it, and token hashes are
never readable. The request then runs in one transaction with `SET LOCAL ROLE authenticated`
and `request.jwt.claims.sub = user_id`, so `auth.uid()` and the RLS policies scope every
statement. The API process is only ever configured with `SOMNIA_API_DATABASE_URL`. The
service URL exists only in `WorkerSettings`.

### Ingestion

Payloads are redacted before they are stored. Every string in the event JSON goes through
the shared redactor, and values under secret-looking keys (`api_key`, `password`, `token`,
`authorization`, and similar) are replaced with `[REDACTED]`.

`POST …/events` inserts with `ON CONFLICT (session_id, seq) DO NOTHING` and returns `202`
immediately. The `events` table is the outbox. The worker claims `processed_at IS NULL` rows
with `FOR UPDATE SKIP LOCKED`, renders them to text, and redacts secrets again: private
keys, AWS, GitHub, OpenAI, Slack, and somnia tokens, JWTs, bearer headers, URL passwords,
and `*_KEY=` / `password=` assignments. It then chunks with overlap and embeds into
`chunks`.

### Tasks

Agents enqueue work in `tasks`. Any device of the same user claims a row with
`FOR UPDATE SKIP LOCKED` and a lease. Expired leases are reclaimable. The claimant then
completes the task.

### Retrieval

`GET /v1/context` returns the latest open checkpoint for the repo and branch, plus memories
ranked by:

```text
max(cosine_sim, 0) × confidence × 0.5^(age_days / half_life)
```

Age counts from `last_used_at`, or from `created_at` when the memory has not been used.
pgvector pre-selects `k × candidate_pool_factor` nearest neighbours. Python ranks them.
Greedy packing keeps the checkpoint, then as many top-k memories as fit in `token_budget`.

Tokens are counted with tiktoken using the configured encoding (`SOMNIA_TOKEN_ENCODING`:
`o200k_base`, `cl100k_base`, `p50k_base`, or `r50k_base`; default `o200k_base`). There is
no character heuristic. The response echoes `token_encoding` and the exact `tokens_used`.
Returned memories, including those served through the project profile, get `last_used_at`
refreshed and `use_count` incremented. Undreamt chunks are searched within the requested
branch.

### Dreaming

`somnia-worker` runs a dream every `SOMNIA_DREAM_INTERVAL_S`, and whenever a `dream_runs`
row is `requested`. `pg_cron` calls `somnia_request_dream()` on the schedule installed by
the migration when the extension is enabled.

For each session with new events:

1. **Summarize** the redacted transcript of events that have yet to be dreamt into a goal,
   state, next steps, files, and memory candidates. Write a checkpoint, closing the previous
   open one for that repo and branch. Each event is marked dreamt in the same transaction.
2. **Dedupe** exact matches of the same type and scope without calling the model. For other
   candidates, compare against the nearest active memory in the same scope. Below
   `similarity_threshold`, **add** a new memory. Otherwise the LLM chooses **merge** (update
   in place, raise confidence, union `source_session_ids`) or **supersede** (new row
   inherits provenance, and the old row gets `superseded_by`).
3. **Decay** memories idle for `decay_after_days` by `confidence × decay_factor`, with a
   floor of `min_confidence`.

Nothing is hard-deleted. Each user is processed separately. The run is logged as one
`dream_runs` row per user, with that user's counts (or the error), wall-clock `started_at`
and `finished_at`, and the `logical_now` used for decay.

## Stack and why

| Choice | Why |
| --- | --- |
| **Python 3.12 + FastAPI** | Decided for the project. FastAPI derives validation and OpenAPI docs from type hints. |
| **Pydantic v2** | One typed model per request, response, and DB row (`class_row`). Discriminated unions for event kinds. |
| **psycopg 3 + psycopg-pool** | Typed Postgres driver. `SET LOCAL ROLE` and claims per transaction for RLS. `SKIP LOCKED` queues. No ORM: the SQL (vector ops, RLS, upserts) is the point. |
| **pgvector (HNSW, cosine) + Postgres full-text** | Embeddings and a stored english `tsvector` live next to the data they describe. RLS applies to them too. |
| **uv, ruff, mypy `--strict`, pytest** | Fast reproducible env (`uv.lock`), one linter and formatter, strict typing with the pydantic plugin, tests against a real database. |

Code rules: small modules named for one job, no `utils`, no `getattr` or `hasattr`, and
providers behind `typing.Protocol`.

## API reference

All endpoints except `/healthz` need `Authorization: Bearer <device token>`. Interactive
docs are at `/docs`.

| Method and path | Body or query | Returns |
| --- | --- | --- |
| `POST /v1/sessions` | `{repo, branch, git_ref?}` | `201` session (`device_id` from the token) |
| `POST /v1/sessions/{id}/events` | `{events: [{seq, kind, payload}]}` (at most 500) | `202 {accepted, duplicates}` |
| `POST /v1/sessions/{id}/checkpoints` | `{goal, state, next_steps[], files_touched[], git_ref?, pushed}` | `201` checkpoint |
| `POST /v1/sessions/{id}/close` | | session |
| `GET /v1/sessions/{id}/status` | | `{session, latest_checkpoint, unprocessed_events}` |
| `POST /v1/tasks` | `{title, payload?, repo?, branch?, session_id?, priority?}` | `201` task |
| `POST /v1/tasks/claim` | `lease_seconds=900` | running task, or `204` when the queue is empty |
| `POST /v1/tasks/{id}/complete` | `{status: done\|failed, result?}` | task |
| `GET /v1/tasks/{id}/status` | | `{task, latest_checkpoint}` |
| `GET /v1/context` | `repo`, `branch`, `token_budget?` (tiktoken tokens), `k=10`, `query?` | checkpoint, ranked memories, and token usage |
| `GET /healthz` | | `{status: ok}` |

`GET /v1/context` responds with `checkpoint`, `token_budget`, `token_encoding`,
`tokens_used`, and `dropped`. Each memory has `id`, `type`, `scope`, `content`,
`confidence`, `similarity`, `recency`, and `score`.

Event kinds and payloads:

| Kind | Payload |
| --- | --- |
| `message` | `{role: user\|assistant\|system\|tool, content}` |
| `tool_call` | `{name, input: {}, output?, is_error?}` |
| `files_touched` | `{paths: [], action: read\|write\|delete}` |
| `git_ref` | `{ref, pushed?}`. Also updates `sessions.git_ref`. |

Open a session, post one message, then read context:

```bash
TOKEN=smn_dev_local_token_change_me
S=$(curl -s -XPOST localhost:8000/v1/sessions \
  -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"repo":"acme/api","branch":"main"}' | jq -r .id)
curl -XPOST "localhost:8000/v1/sessions/$S/events" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"events":[{"seq":1,"kind":"message","payload":{"role":"user","content":"remember: run uv run pytest"}}]}'
curl "localhost:8000/v1/context?repo=acme/api&branch=main&token_budget=800" \
  -H "Authorization: Bearer $TOKEN"
```

## Dashboard (`dashboard/`)

Next.js 15 (App Router, TypeScript strict) with plain shadcn/ui. Navigation is a
collapsible sidebar. Light and dark themes come from next-themes: system is the default,
the toggle sits in the sidebar footer, and there is no hydration flash. Radius is
`--radius: 0.25rem`, and `--border` stays low-contrast in both themes.

Every page is a server component. It calls only the FastAPI service, through a typed client
generated from the service OpenAPI schema (`openapi-typescript` and `openapi-fetch`).
The dashboard signs users in with GitHub via Supabase Auth and forwards their verified
Supabase access token to FastAPI server-to-server. Mutations go through server actions.
See [dashboard setup](dashboard/README.md) for OAuth, local development, and Vercel. There is
no shared `SOMNIA_ADMIN_TOKEN` in the dashboard.

| Page | Shows |
| --- | --- |
| `/project` | project learnings table across repos: section counts, repo / section filters, search, sort, edit wording or section, retire / restore, merge duplicates within a repo; provenance (memory / checkpoint, sessions) |
| `/conflicts` | flagged contradictions side by side with **Keep existing / Keep new / Keep both**; history of resolved and auto-reconciled (superseded / coexist) conflicts |
| `/memories` | sortable table (updated, created, last used, confidence, uses, type, repo) with repo / branch / type / scope filters, content search, include superseded / archived, paging; edit, archive, select-and-merge duplicates |
| `/memories/[id]` | provenance (`source_session_ids` → sessions), full `superseded_by` chain both ways, edit confidence, archive / restore, similar active memories with **Merge here** |
| `/dreaming` | `dream_runs` history (sessions, added, merged, superseded, decayed, duration), **Run dream now**, schedule status (worker interval, pg_cron job, last success, pending requests) |
| `/sessions` | latest checkpoint per repo/branch, task queue counts and recent tasks |

Dashboard routes accept Supabase access tokens when configured, and still accept Somnia
device tokens for existing API clients. Both credentials are scoped by RLS to their owner.
Agent session, context, and task routes still require a device token.
Column grants allow updates to `content`, `embedding`, `type`, `confidence`, `archived_at`,
`last_used_at`, and `use_count` on memories, and to the curated columns of profile entries.
Merging runs in `somnia_merge_memories` (security definer, checks ownership). Nothing is
hard-deleted: delete means archive (memories) or retire (learnings).

| Method and path | Body or query | Returns |
| --- | --- | --- |
| `GET /v1/memories` | `repo`, `branch`, `type`, `scope`, `q`, `include_superseded`, `include_archived`, `limit`, `offset`, `sort`, `order` | `{items: Memory[], total}` |
| `GET /v1/memories/{id}` | | `{memory, sources: Session[], supersedes: Memory[], superseded_by_chain: Memory[]}` |
| `PATCH /v1/memories/{id}` | `{content?, type?, confidence?: 0..1, archived?: bool}` | memory. New content is re-embedded. Archive is soft (`archived_at`). |
| `DELETE /v1/memories/{id}` | | archived memory (soft delete) |
| `POST /v1/memories/merge` | `{keep_id, merge_ids, content?}` | kept memory. Merged rows are superseded by it; it takes their sessions, use counts and the highest confidence. `422` if `keep_id` is listed or a row is not active. |
| `GET /v1/memories/{id}/similar` | `limit` | `[{memory, similarity}]` active memories in the same scope, most similar first |
| `GET /v1/project-learnings` | `repo`, `section`, `q`, `include_retired`, `limit`, `offset`, `sort`, `order` | `{items: Learning[], total, sections: {section: count}}` |
| `PATCH /v1/project-learnings/{id}` | `{content?, section?, retired?: bool}` | learning. Wording is saved on its source memory; a chosen section and a retirement survive profile rebuilds. |
| `DELETE /v1/project-learnings/{id}` | | retired learning |
| `POST /v1/project-learnings/merge` | `{keep_id, merge_ids}` | kept learning (same repo). Memory-backed duplicates are merged as memories; others are retired. |
| `GET /v1/repos` | | `[{repo, branch}]` for filters |
| `GET /v1/dream-runs` | `limit` | `DreamRun[]` |
| `POST /v1/dream-runs` | | `202` requested run. The worker picks it up. |
| `GET /v1/dream-schedule` | | `{pg_cron_schedule, worker_interval_s, last_run, last_success_at, pending_requests}` |
| `GET /v1/checkpoints/latest` | | latest checkpoint per repo and branch |
| `GET /v1/tasks` | `status` (repeatable), `limit` | `{counts: {queued, running, done, failed}, items}` |
| `GET /v1/project-profile` | `repo` | `{repo, version, updated_at, entries: ProfileEntry[]}` (404 before the first build) |
| `GET /v1/conflicts` | `status` (default `open`), `outcome` (both repeatable), `limit` | `[{conflict, existing: Memory, candidate: Memory}]` |
| `POST /v1/conflicts/{id}/resolve` | `{resolution: keep_existing \| keep_candidate \| keep_both}` | the resolved conflict (`409` if already resolved) |

Archived memories are excluded from retrieval, dedupe, and decay. Every `dream_runs` row
that carries stats belongs to one user (RLS is owner-only). A scheduled or pg_cron run
writes one row per user it processed. `parent_run_id` links those rows to a global request
marker, which carries no stats (enforced by a CHECK). `started_at` and `finished_at` are
wall-clock. `logical_now` is the time used for decay.

```bash
cd dashboard && cp .env.example .env.local && npm ci
npm run dev   # http://localhost:3000

# Demo data through the real API and dream pipeline. The API must already be running.
SOMNIA_API_URL=http://127.0.0.1:8000 \
SOMNIA_ADMIN_TOKEN=smn_dev_local_token_change_me \
SOMNIA_SERVICE_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
  uv run python -m scripts.seed_demo

# After changing API models, from dashboard/:
npm run gen:api
```

## Schema

Migrations live in `supabase/migrations/`. RLS is enabled on every table with
`user_id = auth.uid()` policies and column-level grants. Agents, for example, may only
update `memories.last_used_at` and `memories.use_count`.

| Table | What it holds |
| --- | --- |
| `devices` | Hashed device tokens |
| `sessions` | One agent session on a repo and branch |
| `events` | Outbox. Unique on `(session_id, seq)` |
| `chunks` | Redacted text and embeddings |
| `tasks` | Work queue with leases |
| `memories` | Type, scope, repo, branch, content, embedding, confidence, `last_used_at`, `superseded_by`, `source_session_ids` |
| `checkpoints` | Goal, state, next steps, files touched, git ref, pushed |
| `dream_runs` | One logged dream per user |

## Project profiles, triggers, hybrid retrieval, conflicts

**Project profile.** One `project_profiles` row per (user, repo). Its entries
(`project_profile_entries`) sit in six sections: stack, conventions, architecture notes, key
decisions, open work and known pitfalls. Each entry carries provenance (source memory *or*
checkpoint, branch, session ids) and a confidence, and is RLS-scoped like everything else.
Dreaming rebuilds it incrementally from a compound `(timestamp, id)` cursor, compared as a row
tuple so rows that share the last timestamp are not skipped: only memories updated and
checkpoints created after the cursor are read. Active repo-scoped memories are classified into a
section by the LLM provider (`classify_profile`, typed output) and upserted by source memory.
Superseded or archived memories retire their entry. A branch's newest checkpoint replaces that
branch's open-work entries. Entries are retired, never deleted.

**`/v1/context` order.** The profile comes first, then the latest open checkpoint, then the top-k
memories and undreamt chunks, packed in that priority order under `token_budget` (tiktoken).
When the budget is short, the lowest-priority pieces are dropped first: memories and chunks,
then the checkpoint, then the lowest-priority profile entries. Memories already shown as
profile entries are not repeated.

**Event-triggered dreaming.** pg_cron and the worker interval stay as the backstop. A repo dream
is also queued when:
- a session closes (database trigger);
- an open session with undreamt events is idle for `SOMNIA_IDLE_MINUTES` (default 30);
- a repo's undreamt chunks reach `SOMNIA_CHUNK_THRESHOLD` (default 200).

A partial unique index keeps one pending dream per (user, repo). Later triggers increment
`coalesced` instead of queueing duplicates. The worker's sweeps skip repos that already have a
run queued or running. A repo run consolidates and re-profiles only that repo.

**Ranking.** Memory candidates are the union of the exact cosine top-N and the full-text top-N
(stored english `tsvector`, OR of the query's stemmed terms) over the caller's scope. The two
ranks are fused with reciprocal rank fusion (k = 60), normalised so first in both lists is
1.0. Rank fusion is used instead of a weighted sum because cosine and `ts_rank_cd` are on
unrelated scales. Confidence and recency are bounded priors: each maps into [0.5, 1], so they
reorder close results but never erase an old, still-true convention. A memory whose cosine to a
better-ranked returned memory is at least `SOMNIA_CHUNK_DEDUPE_SIMILARITY` (0.9) is dropped
as a restatement. `scripts/eval_retrieval.py` scores this offline (recall@1/3/5/10, MRR@10)
on `benchmarks/retrieval/fixture.json`, and `scripts/bench_retrieval_latency.py` measures
latency on a seeded database.

**Hybrid retrieval.** Chunks of events past their session's dream watermark are ranked with
memories, so a session's new context is searchable before the next dream. They go through
the same two ranked lists, and `SOMNIA_CHUNK_WEIGHT` (0.5) stands in for the confidence prior. A chunk is dropped when a candidate memory
is at least `SOMNIA_CHUNK_DEDUPE_SIMILARITY` (0.9) similar to it. Each item says
`source: "memory" | "chunk"`.

**Contradictions.** When a candidate memory is close to an existing one, the provider's typed
`ReconcileDecision` picks one of:
- `merge`: same fact;
- `add`: unrelated;
- `supersede`: the new memory replaces the old one, which is kept and linked via
  `superseded_by`;
- `coexist`: the candidate is stored with a narrower scope, e.g. repo → branch;
- `flag`: both stay stored and a `memory_conflicts` row stays open for a human. Until it is
  resolved, retrieval (profile entries, ranked memories, chunk dedupe) serves only the newer
  memory with `disputed: true`; the agent renders a visible `[DISPUTED: ...]` marker. Once
  resolved, the pair is served normally.

Every supersede, coexist and flag writes a `memory_conflicts` row with the rationale and the
session id. Nothing is deleted. Flagged conflicts appear on the **Conflicts** page and at
`GET /v1/conflicts`, and are resolved with `POST /v1/conflicts/{id}/resolve`
(`keep_existing | keep_candidate | keep_both`). Resolution goes through the owner-checked
`somnia_resolve_conflict` function, which marks the losing side superseded.

## Setup

```bash
uv sync                                   # Python 3.12 venv and deps from uv.lock
cp .env.example .env

# Local Supabase. Docker is required.
supabase start                            # uses supabase/config.toml
supabase db reset                         # migrations plus supabase/seed.sql
                                          # seed: dev user, device token smn_dev_local_token_change_me,
                                          #       somnia_api login password somnia_api_local

uv run somnia-api                         # http://localhost:8000/docs
uv run somnia-worker                      # ingest and dream loop, or pass --once
uv run somnia-admin create-device --user-id <auth.users id> --name laptop   # prints the token once
```

### Deploy on Render

1. Stop the old worker before applying the migrations to Supabase with `supabase db push`.
   The new migration tightens task ownership rules and reschedules stranded dream jobs.
   It keeps existing memories, embeddings, sessions, and tasks. Enable login for
   `somnia_api` with its own password and configure its search path as documented in
   [CONTRIBUTING.md](CONTRIBUTING.md). Give the worker its own privileged database login.
2. Connect the repository to a Render Blueprint using [render.yaml](render.yaml). The
   API and background worker build the same image and use separate service environments.
   Set `SOMNIA_API_DATABASE_URL` on the API and `SOMNIA_SERVICE_DATABASE_URL` on the worker.
   Set the Supabase project URL and publishable key on the API.
3. Set the embedding API key on the API and the worker. The Blueprint shares the existing
   Gemini model configuration across both services. Keep the embedding model identical
   across the services. Re-embed existing vectors before switching embedding models.
4. Configure GitHub OAuth and its callback as described in the [dashboard setup](dashboard/README.md).
   Set `SOMNIA_API_URL` to the API's HTTPS URL and configure the server-only
   `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` settings on the dashboard service. Set its URL as an allowed
   Supabase redirect. The dashboard can also be deployed from `dashboard/` on Vercel.
5. Provision device tokens with `somnia-admin create-device` from a trusted operator
   environment, then use `somnia-agent login --api-url https://YOUR-API.onrender.com`.
   Supabase sign-in provides access to user-scoped reads and management. Existing agent
   ingestion and task writes use their device credentials.

The API's `/healthz` checks PostgreSQL readiness. The worker handles SIGTERM and finishes
the current tick when time permits. An interrupted transaction leaves event and dream work
eligible for retry. Previously deployed dashboard versions can still use `/v1/admin/*`
during rollout.

Run `uv run somnia-api` and `uv run somnia-worker` in separate terminals for local development.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for full local setup, checks, migrations, plugin testing and the PR flow.

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest
# for example: docker run -d -p 5432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg17
```

DB tests create a throwaway database, apply `tests/sql/supabase_shim.sql` (stand-ins for
Supabase's `auth` schema and roles; a no-op on real Supabase) plus the real migrations, and
drop it afterwards. Without `SOMNIA_TEST_DATABASE_URL` they are skipped locally and fail in
CI.

See [the memory benchmark](benchmarks/README.md) for reproduction instructions and
measured results across 100, 1,000, and 10,000 events.

## Known gaps

- Admin UI has no separate admin role: it acts as one user via a device token (RLS-scoped).

- Agent tasks use the table + `SKIP LOCKED` backend; a pgmq backend is not implemented yet.
- tiktoken downloads each encoding once on first use (cached under `TIKTOKEN_CACHE_DIR`);
  air-gapped hosts must pre-seed that cache.
- Embedding dimension is fixed at 1536 by the migration.
- While a flagged conflict is open the newer side wins by default, even if the older one is
  right; agents see the `DISPUTED` marker, but not the withheld statement.
- The profile tracks repo-scoped memories only; branch- and global-scope memories reach
  agents through ranked retrieval, not the profile.
- The profile cursor is `(timestamp, id)`: a row that commits *after* a rebuild with exactly
  the cursor's timestamp and a smaller id is still picked up only on its next update.
