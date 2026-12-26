# Somnia — Coding-Agent Memory Product & Engineering Spec

> **Status:** Proposed (baseline `main` @ `0f24938`, Dec 2026)  
> **Scope:** Personal, self-hosted coding-agent memory service (`FastAPI` + `PostgreSQL 17 / pgvector` + `somnia-agent` CLI/MCP + `dashboard/`). No multi-tenant SaaS bloat, no paid-tier dependencies.

---

## 1. Product Vision & Current-State Gap Analysis

Somnia's goal is to give every coding agent Sarthak runs — **Claude Code, Codex, Grok Build, Symphony, and Cursor** — one shared, code-verified memory layer across repos, branches, and machines, without bloating system prompts or leaking secrets.

### What Somnia Already Ships (`main` @ `0f24938`)

| Layer | Current Implementation |
| --- | --- |
| **Storage & Auth** | Supabase Postgres + `pgvector` (`vector(1536)`), RLS per `auth.uid()` via `somnia_api` → `SET LOCAL ROLE authenticated`, 17 migrations in `supabase/migrations/`. |
| **Ingestion** | `POST /v1/sessions/{id}/events` (`202` outbox, `ON CONFLICT (session_id, seq) DO NOTHING`), `somnia-worker` `FOR UPDATE SKIP LOCKED`, dual-pass secret redaction, overlap chunking + embeddings. |
| **Retrieval** | `GET /v1/context`: hybrid exact-scope cosine + Postgres `to_tsvector('english')` FTS fused via RRF (`k=60`), undreamt chunks (`0.5×` weight, `0.9` dedupe), 6-section `project_profiles`, open checkpoint, open tasks, exact `tiktoken` budget packing. |
| **Dreaming** | `pipeline` mode and `agent` mode (Symphony Core Harness with 5 read-only tools), event-triggered (session close trigger, 30m idle, 200 chunks, `pg_cron`), atomic spend cap, per-user dream lock, `memory_conflicts` (`merge`/`supersede`/`coexist`/`flag`). |
| **Clients & UI** | `somnia-agent` CLI (`ingest`, `checkpoint`, `context`, `login`, `resume`, `flush`, `mcp` with 3 read-only tools), plugins for Claude Code/Codex/Grok/Symphony, Next.js `dashboard/` (`memories`, `project`, `conflicts`, `dreaming`, `sessions`, `devices`, `usage`). |

### Gap Analysis vs. Late-2026 Coding-Agent Memory Systems

Benchmarked against Claude Code auto-memory, Codex/Cursor memory, Mem0/OpenMemory MCP, Letta sleep-time compute, Zep/Graphiti bi-temporal invalidation, and code-verified memory tools (`threadctx`):

