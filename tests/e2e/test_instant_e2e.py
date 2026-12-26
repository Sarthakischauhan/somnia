"""Instant full-stack E2E: somnia-agent hook spool -> API ingest -> worker index -> dream ->
/v1/context handoff, plus cross-user RLS and deploy-grant isolation, against real
PostgreSQL + pgvector with deterministic fake providers and no model API keys.

    SOMNIA_TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres \
      uv run pytest -m instant -v
"""

import json
import subprocess
import time
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from somnia_agent.api import SomniaClient
from somnia_agent.events import Harness, parse_hook
from somnia_agent.hooks import spool_hook
from somnia_agent.uploader import CHECKPOINT_MARKER, flush_all

from scripts.check_deploy_grants import find_violations
from somnia.config import WorkerSettings
from somnia.db.client import Conn
from somnia.worker import _tick
from tests.conftest import Device, TestDatabase, make_device
from tests.fixtures.providers import FakeEmbedder, FakeLlm

pytestmark = [pytest.mark.instant, pytest.mark.db]

BUDGET_S = 5.0
SECRET = "sk-bbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
MEMORY = "tests run with uv run pytest against local postgres"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=somnia", "-c", "user.email=somnia@example.invalid", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _checkout(tmp_path: Path) -> Path:
    repo = tmp_path / "api"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "remote", "add", "origin", "git@github.com:acme/api.git")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "init")
    return repo


def _hook(repo: Path, event: str, **fields: object) -> bytes:
    payload = {"session_id": "cc-e2e-1", "cwd": str(repo), "hook_event_name": event, **fields}
    return json.dumps(payload).encode()


def _spool_claude_code_session(repo: Path) -> Path:
    """Spool a realistic Claude Code session the way the plugin hooks do."""
    hooks = [
        _hook(repo, "UserPromptSubmit", prompt=f"Fix flaky tests. remember: {MEMORY}"),
        _hook(repo, "UserPromptSubmit", prompt=f"My key is {SECRET}; next: add CI"),
        _hook(
            repo,
            "PostToolUse",
            tool_name="Write",
            tool_input={"file_path": str(repo / "tests" / "test_api.py"), "content": "pass"},
            tool_response={"success": True},
        ),
        _hook(repo, "Stop", last_assistant_message="Stabilised the flaky tests."),
        _hook(repo, "PreCompact", trigger="auto"),
    ]
    directory = repo
    for raw in hooks:
        directory = spool_hook(parse_hook(Harness.CLAUDE_CODE, raw))
    (directory / CHECKPOINT_MARKER).write_text("PreCompact")
    return directory


def _worker_settings(database: TestDatabase) -> WorkerSettings:
    return WorkerSettings(service_database_url=SecretStr(database.service_url))


def test_hook_spool_to_context_handoff(
    client: TestClient,
    device: Device,
    service_conn: Conn,
    database: TestDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = time.monotonic()
    monkeypatch.setenv("SOMNIA_AGENT_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("SOMNIA_AGENT_NO_SPAWN", "1")
    repo = _checkout(tmp_path)
    _spool_claude_code_session(repo)

    client.headers.update(device.headers)
    assert flush_all(SomniaClient(client))
    session = service_conn.execute("select repo, branch from public.sessions").fetchall()
    assert session == [("acme/api", "main")]
    stored = json.dumps(
        service_conn.execute("select payload from public.events order by seq").fetchall()
    )
    assert SECRET not in stored

    settings = _worker_settings(database)
    embedder, llm = FakeEmbedder(), FakeLlm()
    ingested = _tick(service_conn, settings, llm, embedder, False)
    assert ingested is not None
    assert ingested > 0
    unindexed = service_conn.execute(
        "select count(*) from public.events where processed_at is null"
    ).fetchone()
    assert unindexed == (0,)
    chunks = service_conn.execute("select count(*) from public.chunks").fetchone()
    assert chunks is not None
    assert chunks[0] > 0

    requested = client.post("/v1/dream-runs")
    assert requested.status_code == 202, requested.text
    _tick(service_conn, settings, llm, embedder, False)
    runs = service_conn.execute(
        "select status, dream_mode from public.dream_runs where user_id = %s", (device.user_id,)
    ).fetchall()
    assert runs == [("succeeded", "pipeline")]
    memories = service_conn.execute(
        "select content from public.memories where superseded_by is null"
    ).fetchall()
    assert memories == [(MEMORY,)]

    response = client.get(
        "/v1/context",
        params={
            "repo": "acme/api",
            "branch": "main",
            "query": "how do tests run",
            "token_budget": 1500,
        },
    )
    assert response.status_code == 200, response.text
    context = response.json()
    assert context["token_budget"] == 1500
    assert context["tokens_used"] <= 1500
    assert context["profile"] is not None
    assert context["profile"]["entries"]
    assert context["checkpoint"] is not None
    profile_contents = [entry["content"] for entry in context["profile"]["entries"]]
    ranked_contents = [item["content"] for item in context["memories"]]
    assert MEMORY in profile_contents + ranked_contents
    assert SECRET not in response.text
    assert time.monotonic() - started < BUDGET_S


def test_other_users_cannot_read_or_dream_these_memories(
    client: TestClient,
    device: Device,
    service_conn: Conn,
    database: TestDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = time.monotonic()
    monkeypatch.setenv("SOMNIA_AGENT_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("SOMNIA_AGENT_NO_SPAWN", "1")
    repo = _checkout(tmp_path)
    _spool_claude_code_session(repo)
    owner = SomniaClient(client)
    client.headers.update(device.headers)
    assert flush_all(owner)
    settings = _worker_settings(database)
    _tick(service_conn, settings, FakeLlm(), FakeEmbedder(), True)
    session_id = service_conn.execute("select id from public.sessions").fetchone()
    assert session_id is not None

    other = make_device(service_conn, "other-laptop")
    params = {"repo": "acme/api", "branch": "main", "query": "tests"}
    seen = client.get("/v1/context", headers=other.headers, params=params)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["memories"] == []
    assert body["profile"] is None
    assert body["checkpoint"] is None
    status = client.get(f"/v1/sessions/{session_id[0]}/status", headers=other.headers)
    assert status.status_code == 404
    listed = client.get("/v1/memories", headers=other.headers)
    assert listed.status_code == 200, listed.text
    assert MEMORY not in listed.text

    with psycopg.connect(database.service_url, autocommit=True) as conn:
        assert find_violations(conn) == []
    assert time.monotonic() - started < BUDGET_S
