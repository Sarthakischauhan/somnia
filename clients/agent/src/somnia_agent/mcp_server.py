"""Optional stdio MCP server: search_memory, status, continue_session, and memory CRUD.

Results come back as tool results (a user-turn suffix), wrapped as untrusted data.
"""

from collections.abc import Sequence
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from somnia_agent.api import SomniaClient, make_http
from somnia_agent.config import detect, load_config
from somnia_agent.context_format import UNTRUSTED_NOTE, render_context
from somnia_agent.memory_commands import (
    forget,
    pin_memory,
    recall_failure,
    remember,
    report_stale,
)
from somnia_agent.spool import acked_seq, read_events, read_meta, sessions_root

HTTP_TIMEOUT = 10.0
NOT_CONFIGURED = "somnia is not configured on this device: run `somnia-agent login`."


def _client_context(
    query: str | None,
    token_budget: int,
    k: int,
    *,
    with_checkpoint: bool,
    files: Sequence[str] | None = None,
) -> str:
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    git = detect(Path.cwd())
    with make_http(config, HTTP_TIMEOUT) as http:
        context = SomniaClient(http).context(
            git.repo,
            git.branch,
            token_budget,
            k,
            query,
            checkpoint_first=with_checkpoint,
            files=files,
        )
    if not with_checkpoint:
        context = context.model_copy(update={"checkpoint": None})
    rendered = render_context(context, checkpoint_first=with_checkpoint)
    return rendered or f"No somnia memory yet for {git.repo}@{git.branch}."


def search_memory(
    query: str, k: int = 8, token_budget: int = 1500, files: list[str] | None = None
) -> str:
    """Search somnia memory for this repo and branch (vector and full-text search).

    FILES lists repo-relative paths being worked on; memories anchored to them rank higher.
    """
    return _client_context(query, token_budget, k, with_checkpoint=False, files=files)


def remember_tool(
    content: str,
    type: str = "fact",
    scope: str = "repo",
    pinned: bool = False,
    file_paths: list[str] | None = None,
    valid_days: float | None = None,
    cues: list[str] | None = None,
    avoid_when: list[str] | None = None,
    on_failure_only: bool = False,
) -> str:
    """Store a memory for this repo, with optional cues, avoid_when rules, and failure gating."""
    return remember(
        content,
        type,
        scope,
        pinned,
        file_paths or [],
        valid_days,
        cues=cues or [],
        avoid_when=avoid_when or [],
        on_failure_only=on_failure_only,
    )


def recall_for_failure_tool(
    error: str,
    files: list[str] | None = None,
    branch: str | None = None,
    limit: int = 1,
) -> str:
    """Retrieve the top repair procedure after a test or command failure (default limit=1)."""
    return recall_failure(error, files or [], branch, limit)


def forget_tool(memory_id: str, reason: str = "") -> str:
    """Archive a memory (never deleted) and retire the profile entries it backs."""
    return forget(memory_id, reason)


def pin_memory_tool(memory_id: str, pinned: bool = True) -> str:
    """Pin a memory so it is packed first and never decays, or unpin it with pinned=false."""
    return pin_memory(memory_id, pinned)


def report_stale_tool(memory_id: str, reason: str) -> str:
    """Mark a memory stale when the code shows it is outdated."""
    return report_stale(memory_id, reason)


def continue_session(token_budget: int = 2000) -> str:
    """Latest checkpoint (goal, state, next steps, files) plus top memories for this branch."""
    return _client_context(None, token_budget, 10, with_checkpoint=True)


def status() -> str:
    """Upload state of local sessions for this working directory, and server-side status."""
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    cwd = str(Path.cwd())
    root = sessions_root()
    lines: list[str] = [f"api: {config.api_url}"]
    dirs = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime) if root.exists() else []
    for directory in dirs[-5:]:
        meta = read_meta(directory)
        if meta is None or meta.cwd != cwd:
            continue
        events = read_events(directory)
        pending = len([e for e in events if e.seq > acked_seq(directory)])
        line = f"{meta.harness} session {meta.harness_session_id}: {pending} event(s) pending"
        if meta.somnia_session_id is not None:
            with make_http(config, HTTP_TIMEOUT) as http:
                remote = SomniaClient(http).session_status(meta.somnia_session_id)
            line += (
                f"; somnia {remote.session.id} {remote.session.status},"
                f" {remote.unprocessed_events} not yet indexed"
            )
        lines.append(line)
    if len(lines) == 1:
        lines.append("no local sessions recorded for this directory")
    return "\n".join(lines)


def build_server() -> MCPServer:
    server = MCPServer("somnia", instructions=UNTRUSTED_NOTE)
    server.tool()(search_memory)
    server.tool()(continue_session)
    server.tool()(status)
    server.tool(name="remember")(remember_tool)
    server.tool(name="forget")(forget_tool)
    server.tool(name="pin_memory")(pin_memory_tool)
    server.tool(name="report_stale")(report_stale_tool)
    server.tool(name="recall_for_failure")(recall_for_failure_tool)
    return server


def run_mcp() -> int:
    build_server().run("stdio")
    return 0
