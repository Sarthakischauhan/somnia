# somnia-agent (`clients/agent/`)

Local CLI, hook event spooler/uploader, and MCP server for coding agents. Never blocks the host harness when offline.

## Feature Map (`src/somnia_agent/`)

| Module | Responsibility |
| --- | --- |
| `cli.py` | Top-level CLI (`login`, `hook`, `flush`, `context`, `remember`, `forget`, `verify`, `setup`, `export-rules`, `import-markdown`, `mcp`) |
| `mcp_server.py` | Stdio MCP server exposing `search_memory`, `remember`, `forget`, `pin_memory`, `report_stale`, `get_project_profile` |
| `hooks.py`, `events.py`, `redaction.py` | Harness hook payload parsing (Claude Code, Codex, Grok), local secret redaction, non-blocking spooling |
| `spool.py`, `uploader.py` | Local JSONL spool queue, idempotent batch upload, ack tracking |
| `api.py`, `memory_api.py`, `context_format.py` | HTTP client for Somnia API and prompt-ready context formatting |
| `memory_commands.py`, `verify.py` | Direct memory CRUD commands and git-diff staleness verification |
| `setup_harness.py`, `rules.py` | One-command harness config installer (`setup --harness`), `export-rules`, `import-markdown` |
| `config.py` | Local device credentials & state path resolution |

## Local Commands

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -q
```