| # | Gap in Somnia Today | Why It Hurts Daily Coding-Agent Use | Target Capability |
| --- | --- | --- | --- |
| **G1** | **No direct agent write/forget path.** `somnia-agent mcp` has only 3 read-only tools (`search_memory`, `continue_session`, `status`); REST API has `PATCH`/`DELETE` but no `POST /v1/memories`. | Agents cannot immediately save a hard-won fix, preference, or decision on demand — they must wait for a dream cycle. | `POST /v1/memories`, `POST /v1/memories/{id}/forget`, full-CRUD MCP (`remember`, `forget`, `pin_memory`, `report_stale`), CLI `remember`/`forget`. |
| **G2** | **No file-path / git-commit provenance or code-staleness check.** `checkpoints` stores `files_touched` + `git_ref`, but `memories` drops them during dreaming. | Top failure mode of coding-agent memory: injecting stale notes about renamed/deleted files or old APIs. | `file_paths text[]`, `git_commit`, `verified_at`, `stale_at`, `stale_reason` on `memories`; file-proximity retrieval boost; `somnia-agent verify` git-diff staleness check. |
| **G3** | **No bi-temporal validity (`valid_from`/`valid_until`) or pinning (`pinned`).** | Timeless repo rules slowly decay if unused; temporary branch workarounds never auto-expire; no point-in-time audit. | `valid_from`, `valid_until`, `pinned` on `memories`; pinned rows exempt from decay; expired rows excluded automatically without hard deletes. |
| **G4** | **Write-only links, missing `procedure` type, opaque disputes.** `dream/apply.py` `LinkAction` writes `coexist` conflict rows that `retrieval.py` never traverses; `MemoryType` lacks `procedure`; disputed items hide the conflicting claim (`README.md` Known Gaps). | Multi-step workflows get flattened into generic facts; related context is missed; agents see `[DISPUTED]` without knowing what to verify against code. | Add `procedure` type; 1-hop `coexist` neighbor expansion within token budget; attach concise `disputed_against` summary on disputed items. |
| **G5** | **Harness & rules-file fragmentation.** No Cursor plugin; Symphony addon lacks `somnia_remember`/`somnia_search`; no one-command setup; no sync with `CLAUDE.md` / `AGENTS.md` / Claude `MEMORY.md`. | Friction onboarding a new harness or machine; duplicated rules between repo Markdown and Somnia. | `somnia-agent setup --harness …`, `plugins/cursor/`, Symphony tool upgrades, `export-rules` & `import-markdown`. |
| **G6** | **No single fast local `pgvector` E2E test & minor health debt.** `src/somnia/memory/usage.py` has 3 `getattr`/`hasattr` calls (violating repo code rules); `TestDatabase` emits `PytestCollectionWarning`; docs assume Docker/Supabase for DB tests. | Slow feedback loop on boxes without Docker; regressions can slip across agent → API → worker → dream → retrieval boundaries. | Native Postgres 17 + `pgvector` local setup, `<5s` `@pytest.mark.instant` full-stack E2E test, AST `getattr`/`hasattr` guard, `AGENTS.md`. |

---

## 2. Core Architecture & Data Model

### Write & Verification Flow

```mermaid
flowchart LR
    A[Agent / MCP / CLI] -->|POST /v1/memories| B[FastAPI + Redact + Embed]
    A -->|hooks spool| C[events outbox 202]
    C --> D[somnia-worker chunk + embed + dream]
    B --> E[(memories: vector + FTS + file_paths + valid_until + pinned)]
    D --> E
    A -->|git diff / ls-files| F[somnia-agent verify]
    F -->|POST /v1/memories/check-staleness| E
```

### Retrieval & Packing Flow

```mermaid
flowchart LR
    Q[GET /v1/context repo, branch, query, files] --> S[Scope + Active + Non-Expired Filter]
    S --> R[Cosine + FTS RRF + File-Path Boost]
    R --> L[1-Hop Coexist Link Expansion + Dispute Context]
    L --> P[Tiktoken Packer: Pinned/Profile -> Checkpoint -> Memories -> Links -> Chunks]
```

### Schema Additions (PostgreSQL 17 + `pgvector`)

All changes are additive migrations in `supabase/migrations/`, preserving RLS (`user_id = auth.uid()`), zero hard-deletes, and `scripts/check_deploy_grants.py` invariants.

#### Migration 18 — `20261226000018_memory_lifecycle_and_procedures.sql`

```sql
alter table public.memories
    drop constraint memories_type_check,
    add constraint memories_type_check
        check (type in ('fact', 'decision', 'convention', 'gotcha', 'todo', 'procedure')),
    add column pinned boolean not null default false,
    add column valid_from timestamptz not null default now(),
    add column valid_until timestamptz,
    add constraint memories_valid_window check (valid_until is null or valid_until > valid_from);

create index memories_pinned_active_idx
    on public.memories (user_id, repo)
    where pinned and superseded_by is null and archived_at is null;
```

- **Column grants:** `authenticated` / `somnia_api` may insert into `memories` (for `POST /v1/memories`) and update `pinned`, `valid_until`, `content`, `type`, `scope`, `archived_at` under RLS `user_id = auth.uid()`; `confidence` and `source_session_ids` remain controlled by service/curation rules.

#### Migration 19 — `20261226000019_memory_provenance_and_staleness.sql`

```sql
alter table public.memories
    add column file_paths text[] not null default '{}',
    add column git_commit text,
    add column verified_at timestamptz,
    add column stale_at timestamptz,
    add column stale_reason text;

create index memories_file_paths_gin_idx
    on public.memories using gin (file_paths)
    where superseded_by is null and archived_at is null;
```

