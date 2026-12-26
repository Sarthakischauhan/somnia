# Somnia

Shared memory service for coding agents backed by Supabase Postgres + `pgvector`, with hybrid retrieval, git/file provenance, bi-temporal validity, background dreaming, MCP/CLI tooling, and a Next.js curation dashboard.

## Application Map

| Directory | Role | Feature Map |
| --- | --- | --- |
| `server/` | Domain-driven FastAPI API, hybrid retrieval, and background dream worker | [server/README.md](server/README.md) |
| `clients/` | Agent CLI/MCP (`agent/`), Next.js dashboard (`dashboard/`), marketing site (`landing/`) | [clients/README.md](clients/README.md) |
| `packages/` | Reusable TypeScript packages (`@somnia/api` OpenAPI schema, types, client) | [packages/README.md](packages/README.md) |
| `plugins/` | Harness integrations for Claude Code, Codex, Cursor, Grok, and Symphony | [plugins/README.md](plugins/README.md) |
| `supabase/` | Ordered additive SQL migrations (`supabase/migrations/`) with RLS per `auth.uid()` | — |

## Quickstart & Verification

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

See [AGENTS.md](AGENTS.md) for standing code rules and agent workflow constraints.
