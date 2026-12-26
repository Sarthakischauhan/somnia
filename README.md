# somnia

Somnia is a shared memory service for coding agents. Agents post what they do. A worker redacts, chunks, and embeds those events. A scheduled dream consolidates each session into durable memories and a checkpoint. The next agent on the same repo and branch starts from a ranked, token-budgeted context.

The store is Supabase Postgres with `pgvector`. Harness integrations for Claude Code, Codex, Cursor, Grok Build, and Symphony live in [`plugins/`](plugins/README.md), on top of the [`somnia-agent`](clients/agent/README.md) CLI (hook ingest, session-start context, checkpoints, and a full-CRUD MCP server).

## Resume on another agent

Somnia saves a rolling checkpoint after completed tools and assistant turns from its installed hooks. Check **Session handoffs** in the dashboard. On the receiving device, log in to the same Somnia account, open the same repo and branch, and run `somnia-agent resume` or ask your agent to run it. The checkpoint includes the goal, last recorded result, file paths, and Git ref.

[Install the Symphony addon](plugins/symphony/README.md) for automatic capture and the `somnia_resume` tool.

## How a turn becomes memory

1. The agent sends `Authorization: Bearer smn_…`. The API hashes the token, resolves the device, and runs the request as that user under row-level security.
2. The agent opens a session and posts events, checkpoints, and tasks. Event writes return `202`. The `events` table is the outbox.
3. `somnia-worker` claims unprocessed events, redacts secrets, chunks the text, and stores embeddings.
4. On an interval, or when `pg_cron` requests one, a dream summarizes new sessions, writes a checkpoint, and adds, merges, or supersedes memories. Idle memories decay; pinned memories are protected. Rows are not hard-deleted.
5. `GET /v1/context` returns the open checkpoint plus the memories that fit `token_budget`, ranked by fused vector and full-text relevance with git/file provenance boosts and bi-temporal validity filtering.

## Architecture

```mermaid
flowchart LR
    subgraph agents [Agents]
        laptop[Laptop]
        ci[CI]
    end
    subgraph api [somnia-api]
        auth[Resolve device token]
        write[POST sessions, events, checkpoints, memories]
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
    events --> ingest
    ingest --> chunks
    ingest -.-> model
    cron --> dream
    chunks --> dream
    dream --> memories
    dream --> checkpoints
    dream --> dreamRuns
    dream -.-> model
```

## Application map

| Directory | Role | Feature Map |
| --- | --- | --- |
| `server/` | Domain-driven FastAPI API, hybrid retrieval, and background dream worker | [server/README.md](server/README.md) |
| `clients/` | Agent CLI/MCP (`agent/`), Next.js curation dashboard (`dashboard/`), marketing site (`landing/`) | [clients/README.md](clients/README.md) |
| `packages/` | Reusable TypeScript packages (`@somnia/api` OpenAPI schema, types, client) | [packages/README.md](packages/README.md) |
| `plugins/` | Harness integrations for Claude Code, Codex, Cursor, Grok, and Symphony | [plugins/README.md](plugins/README.md) |
| `supabase/` | Ordered additive SQL migrations (`supabase/migrations/`) with RLS per `auth.uid()` | — |

## Quickstart & verification

```bash
# 1. Server checks + real Postgres 17 / pgvector suite
cd server && uv sync --locked
uv run ruff check . && uv run ruff format --check . && uv run mypy
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -q

# 2. Agent CLI & MCP
cd clients/agent && uv sync --locked
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q

# 3. Dashboard & OpenAPI client types
cd clients/dashboard && npm ci
npm run gen:api && git diff --exit-code ../../packages/api/src/schema.d.ts
npm run lint && npm run typecheck && npm test && npm run build
```

See [AGENTS.md](AGENTS.md) for agent onboarding and workflow constraints.
