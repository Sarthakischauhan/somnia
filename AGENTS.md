# Somnia

## What & why

Shared memory service for coding agents backed by Supabase Postgres + `pgvector`, with hybrid retrieval, git/file provenance, bi-temporal validity, background dreaming, MCP/CLI tooling, and a Next.js curation dashboard.

| Directory | Role |
| --- | --- |
| `server/` | Domain-driven FastAPI API + background dream worker (`uv`, Python 3.12) |
| `clients/agent/` | `somnia-agent` CLI, hooks, and full-CRUD MCP server (`uv`) |
| `clients/dashboard/` | Next.js curation dashboard (`npm`) |
| `clients/landing/` | Marketing site |
| `packages/api/` | Reusable `@somnia/api` OpenAPI schema, types, and client |
| `plugins/` | Harness integrations (Claude Code, Codex, Cursor, Grok, Symphony) |
| `supabase/` | Ordered additive SQL migrations with RLS per `auth.uid()` |

## How

```bash
cd server && uv run ruff check . && uv run ruff format --check . && uv run mypy
cd server && SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -q
cd clients/agent && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q
cd clients/dashboard && npm run gen:api && git diff --exit-code ../../packages/api/src/schema.d.ts
cd clients/dashboard && npm run lint && npm run typecheck && npm test && npm run build
```

- Migrations in `supabase/migrations/` are strictly additive; never hard-delete rows or weaken RLS / `check_deploy_grants.py`.
- Never commit screenshots or binary assets; put UI evidence in PR bodies only.
- Fix root causes and verify against real Postgres + `pgvector` outputs.

## Progressive disclosure

Read the directory feature map before editing a subsystem:
- `server/README.md`, `clients/README.md`, `clients/agent/README.md`, `clients/dashboard/README.md`, `packages/api/README.md`, `plugins/README.md`.
