"""Direct memory writes shared by the MCP tools and the CLI: remember, forget, pin, report stale.

Repo, branch and HEAD come from the working directory's git checkout.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from pydantic import JsonValue

from somnia_agent.api import SomniaClient, make_http
from somnia_agent.config import detect, detect_changed_files, load_config
from somnia_agent.context_format import render_context, render_fallback
from somnia_agent.memory_api import MemoryApi, StalenessCheckIn

HTTP_TIMEOUT = 10.0
NOT_CONFIGURED = "somnia is not configured on this device: run somnia-agent login."
MEMORY_TYPES = ("fact", "decision", "convention", "gotcha", "todo", "procedure")
MEMORY_SCOPES = ("global", "repo", "branch")


def remember(
    content: str,
    type: str = "fact",
    scope: str = "repo",
    pinned: bool = False,
    file_paths: Sequence[str] = (),
    valid_days: float | None = None,
    cwd: Path | None = None,
    *,
    cues: Sequence[str] = (),
    avoid_when: Sequence[str] = (),
    on_failure_only: bool = False,
) -> str:
    if type not in MEMORY_TYPES:
        return f"unknown memory type {type!r}; use one of {', '.join(MEMORY_TYPES)}"
    if scope not in MEMORY_SCOPES:
        return f"unknown memory scope {scope!r}; use one of {', '.join(MEMORY_SCOPES)}"
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    git = detect(cwd or Path.cwd())
    body: dict[str, JsonValue] = {
        "content": content,
        "type": type,
        "scope": scope,
        "pinned": pinned,
        "file_paths": list(file_paths),
        "cues": list(cues),
        "avoid_when": list(avoid_when),
        "on_failure_only": on_failure_only,
    }
    if scope != "global":
        body["repo"] = git.repo
    if scope == "branch":
        body["branch"] = git.branch
    if git.ref:
        body["git_commit"] = git.ref
    if valid_days is not None:
        if valid_days <= 0:
            return "valid_days must be positive"
        until = datetime.now(UTC) + timedelta(days=valid_days)
        body["valid_until"] = until.isoformat()
    try:
        with make_http(config, HTTP_TIMEOUT) as http:
            memory = MemoryApi(http).create_memory(body)
    except httpx.HTTPStatusError as error:
        return f"somnia rejected the memory ({error.response.status_code}): {error.response.text}"
    except httpx.HTTPError as error:
        return f"could not reach somnia ({error.__class__.__name__})"
    state = "pinned, " if memory.pinned else ""
    paths = f", files: {', '.join(memory.file_paths)}" if memory.file_paths else ""
    return f"remembered {memory.id} ({state}{memory.type}, {memory.scope}{paths})"


def forget(memory_id: str, reason: str = "") -> str:
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    try:
        with make_http(config, HTTP_TIMEOUT) as http:
            memory = MemoryApi(http).forget_memory(memory_id, reason or None)
    except httpx.HTTPStatusError as error:
        return f"somnia rejected the request ({error.response.status_code})"
    except httpx.HTTPError as error:
        return f"could not reach somnia ({error.__class__.__name__})"
    return f"forgot {memory.id} (archived, not deleted)"


def pin_memory(memory_id: str, pinned: bool = True) -> str:
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    try:
        with make_http(config, HTTP_TIMEOUT) as http:
            memory = MemoryApi(http).patch_memory(memory_id, {"pinned": pinned})
    except httpx.HTTPStatusError as error:
        return f"somnia rejected the request ({error.response.status_code})"
    except httpx.HTTPError as error:
        return f"could not reach somnia ({error.__class__.__name__})"
    return f"{'pinned' if memory.pinned else 'unpinned'} {memory.id}"


def report_stale(memory_id: str, reason: str, cwd: Path | None = None) -> str:
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    git = detect(cwd or Path.cwd())
    check = StalenessCheckIn(memory_id=memory_id, status="stale", reason=reason or None)
    try:
        with make_http(config, HTTP_TIMEOUT) as http:
            result = MemoryApi(http).report_staleness(git.repo, [check])
    except httpx.HTTPStatusError as error:
        return f"somnia rejected the request ({error.response.status_code})"
    except httpx.HTTPError as error:
        return f"could not reach somnia ({error.__class__.__name__})"
    if result.not_found or not result.updated:
        return f"memory {memory_id} was not found in {git.repo}"
    return f"marked {memory_id} stale: {result.updated[0].stale_reason}"


def recall_failure(
    error: str,
    files: Sequence[str] = (),
    branch: str | None = None,
    limit: int = 1,
    cwd: Path | None = None,
) -> str:
    """Query test-failure fallback repair procedures for ERROR."""
    config = load_config()
    if config is None:
        return NOT_CONFIGURED
    work_dir = cwd or Path.cwd()
    git = detect(work_dir)
    active_branch = branch or git.branch
    active_files = list(files) if files else detect_changed_files(work_dir)
    try:
        with make_http(config, HTTP_TIMEOUT) as http:
            result = SomniaClient(http).fallback_recall(
                git.repo,
                active_branch,
                error,
                files=active_files,
                limit=limit,
            )
    except httpx.HTTPStatusError as error_resp:
        return f"somnia rejected the request ({error_resp.response.status_code})"
    except httpx.HTTPError as err:
        return f"could not reach somnia ({err.__class__.__name__})"
    return render_fallback(result.memories) or (
        f"No matching repair procedure for {git.repo}@{active_branch}."
    )


def compact_context(
    cwd: Path | None = None,
    token_budget: int = 1200,
    k: int = 6,
    timeout_seconds: float = 2.0,
) -> str | None:
    """Fetch a compact post-compaction block of pinned, branch-scoped, and active-file memories."""
    config = load_config()
    if config is None:
        return None
    work_dir = cwd or Path.cwd()
    git = detect(work_dir)
    files = detect_changed_files(work_dir)
    with make_http(config, timeout_seconds) as http:
        context = SomniaClient(http).context(
            git.repo,
            git.branch,
            token_budget,
            k,
            None,
            checkpoint_first=True,
            files=files,
        )
    return render_context(context, checkpoint_first=True)