- **Active predicate (`candidates.py`):** `_ACTIVE` becomes:
  `m.superseded_by is null and m.archived_at is null and (m.valid_until is null or m.valid_until > %(now)s)`.
- **Stale rows** are NOT hidden immediately unless archived; they carry `stale_at` + `stale_reason`, receive a ranking penalty (`0.5×` on fused score), and render with `[STALE: <reason>]` so the agent verifies against current code rather than trusting them blindly.

---

## 3. Feature Specifications (Product + Technical Contracts)

### 3.1 Direct Memory Write, Pin & Forget (`POST /v1/memories`)

- **Endpoint:** `POST /v1/memories` (returns `201` on insert, `200` on exact-match dedupe update).
- **Request (`MemoryCreate`):**
  - `content: str` (min 1 char, redacted through `somnia.ingestion.redaction.redact_text` before storage/embedding)
  - `type: Literal['fact', 'decision', 'convention', 'gotcha', 'todo', 'procedure']`
  - `scope: Literal['global', 'repo', 'branch']`
  - `repo: str | None`, `branch: str | None` (validated against scope constraints)
  - `pinned: bool = False`, `valid_until: datetime | None = None`
  - `file_paths: list[str] = []` (repo-relative POSIX paths, normalized & deduplicated), `git_commit: str | None = None`
  - `confidence: float = 0.85` (explicit human/agent memories start higher than extracted 0.5 defaults)
  - `supersedes_id: UUID | None = None` (optional atomic supersede of an existing owned memory)
- **Behavior:**
  1. Redact `content`. Reject empty post-redaction content with `422`.
  2. Exact normalized match in same `(user_id, scope, repo, branch, type)` updates `updated_at`, unions `file_paths`, upgrades `pinned`/`confidence`, and clears `stale_at` instead of creating duplicates.
  3. Embed immediately via configured `Embedder` and insert in the caller's RLS transaction.
  4. If `supersedes_id` is set, lock and mark that row `superseded_by = new.id` and log a resolved `memory_conflicts` row (`keep_candidate`).
- **Forget endpoint:** `POST /v1/memories/{id}/forget` (or existing `DELETE /v1/memories/{id}` with optional `{reason: str}`): sets `archived_at = now()`, retires linked `project_profile_entries`, never hard-deletes.

### 3.2 Hybrid Retrieval, File-Proximity Boost, Link Expansion & Dispute Context

- **Endpoint:** `GET /v1/context` adds optional query param `files: list[str] = []` (repeatable `?files=src/a.py&files=src/b.py`, capped at 25 paths).
- **Scoring (`src/somnia/memory/ranking.py`):**
  - Preserve RRF (`k=60`, normalized so rank 1 in both vector + FTS = `1.0`) as the base relevance score.
  - **File-proximity boost:** when `files` is provided and `m.file_paths` overlaps `files` (exact path match: `+0.25`; same parent directory: `+0.10`, capped at `1.25` before clamping/ordering), matching code-anchored memories rise above generic repo notes.
  - **Staleness demotion:** if `m.stale_at is not None`, multiply score by `0.5` and set `stale_reason` on `ContextItem`.
  - **Pinned priority:** pinned repo/global memories are packed immediately after profile entries (before unpinned ranked memories) when relevant or when `query` is omitted at session start.
- **1-Hop Link Expansion (`retrieval.py`):**
  - Query `memory_conflicts` rows with `kind = 'coexist'` touching the selected top-k memory IDs; fetch active, non-expired linked neighbors not already in profile/top-k and pack them after primary memories if token budget remains (`source = 'linked_memory'`).
