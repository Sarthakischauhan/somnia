"""Full-CRUD MCP tools: remember, forget, pin_memory, report_stale, and files on search_memory."""

import asyncio
import subprocess
from pathlib import Path

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent

from somnia_agent.api import SomniaClient, make_http
from somnia_agent.config import AgentConfig
from somnia_agent.mcp_server import build_server
from somnia_agent.memory_api import MemoryApi, StalenessCheckIn
from tests.conftest import DEVICE_TOKEN
from tests.fake_api import FakeApi

MEMORY_ID = "22222222-2222-2222-2222-222222222222"


def _call(server: MCPServer, name: str, arguments: dict[str, object]) -> str:
    result = asyncio.run(server.call_tool(name, arguments))
    assert isinstance(result, CallToolResult)
    return "\n".join(block.text for block in result.content if isinstance(block, TextContent))


def _git_repo(path: Path) -> str:
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        cwd=path,
        check=True,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True
    )
    return head.stdout.strip()


def test_mcp_server_exposes_crud_tools(fake_api: FakeApi) -> None:
    tools = asyncio.run(build_server().list_tools())
    assert sorted(t.name for t in tools) == [
        "continue_session",
        "forget",
        "pin_memory",
        "recall_for_failure",
        "remember",
        "report_stale",
        "search_memory",
        "status",
    ]


def test_remember_sends_repo_commit_and_files(
    fake_api: FakeApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "proj"
    head = _git_repo(repo)
    monkeypatch.chdir(repo)
    text = _call(
        build_server(),
        "remember",
        {
            "content": "deploys use fly",
            "type": "decision",
            "pinned": True,
            "file_paths": ["src/deploy.py"],
            "valid_days": 7,
        },
    )
    assert text.startswith("remembered ")
    ((method, path, body),) = fake_api.state.memory_writes
    assert (method, path) == ("POST", "/v1/memories")
    assert body["content"] == "deploys use fly"
    assert body["type"] == "decision"
    assert body["pinned"] is True
    assert body["repo"] == "proj"
    assert body["git_commit"] == head
    assert body["file_paths"] == ["src/deploy.py"]
    assert "branch" not in body
    assert isinstance(body["valid_until"], str)


def test_forget_pin_and_report_stale_roundtrip(fake_api: FakeApi) -> None:
    server = build_server()
    assert _call(server, "forget", {"memory_id": MEMORY_ID, "reason": "outdated"}) == (
        f"forgot {MEMORY_ID} (archived, not deleted)"
    )
    assert _call(server, "pin_memory", {"memory_id": MEMORY_ID}) == f"pinned {MEMORY_ID}"
    assert _call(server, "report_stale", {"memory_id": MEMORY_ID, "reason": "file deleted"}) == (
        f"marked {MEMORY_ID} stale: file deleted"
    )
    writes = [(m, p) for m, p, _ in fake_api.state.memory_writes]
    assert writes == [
        ("POST", f"/v1/memories/{MEMORY_ID}/forget"),
        ("PATCH", f"/v1/memories/{MEMORY_ID}"),
        ("POST", "/v1/memories/staleness"),
    ]
    assert fake_api.state.memory_writes[0][2] == {"reason": "outdated"}
    assert fake_api.state.memory_writes[1][2] == {"pinned": True}
    assert fake_api.state.memory_writes[2][2]["checks"] == [
        {"memory_id": MEMORY_ID, "status": "stale", "reason": "file deleted"}
    ]


def test_search_memory_passes_files(fake_api: FakeApi) -> None:
    _call(build_server(), "search_memory", {"query": "deploys", "files": ["src/a.py", "src/b.py"]})
    assert fake_api.state.context_queries[-1]["files"] == ["src/a.py", "src/b.py"]


def test_client_reads_anchored_memories_and_posts_verdicts(fake_api: FakeApi) -> None:
    fake_api.state.anchored = [
        {"id": MEMORY_ID, "file_paths": ["src/a.py"], "git_commit": "abc1234"}
    ]
    config = AgentConfig(api_url=fake_api.url, token=DEVICE_TOKEN)
    with make_http(config, 5.0) as http:
        anchored = MemoryApi(http).anchored_memories("acme/api", "main")
        result = MemoryApi(http).report_staleness(
            "acme/api", [StalenessCheckIn(memory_id=MEMORY_ID, status="verified")]
        )
        SomniaClient(http).context("acme/api", "main", 100, 5, None, files=["src/a.py"])
    assert [(m.id, m.file_paths, m.git_commit) for m in anchored] == [
        (MEMORY_ID, ["src/a.py"], "abc1234")
    ]
    assert [m.id for m in result.updated] == [MEMORY_ID]
    assert fake_api.state.context_queries[-1]["files"] == ["src/a.py"]
