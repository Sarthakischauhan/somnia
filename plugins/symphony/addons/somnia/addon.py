"""Pipe Symphony lifecycle events into the Somnia agent's redacted local spool.

Tools: somnia_resume, somnia_remember, somnia_search and somnia_recall_failure.
"""

import asyncio
import json
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import BoundedSemaphore

from core_harness import Tool
from core_harness.extensions import AddonEvent, CommandSpec, EventPayload, ExtensionAPI
from core_harness.timing import TERMINAL_RUN_EVENTS

_RESUME_TOOL = "somnia_resume"
_MEMORY_TOOLS = frozenset(
    {"somnia_resume", "somnia_remember", "somnia_search", "somnia_recall_failure"}
)
_MAX_PENDING = 32
_dispose: Callable[[], None] | None = None


def setup(api: ExtensionAPI) -> None:
    global _dispose
    cwd = Path.cwd()
    runs: dict[str, dict[str, object]] = {}
    worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="somnia-ingest")
    pending = BoundedSemaphore(_MAX_PENDING)

    def record(run_id: str, event: str, **fields: object) -> None:
        if not pending.acquire(blocking=False):
            return
        body = {"session_id": run_id, "cwd": str(cwd), "hook_event_name": event, **fields}
        try:
            job = worker.submit(_ingest, body)
        except RuntimeError:
            pending.release()
        else:
            job.add_done_callback(lambda _: pending.release())

    def on_event(event: str, payload: EventPayload) -> None:
        run_id = payload.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            return
        if event == AddonEvent.RUN_STARTED:
            if payload.get("parent_id") is None and (prompt := payload.get("prompt")):
                runs[run_id] = {}
                record(run_id, "UserPromptSubmit", prompt=prompt)
            return

        arguments = runs.get(run_id)
        if arguments is None:
            return
        if event in TERMINAL_RUN_EVENTS:
            del runs[run_id]
            if output := payload.get("output_text"):
                record(run_id, "Stop", last_assistant_message=output)
            return

        tool_name = payload.get("tool_name")
        call_id = payload.get("tool_call_id")
        if not isinstance(tool_name, str) or tool_name in _MEMORY_TOOLS:
            return
        if not isinstance(call_id, str):
            return
        if event == AddonEvent.TOOL_EXECUTION_STARTED:
            arguments[call_id] = payload.get("arguments")
        elif event == AddonEvent.TOOL_EXECUTION_COMPLETED:
            record(
                run_id,
                "PostToolUse",
                tool_name=tool_name,
                tool_input=arguments.pop(call_id, None),
                tool_response=payload.get("result", ""),
                tool_failed=payload.get("status") != "success",
            )

    async def resume() -> str:
        """Read the last Somnia handoff for this git checkout and verify it before using it."""
        return await asyncio.to_thread(_resume, cwd)

    async def resume_command(_argument: str) -> str:
        return await resume()

    async def remember(
        content: str,
        type: str = "fact",
        pinned: bool = False,
        file_paths: list[str] | None = None,
        cues: list[str] | None = None,
        avoid_when: list[str] | None = None,
        on_failure_only: bool = False,
    ) -> str:
        """Store a somnia memory for this repo, with optional cues and failure gating."""
        args = ["remember", content, "--type", type]
        if pinned:
            args.append("--pin")
        if on_failure_only:
            args.append("--on-failure-only")
        for path in file_paths or []:
            args.extend(["--file", path])
        for cue in cues or []:
            args.extend(["--cue", cue])
        for rule in avoid_when or []:
            args.extend(["--avoid-when", rule])
        return await asyncio.to_thread(_cli, args, cwd)

    async def recall_failure(
        error: str,
        files: list[str] | None = None,
        limit: int = 1,
    ) -> str:
        """Retrieve the top repair procedure after a test or command failure."""
        args = ["recall-failure", "--error", error, "--limit", str(limit)]
        for path in files or []:
            args.extend(["--file", path])
        return await asyncio.to_thread(_cli, args, cwd)

    async def search(query: str, files: list[str] | None = None) -> str:
        """Search somnia memory for this repo and branch. FILES boosts file-anchored memories."""
        return await asyncio.to_thread(_search, query, files or [], cwd)

    api.register_tool(Tool(resume, name=_RESUME_TOOL))
    api.register_tool(Tool(remember, name="somnia_remember"))
    api.register_tool(Tool(search, name="somnia_search"))
    api.register_tool(Tool(recall_failure, name="somnia_recall_failure"))
    api.register_command(
        CommandSpec("somnia-resume", "Show the last Somnia handoff", resume_command)
    )
    unsubscribe = [
        api.on(event, on_event)
        for event in (
            AddonEvent.RUN_STARTED,
            AddonEvent.TOOL_EXECUTION_STARTED,
            AddonEvent.TOOL_EXECUTION_COMPLETED,
            *sorted(TERMINAL_RUN_EVENTS),
        )
    ]

    def stop() -> None:
        for cancel in unsubscribe:
            cancel()
        runs.clear()
        worker.shutdown(wait=False)

    _dispose = stop


def dispose() -> None:
    global _dispose
    if _dispose is not None:
        _dispose()
        _dispose = None


def _ingest(body: dict[str, object]) -> None:
    try:
        subprocess.run(
            ["somnia-agent", "ingest", "--harness", "symphony"],
            input=json.dumps(body),
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired, TypeError, ValueError):
        return


def _cli(args: list[str], cwd: Path) -> str:
    try:
        result = subprocess.run(
            ["somnia-agent", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Somnia is unavailable. Check that somnia-agent is installed and reachable."
    return (result.stdout if result.returncode == 0 else result.stderr).strip()


def _search(query: str, files: list[str], cwd: Path) -> str:
    """Render /v1/context for QUERY through the installed somnia-agent package."""
    try:
        from somnia_agent.api import SomniaClient, make_http
        from somnia_agent.config import detect, load_config
        from somnia_agent.context_format import render_context
    except ImportError:
        return "Somnia is unavailable. Install somnia-agent in this environment."
    config = load_config()
    if config is None:
        return "somnia is not configured on this device: run somnia-agent login."
    git = detect(cwd)
    try:
        with make_http(config, 10.0) as http:
            context = SomniaClient(http).context(git.repo, git.branch, 1500, 8, query, files=files)
    except (OSError, ValueError, RuntimeError):
        return "Somnia is unavailable. Check that somnia-agent is installed and reachable."
    return render_context(context) or f"No somnia memory yet for {git.repo}@{git.branch}."


def _resume(cwd: Path) -> str:
    try:
        result = subprocess.run(
            ["somnia-agent", "resume", "--cwd", str(cwd)],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Somnia is unavailable. Check that somnia-agent is installed and reachable."
    return (result.stdout if result.returncode == 0 else result.stderr).strip()
