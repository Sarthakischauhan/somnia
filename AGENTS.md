# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Cursor, Symphony, Grok) working in this
repository. Human contributors should also read [CONTRIBUTING.md](CONTRIBUTING.md).

## What this is

Somnia is a self-hosted memory service for coding agents: a FastAPI server and worker
(`src/somnia/`), PostgreSQL 17 + `pgvector` with Supabase-style row level security
(`supabase/migrations/`), the `somnia-agent` CLI and MCP server (`agent/`), harness plugins
(`plugins/`), and a Next.js dashboard (`dashboard/`).

## Setup

```bash
uv sync --locked
```

Database tests need a real PostgreSQL server with `pgvector`. They do not need Docker, the
Supabase CLI, or any model API key: the suite applies `tests/sql/supabase_shim.sql` and every
migration to a throwaway database, and uses deterministic fake providers. See
[CONTRIBUTING.md](CONTRIBUTING.md#database-option-c-native-postgresql-17--pgvector-no-docker)
for the native install.

## Checks

Run these before proposing a change. They are the same commands CI runs.

```bash
# server
uv run ruff check . && uv run ruff format --check .
uv run mypy                                        # strict
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres \
  uv run pytest -q                                 # real Postgres + pgvector

# agent CLI
cd agent && uv sync --locked && uv run ruff check . && uv run ruff format --check . \
  && uv run mypy && uv run pytest -q
```

Without `SOMNIA_TEST_DATABASE_URL`, database tests are skipped locally and fail in CI, so a
green run without it does not prove database behaviour.

## Code rules

- No `getattr`, `hasattr`, `type: ignore`, or `as any`. Describe optional provider
  capabilities with `typing.Protocol`.
- No `utils` modules or wrapper-only functions. Keep modules small and named for one job,
  and files under about 400 lines.
- Fully typed; `mypy --strict` and ruff must be clean. Use Pydantic models at boundaries.
- Put comments at the top of a file or in docstrings, not scattered inline.
- Never hard-delete memories. Supersede (`superseded_by`) or archive (`archived_at`).
- Enable RLS on every new table, scoped to `user_id = auth.uid()`. Never edit a migration
  that has been merged; add a new one.
- Tests are hermetic and deterministic. Test database behaviour against real Postgres, not
  mocks. Fix root causes rather than adding guards.
- Never commit secrets, binaries, screenshots, or build output.

## Git

- Branch off `main` (`feat/...`, `fix/...`, `docs/...`, `test/...`) and open a pull request
  against `main` with the exact test commands and their output.
- Never force-push or amend pushed commits. Do not merge unless the maintainer says so.
- Stage explicit paths only.
