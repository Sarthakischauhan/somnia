# Somnia Server

Domain-driven FastAPI backend and background dream worker (`server/src/somnia/`), organized by domain per [fastapi-best-practices](https://github.com/zhanymkanov/fastapi-best-practices).

## Feature Map (`src/somnia/`)

| Module / Domain | Responsibility | Key Files |
| --- | --- | --- |
| Core | App factory, `/healthz`, settings, Postgres pool + RLS transactions, pgvector, CLI, worker | `main.py`, `config.py`, `database.py`, `vectors.py`, `pagination.py`, `worker.py`, `cli.py` |
| `auth/` | Device token + Supabase JWT auth dependencies, RLS scope, device CRUD | `dependencies.py`, `service.py` |
| `sessions/` | Coding sessions, checkpoints, continuity, tasks, overview metrics | `router.py`, `tasks_router.py`, `schemas.py`, `models.py`, `sessions.py`, `continuity.py`, `tasks.py`, `overview.py` |
| `ingestion/` | Event batch ingestion, secret redaction, chunking, pipeline | `router.py`, `schemas.py`, `events.py`, `pipeline.py`, `redaction.py`, `payload_redaction.py`, `chunking.py` |
| `memories/` | Memory CRUD (`POST /v1/memories`, `/forget`), pin/expiry, staleness, conflicts, disputes, links, learnings, project profiles, spend/usage | `router.py`, `curation_router.py`, `models.py`, `store.py`, `create.py`, `forget.py`, `manage.py`, `curation.py`, `staleness.py`, `provenance.py`, `conflicts.py`, `disputes.py`, `links.py`, `learnings.py`, `profile_builder.py` |
| `retrieval/` | Hybrid vector + FTS search, `?files=` provenance boost, stale demotion, 1-hop `coexist` links, token-budget packing | `router.py`, `service.py`, `candidates.py`, `hybrid.py`, `ranking.py`, `packing.py` |
| `dream/` | Background consolidation (`pipeline` & bounded `agent` modes), pinned protection, provenance propagation, stale auto-archive | `run.py`, `agent.py`, `tools.py`, `plan.py`, `apply.py`, `review.py`, `consolidate.py`, `dreaming.py`, `runs.py`, `protection.py`, `provenance.py` |
| `admin/` | Administrative CLI utilities | `cli.py` |

## Supporting Directories

| Directory | Responsibility |
| --- | --- |
| `tests/` | `unit/` (incl. `test_code_rules.py`), `integration/` (real Postgres + `pgvector`, `test_eval_gates.py`), `e2e/` (`@pytest.mark.instant`), `sql/supabase_shim.sql` |
| `scripts/` | `export_openapi.py`, `eval_retrieval.py`, `eval_dream.py`, `check_deploy_grants.py`, `seed_demo.py`, `spend_guard.py`, `monitor_dream_queue.py` |
| `benchmarks/` | Offline retrieval & dream eval fixtures (`retrieval/fixture.json`, `dream/fixture.json`) |

## Local Commands

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -q
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -m instant -q
SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest tests/integration/test_eval_gates.py -q
```
