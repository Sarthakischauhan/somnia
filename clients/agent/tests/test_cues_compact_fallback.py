"""CLI, MCP, hook, and formatter tests for cues, compact-context, and failure fallback recall."""

import asyncio
import json
from pathlib import Path

import pytest
from mcp.types import CallToolResult, TextContent

from somnia_agent.api import ContextOut, MemoryOut
from somnia_agent.context_format import render_context, render_fallback
from somnia_agent.mcp_server import build_server
from tests.conftest import run_cli
from tests.fake_api import FakeApi, context_body


def test_remember_cli_sends_cues_avoid_when_and_on_failure_only(
    fake_api: FakeApi, agent_env: dict[str, str]
) -> None:
    result = run_cli(
        [
            "remember",
            "Run uv sync --locked when pytest fails with ImportError",
            "--type",
            "procedure",
            "--cue",
            "pytest import error",
            "--avoid-when",
            "inside docker image",
            "--on-failure-only",
        ],
        b"",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.decode().startswith("remembered ")
    ((method, path, body),) = fake_api.state.memory_writes
    assert (method, path) == ("POST", "/v1/memories")
    assert body["type"] == "procedure"
    assert body["cues"] == ["pytest import error"]
    assert body["avoid_when"] == ["inside docker image"]
    assert body["on_failure_only"] is True


def test_recall_failure_cli_and_mcp_tool(fake_api: FakeApi, agent_env: dict[str, str]) -> None:
    fake_api.state.fallback_memories = [
        {
            "source": "memory",
            "id": "m-repair-1",
            "type": "procedure",
            "scope": "repo",
            "branch": None,
            "content": "Run uv sync --locked to rebuild the venv after lockfile drift.",
            "confidence": 0.92,
            "similarity": 0.88,
            "score": 0.95,
            "cues": ["ImportError in pytest"],
            "avoid_when": ["running in CI container"],
            "on_failure_only": True,
        }
    ]
    cli_res = run_cli(
        [
            "recall-failure",
            "--error",
            "ModuleNotFoundError: No module named psycopg",
            "--file",
            "server/tests/conftest.py",
        ],
        b"",
    )
    assert cli_res.returncode == 0, cli_res.stderr
    out = cli_res.stdout.decode()
    assert "uv sync --locked" in out
    assert "[AVOID WHEN: running in CI container]" in out
    assert "[CUES: ImportError in pytest]" in out

    mcp_res = asyncio.run(
        build_server().call_tool(
            "recall_for_failure",
            {"error": "ModuleNotFoundError: No module named psycopg", "limit": 1},
        )
    )
    assert isinstance(mcp_res, CallToolResult)
    text = "\n".join(b.text for b in mcp_res.content if isinstance(b, TextContent))
    assert "uv sync --locked" in text


def test_compact_context_hook_outputs_context_and_fails_open(
    fake_api: FakeApi,
    agent_env: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = json.dumps(
        {"session_id": "s1", "cwd": str(tmp_path), "hook_event_name": "SessionStart"}
    ).encode()
    ok = run_cli(
        ["compact-context", "--harness", "claude-code", "--token-budget", "1200"],
        payload,
    )
    assert ok.returncode == 0
    parsed = json.loads(ok.stdout.decode())
    assert "hookSpecificOutput" in parsed
    assert "SOMNIA_TEST_DATABASE_URL" in parsed["hookSpecificOutput"]["additionalContext"]

    monkeypatch.setenv("SOMNIA_API_URL", "http://127.0.0.1:9")
    fail_open = run_cli(
        ["compact-context", "--harness", "claude-code", "--timeout", "0.5"],
        payload,
    )
    assert fail_open.returncode == 0


def test_context_format_renders_branch_and_avoid_when() -> None:
    body = context_body()
    ctx = ContextOut.model_validate(body)
    item = MemoryOut(
        id="m-branch",
        type="procedure",
        scope="branch",
        branch="feat/pgvector",
        content="Use HNSW index for dream neighbor scans.",
        confidence=0.9,
        avoid_when=["RLS-scoped retrieval queries"],
    )
    rendered = render_context(ctx.model_copy(update={"memories": [item]}))
    assert rendered is not None
    assert "branch=feat/pgvector" in rendered
    assert "[AVOID WHEN: RLS-scoped retrieval queries]" in rendered
    assert render_fallback([]) is None
