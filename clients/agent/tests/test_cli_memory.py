"""somnia-agent remember, forget and verify against a fake API and a temporary git repo."""

import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import JsonValue

from somnia_agent.verify import VERIFY_INTERVAL_SECONDS, background_verify_due
from tests.conftest import run_cli
from tests.fake_api import FakeApi

MEMORY_ID = "33333333-3333-3333-3333-333333333333"
GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *GIT_ID, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _repo(path: Path) -> str:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    (path / "src").mkdir()
    (path / "src" / "a.py").write_text("a = 1\n")
    (path / "src" / "b.py").write_text("b = 1\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "init")
    return _git(path, "rev-parse", "HEAD")


def _anchor(commit: str | None, *paths: str) -> JsonValue:
    return {"id": MEMORY_ID, "file_paths": list(paths), "git_commit": commit}


def _verdict(api: FakeApi) -> Mapping[str, object]:
    writes = [w for w in api.state.memory_writes if w[1] == "/v1/memories/staleness"]
    checks = writes[-1][2]["checks"]
    assert isinstance(checks, list)
    assert len(checks) == 1
    check = checks[0]
    assert isinstance(check, dict)
    return check


def test_remember_and_forget_cli(
    fake_api: FakeApi, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "proj"
    head = _repo(repo)
    monkeypatch.chdir(repo)
    done = run_cli(
        ["remember", "deploys use fly", "--type", "decision", "--file", "src/a.py", "--pin"], b""
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith(b"remembered ")
    ((method, path, body),) = fake_api.state.memory_writes
    assert (method, path) == ("POST", "/v1/memories")
    assert body["content"] == "deploys use fly"
    assert body["type"] == "decision"
    assert body["pinned"] is True
    assert body["file_paths"] == ["src/a.py"]
    assert body["git_commit"] == head
    assert body["repo"] == "proj"

    forgotten = run_cli(["forget", MEMORY_ID], b"")
    assert forgotten.returncode == 0, forgotten.stderr
    assert forgotten.stdout.decode().strip() == f"forgot {MEMORY_ID} (archived, not deleted)"
    assert fake_api.state.memory_writes[-1][:2] == ("POST", f"/v1/memories/{MEMORY_ID}/forget")


def test_verify_marks_unchanged_anchors_verified(fake_api: FakeApi, tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    head = _repo(repo)
    fake_api.state.anchored = [_anchor(head, "src/a.py")]
    done = run_cli(["verify", "--cwd", str(repo)], b"")
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().strip() == "checked 1: 1 verified, 0 stale"
    assert _verdict(fake_api) == {"memory_id": MEMORY_ID, "status": "verified"}


def test_verify_marks_files_modified_since_the_commit_stale(
    fake_api: FakeApi, tmp_path: Path
) -> None:
    repo = tmp_path / "proj"
    head = _repo(repo)
    (repo / "src" / "a.py").write_text("a = 2\n")
    _git(repo, "commit", "-q", "-am", "change a")
    fake_api.state.anchored = [_anchor(head, "src/a.py")]
    done = run_cli(["verify", "--cwd", str(repo)], b"")
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().strip() == "checked 1: 0 verified, 1 stale"
    assert _verdict(fake_api) == {
        "memory_id": MEMORY_ID,
        "status": "stale",
        "reason": f"file modified since {head[:7]}: src/a.py",
    }


def test_verify_marks_deleted_or_renamed_files_stale(fake_api: FakeApi, tmp_path: Path) -> None:
    repo = tmp_path / "proj"
    head = _repo(repo)
    _git(repo, "mv", "src/b.py", "src/c.py")
    _git(repo, "commit", "-q", "-m", "rename b")
    fake_api.state.anchored = [_anchor(head, "src/b.py")]
    done = run_cli(["verify", "--cwd", str(repo)], b"")
    assert done.returncode == 0, done.stderr
    assert _verdict(fake_api) == {
        "memory_id": MEMORY_ID,
        "status": "stale",
        "reason": "file deleted or renamed: src/b.py",
    }


def test_background_verify_is_due_once_per_head_per_interval(
    agent_env: dict[str, str], tmp_path: Path
) -> None:
    repo = tmp_path / "proj"
    _repo(repo)
    assert background_verify_due(repo, now=1000.0)
    assert not background_verify_due(repo, now=1000.0 + VERIFY_INTERVAL_SECONDS - 1)
    assert background_verify_due(repo, now=1000.0 + VERIFY_INTERVAL_SECONDS)
    (repo / "src" / "a.py").write_text("a = 3\n")
    _git(repo, "commit", "-q", "-am", "new head")
    assert background_verify_due(repo, now=1000.0 + VERIFY_INTERVAL_SECONDS + 1)
