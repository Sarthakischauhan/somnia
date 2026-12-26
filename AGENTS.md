# AGENTS.md

Operational rules for coding agents working in Somnia.

## Boundaries
- `server/` — Domain-driven FastAPI API + background dream worker (Postgres + `pgvector`).
- `clients/` — `agent/` (`somnia-agent` CLI/MCP), `dashboard/` (Next.js UI), `landing/` (site).
- `packages/` — Reusable TypeScript packages (`@somnia/api` OpenAPI schema, types, client).
- `plugins/` — Harness integrations (`claude-code`, `codex`, `cursor`, `grok`, `symphony`).
- `supabase/` — Ordered additive SQL migrations (`supabase/migrations/`) with RLS per `auth.uid()`.

## Hard Code Rules
- No `getattr` or `hasattr` in Python (`server/tests/unit/test_code_rules.py`).
- Comments in code are allowed only at the top of files (enforced by `test_no_midfile_comments`; tool pragmas like `# noqa` / `# type: ignore` / `eslint-disable` are permitted).
- Never commit screenshots or binaries; put UI evidence in PR bodies only.
- Migrations are strictly additive; never hard-delete rows or weaken RLS / `check_deploy_grants.py`.

## Verification Commands
```bash
# Server (requires Postgres 17 + pgvector)
cd server && uv run ruff check . && uv run ruff format --check . && uv run mypy
cd server && SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -q
cd server && SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -m instant -q

# Agent CLI / MCP
cd clients/agent && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q

# Dashboard & OpenAPI types
cd clients/dashboard && npm run gen:api && git diff --exit-code ../../packages/api/src/schema.d.ts
cd clients/dashboard && npm run lint && npm run typecheck && npm test && npm run build
```
