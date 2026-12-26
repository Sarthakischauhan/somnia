"""Local git staleness check for file-anchored memories.

The server never reads the repository. This client lists anchored memories, checks each
anchor against git ls-files and git diff --name-only <git_commit>..HEAD, and posts the
verdicts to POST /v1/memories/staleness.
"""

import hashlib
import json
import subprocess
import time
from pathlib import Path

from pydantic import BaseModel

from somnia_agent.api import make_http
from somnia_agent.config import AgentConfig, detect, state_dir
from somnia_agent.memory_api import AnchoredMemoryOut, MemoryApi, StalenessCheckIn

GIT_TIMEOUT_SECONDS = 5.0
HTTP_TIMEOUT = 10.0
VERIFY_INTERVAL_SECONDS = 15 * 60
SHORT_SHA = 7


class VerifySummary(BaseModel):
    verified: int = 0
    stale: int = 0
    checked: int = 0
    not_found: int = 0


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _lines(done: subprocess.CompletedProcess[str] | None) -> set[str]:
    if done is None or done.returncode != 0:
        return set()
    return {line.strip() for line in done.stdout.splitlines() if line.strip()}


def _is_ancestor(cwd: Path, commit: str) -> bool:
    done = _git(cwd, "merge-base", "--is-ancestor", commit, "HEAD")
    return done is not None and done.returncode == 0


def judge(
    memory: AnchoredMemoryOut, tracked: set[str], changed: set[str] | None
) -> StalenessCheckIn:
    """STALE when an anchor is untracked, or changed since the memory's commit.
    CHANGED is None when the memory has no commit that is an ancestor of HEAD."""
    for path in memory.file_paths:
        if path not in tracked:
            return StalenessCheckIn(
                memory_id=memory.id,
                status="stale",
                reason=f"file deleted or renamed: {path}",
            )
    if changed is not None and memory.git_commit:
        for path in memory.file_paths:
            if path in changed:
                return StalenessCheckIn(
                    memory_id=memory.id,
                    status="stale",
                    reason=f"file modified since {memory.git_commit[:SHORT_SHA]}: {path}",
                )
    return StalenessCheckIn(memory_id=memory.id, status="verified")


def check_anchored(cwd: Path, memories: list[AnchoredMemoryOut]) -> list[StalenessCheckIn]:
    tracked = _lines(_git(cwd, "ls-files"))
    diffs: dict[str, set[str]] = {}
    checks: list[StalenessCheckIn] = []
    for memory in memories:
        changed: set[str] | None = None
        commit = memory.git_commit
        if commit and _is_ancestor(cwd, commit):
            if commit not in diffs:
                diffs[commit] = _lines(_git(cwd, "diff", "--name-only", f"{commit}..HEAD"))
            changed = diffs[commit]
        checks.append(judge(memory, tracked, changed))
    return checks


def verify(config: AgentConfig, cwd: Path) -> VerifySummary:
    git = detect(cwd)
    with make_http(config, HTTP_TIMEOUT) as http:
        api = MemoryApi(http)
        memories = api.anchored_memories(git.repo, git.branch)
        checks = check_anchored(cwd, memories)
        summary = VerifySummary(
            checked=len(checks),
            verified=sum(c.status == "verified" for c in checks),
            stale=sum(c.status == "stale" for c in checks),
        )
        if checks:
            result = api.report_staleness(git.repo, checks)
            summary.not_found = len(result.not_found)
    return summary


def _cache_path(cwd: Path) -> Path:
    top = _git(cwd, "rev-parse", "--show-toplevel")
    root = top.stdout.strip() if top is not None and top.returncode == 0 else str(cwd)
    key = hashlib.sha256(root.encode()).hexdigest()[:16]
    return state_dir() / "verify" / f"{key}.json"


def background_verify_due(cwd: Path, now: float | None = None) -> bool:
    """True when this checkout has not been verified at its current HEAD in the last 15 minutes."""
    head = _git(cwd, "rev-parse", "HEAD")
    if head is None or head.returncode != 0:
        return False
    sha = head.stdout.strip()
    path = _cache_path(cwd)
    moment = time.time() if now is None else now
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = None
    if (
        isinstance(cached, dict)
        and cached.get("head") == sha
        and isinstance(cached.get("at"), int | float)
        and moment - float(cached["at"]) < VERIFY_INTERVAL_SECONDS
    ):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"head": sha, "at": moment}), encoding="utf-8")
    return True


def spawn_background_verify(cwd: Path) -> None:
    """Start somnia-agent verify detached when due. Never waits and never raises."""
    try:
        if not background_verify_due(cwd):
            return
        subprocess.Popen(
            ["somnia-agent", "verify", "--cwd", str(cwd), "--quiet"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return