- **Dispute Transparency:**
  - Extend `ContextItem` with `disputed_against: str | None = None` (truncated to 200 chars of the withheld conflicting memory's content) so agents see `[DISPUTED vs: "..."]` and can verify against the actual codebase.

### 3.3 Git-Aware Staleness Verification

- **API:** `POST /v1/memories/check-staleness`
  - Input: `{ repo: str, branch: str, git_commit: str, existing_files: list[str], changed_since_commits?: dict[str, list[str]] }` (or client sends per-memory verdicts from local git: `{ repo, checks: [{ memory_id, status: 'verified' | 'stale', reason? }] }`).
  - Prefer **two-step thin protocol** so the server never needs git repo access:
    1. `GET /v1/memories/anchored?repo=<repo>&branch=<branch>` returns active memories with non-empty `file_paths` (`id, file_paths, git_commit, verified_at`).
    2. `somnia-agent verify` runs locally in `<100ms` using `git ls-files` and `git diff --name-only <git_commit>..HEAD -- <paths>`:
       - Any anchored path missing from `git ls-files` → `status = 'stale'`, `reason = 'file deleted or renamed: <path>'`.
       - Anchored path modified in git since `git_commit` (when `git_commit` is a valid ancestor) → `status = 'stale'`, `reason = 'file modified since <short_sha>: <path>'`.
       - All paths present and unchanged → `status = 'verified'`.
    3. Client posts verdicts to `POST /v1/memories/staleness`, updating `verified_at` or `stale_at` + `stale_reason` under RLS.
- **Hook integration:** `somnia-agent context` may trigger a non-blocking background `verify` at most once per checkout per 15 minutes (cached by `HEAD` SHA in local spool), never adding latency to `SessionStart`.

### 3.4 Full-CRUD MCP Server, CLI & Harness Parity

- **MCP tools (`agent/src/somnia_agent/mcp_server.py`):**
  - Keep existing: `search_memory(query, k=8, token_budget=1500, files=[])`, `continue_session(token_budget=2000)`, `status()`.
  - Add:
    - `remember(content, type='fact', scope='repo', pinned=False, file_paths=[], valid_days=None)` → calls `POST /v1/memories` with auto-detected `repo`, `branch`, and `git rev-parse HEAD`.
    - `forget(memory_id, reason='')` → calls `POST /v1/memories/{id}/forget`.
    - `pin_memory(memory_id, pinned=True)` → calls `PATCH /v1/memories/{id}`.
    - `report_stale(memory_id, reason)` → marks memory stale immediately when an agent catches outdated info while reading code.
- **`somnia-agent` CLI additions (`agent/src/somnia_agent/cli.py`):**
  - `somnia-agent remember <text> [--type ...] [--scope ...] [--file ...] [--pin] [--ttl-days N]`
  - `somnia-agent forget <memory_id>`
  - `somnia-agent verify` (runs local git staleness check and prints verified/stale counts)
  - `somnia-agent setup --harness <claude-code|codex|cursor|symphony|grok>` (idempotently writes/updates hook & MCP config for that harness)
  - `somnia-agent export-rules [--repo ...]` (renders project profile + pinned conventions as compact Markdown suitable for `CLAUDE.md` / `AGENTS.md` / `.cursor/rules/somnia.mdc`)
  - `somnia-agent import-markdown <path>` (parses bullet sections from `CLAUDE.md`, `AGENTS.md`, or Claude auto-memory `MEMORY.md` into `POST /v1/memories` with `--dry-run` support)
- **Harness parity:**
  - Add `plugins/cursor/` (MCP config + `.cursor/rules/somnia.mdc` template + README).
  - Upgrade `plugins/symphony/addons/somnia/addon.py` to expose `somnia_remember` and `somnia_search` alongside `somnia_resume`.

### 3.5 Dreaming Consolidation & Offline Eval Gate

- **Provenance preservation:** `SessionDigest` / `NewMemory` carry optional `file_paths` (derived from `files_touched` events in the session) and `git_commit` (from `sessions.git_ref`). Merging memories unions `file_paths` and keeps the newest `git_commit`.
- **Decay & staleness rules:**
  - `pinned = true` memories are **never decayed** and cannot be silently superseded by dreaming (if contradicted, dreaming must emit `flag` for human review).
  - Memories with `stale_at` older than `SOMNIA_STALE_ARCHIVE_DAYS` (default `30`) and `pinned = false` are auto-archived during dreaming with `archived_at = now()`.
- **Deterministic eval gate:**
  - Add `tests/integration/test_eval_gates.py` running `scripts/eval_retrieval.py` (offline `FakeEmbedder`) and scripted `scripts/eval_dream.py` against real Postgres + `pgvector`, asserting floor thresholds on `recall@5`, `MRR@10`, `wrong_repo_merges == 0`, and `wrong_user_merges == 0`.

### 3.6 Dashboard UX (`dashboard/`)

- Regenerate `dashboard/src/lib/api/schema.d.ts` via `npm run gen:api` after each API PR.
- **Memories table (`/memories`):** Add **Quick Add** dialog (`POST /v1/memories`), **Pinned** & **Stale** filter pills, pin toggle button, file-path chips, and expiry badge (`valid_until`).
- **Memory detail (`/memories/[id]`):** Show `file_paths`, `git_commit`, `verified_at`, `stale_reason` with one-click **Mark Verified** / **Archive** actions, plus **Linked Memories** list (`coexist` neighbors).

---

## 4. Local `pgvector` Instant E2E & Regression Test Harness

Every DB test runs against a **real PostgreSQL 17 + `pgvector` instance** (no SQLite mocks, no Supabase CLI required, zero external API keys).

### Verified Local Setup (Linux / Debian 13 Trixie — Zero Docker)

Verified on this development box (`PostgreSQL 17.12` + `pgvector 0.8.0-1`):

```bash
# Option A: Debian/Ubuntu native packages (verified on this box)
sudo apt-get update -qq
sudo apt-get install -y postgresql-17 postgresql-17-pgvector
sudo pg_ctlcluster 17 main start
sudo -u postgres psql -c "ALTER USER postgres WITH PASSWORD 'postgres';"

# Option B: Build pgvector from source (if distro package unavailable)
# sudo apt-get install -y postgresql-17 postgresql-server-dev-17 build-essential git
# git clone --branch v0.8.0 https://github.com/pgvector/pgvector.git /tmp/pgvector
# make -C /tmp/pgvector && sudo make -C /tmp/pgvector install

# Option C: Docker (macOS / CI)
# docker run -d --name somnia-pg -p 5432:5432 -e POSTGRES_PASSWORD=postgres pgvector/pgvector:pg17
```

### Running Tests & Verified Baseline

```bash
export SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
uv run pytest -q                  # Baseline verified: 136 passed in 22.93s
uv run ruff check . && uv run ruff format --check . && uv run mypy
(cd agent && uv run pytest -q)    # Baseline verified: 67 passed in 16.96s
```

### New Instant Full-Stack E2E Test (`tests/e2e/test_instant_e2e.py`)

Marked `@pytest.mark.instant` (`uv run pytest -m instant -v`, target `< 5s` wall-clock, zero API keys, real Postgres+`pgvector` + FastAPI `TestClient` + `FakeEmbedder` + scripted LLM):

1. **Hook spool → API ingest → worker index → dream → context handoff:** Spools realistic Claude Code hook payloads via `somnia_agent`, uploads to `/v1/sessions` + `/v1/sessions/{id}/events`, runs worker chunk/embed + dream, verifies `/v1/context` returns profile, checkpoint, and ranked memories within `token_budget`.
2. **Direct CRUD & bi-temporal lifecycle:** `POST /v1/memories` (with `pinned=True` and a short `valid_until` sibling) → secret redaction verified → expired row excluded from `/v1/context` → pinned row survives decay → `forget` archives without deleting.
3. **Git-aware provenance & staleness:** Seeds file-anchored memory → verifies file-proximity boost when `?files=` matches → posts stale verdict → confirms `0.5×` demotion and `[STALE: ...]` rendering.
4. **Cross-user RLS & grant isolation:** Second device/user cannot read, mutate, verify, or forget first user's memories; `scripts/check_deploy_grants.py` passes.
5. **AST codebase invariants:** Asserts zero `getattr`/`hasattr` calls across `src/` and `agent/src/`.

---

## 5. Phased PR Plan for `@Homi`

Ship in order. Every PR must be a regular ready-for-review PR against `main`, include exact test commands + output in the PR body, pass `ruff`, `mypy --strict`, real-Postgres `pytest`, and follow standing rules (no `getattr`/`hasattr`, top-of-file-only comments, no committed screenshots).

| PR | Branch | Scope | Target Files / Migrations | Acceptance Criteria |
| --- | --- | --- | --- | --- |
| **PR 1** | `feat/instant-e2e-and-health` | Remove 3 `getattr`/`hasattr` in `usage.py`; fix `TestDatabase` pytest warning; add `AGENTS.md`; add `@pytest.mark.instant` E2E harness + AST guard; document native Postgres+`pgvector` in `CONTRIBUTING.md`. | `src/somnia/memory/usage.py`, `tests/conftest.py`, `tests/e2e/test_instant_e2e.py`, `pyproject.toml`, `AGENTS.md`, `CONTRIBUTING.md` | `uv run pytest -m instant` `< 5s`; full suite `0 warnings`; `ruff` + `mypy --strict` + AST guard pass. |
| **PR 2** | `feat/memory-crud-bitemporal-pin` | Migration 18 (`procedure` type, `pinned`, `valid_from`, `valid_until`); `POST /v1/memories`, `POST /v1/memories/{id}/forget`; decay exemption for `pinned`; expiry filter in `candidates.py` & profile builder. | `supabase/migrations/20261226000018_*.sql`, `src/somnia/memory/models.py`, `src/somnia/memory/candidates.py`, `src/somnia/memory/curation.py`, `src/somnia/memory/dreaming.py`, `src/somnia/api/routes/curation.py`, `tests/integration/test_memory_crud.py` | Direct create/dedupe/supersede/forget/pin/expiry tested against real Postgres+`pgvector`; `check_deploy_grants.py` passes; instant E2E updated. |
| **PR 3** | `feat/git-provenance-staleness-links` | Migration 19 (`file_paths`, `git_commit`, `verified_at`, `stale_at`, `stale_reason` + GIN); `?files=` boost + stale demotion + 1-hop `coexist` link expansion + `disputed_against` in `retrieval.py`; `GET /v1/memories/anchored` + `POST /v1/memories/staleness`. | `supabase/migrations/20261226000019_*.sql`, `src/somnia/memory/candidates.py`, `src/somnia/memory/ranking.py`, `src/somnia/memory/retrieval.py`, `src/somnia/api/routes/retrieval.py`, `src/somnia/api/routes/curation.py`, `tests/integration/test_provenance_staleness.py` | File-boost ranking, stale penalty, 1-hop link packing, and dispute summary verified on real Postgres; `eval_retrieval.py` recall@5 does not regress. |
| **PR 4** | `feat/mcp-crud-cli-harness-parity` | Full-CRUD MCP (`remember`, `forget`, `pin_memory`, `report_stale`); CLI `remember`, `forget`, `verify`, `setup --harness`, `export-rules`, `import-markdown`; `plugins/cursor/`; Symphony addon `somnia_remember` + `somnia_search`. | `agent/src/somnia_agent/mcp_server.py`, `agent/src/somnia_agent/cli.py`, `agent/src/somnia_agent/api.py`, `agent/src/somnia_agent/verify.py`, `plugins/cursor/*`, `plugins/symphony/addons/somnia/addon.py`, `agent/tests/*` | All `agent` unit/fixture tests + MCP tool roundtrips + `verify` against a temp git repo pass; `ruff` + `mypy --strict` clean. |
| **PR 5** | `feat/dream-provenance-and-eval-gate` | Propagate `file_paths` & `git_commit` through pipeline + agent dreaming; protect `pinned` rows from silent supersede/decay; auto-archive expired/long-stale rows; add deterministic retrieval + dream eval regression test to CI. | `src/somnia/dream/*`, `src/somnia/memory/dreaming.py`, `src/somnia/memory/consolidate.py`, `tests/integration/test_eval_gates.py`, `.github/workflows/ci.yml` | Provenance merged across sessions; pinned rows protected; offline eval gate passes deterministically in CI. |
| **PR 6** | `feat/dashboard-memory-controls` | Regenerate OpenAPI types (`npm run gen:api`); Quick Add Memory dialog, Pin/Unpin toggle, Stale filter + Verify/Archive actions, file-path/commit provenance chips, `valid_until` badge, and Linked Memories view on `/memories/[id]`. | `dashboard/src/lib/api/schema.d.ts`, `dashboard/src/app/(dashboard)/memories/*`, `dashboard/src/components/*` | `npm run gen:api` diff clean; `npm run lint`, `typecheck`, `test`, and `build` all pass. |
