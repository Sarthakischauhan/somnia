"""setup --harness, export-rules and import-markdown, hermetic with a temporary HOME."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from somnia_agent.rules import parse_markdown
from tests.fake_api import FakeApi

MARKDOWN = """# Project

Intro text that is not a bullet.

## Conventions
- Use uv run pytest for the test suite.
- Keep migrations additive and never delete rows.
- short

## Decisions
- Deploys go through fly.io from main only.

## Conventions
- Use uv run pytest for the test suite.
"""


def _run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    import os

    env = dict(os.environ)
    env["HOME"] = str(home)
    env.pop("CODEX_HOME", None)
    return subprocess.run(
        [sys.executable, "-m", "somnia_agent", *args],
        capture_output=True,
        text=True,
        cwd=cwd,
        env=env,
        timeout=15,
        check=False,
    )


@pytest.mark.parametrize("harness", ["claude", "claude-code", "codex", "grok", "cursor"])
def test_setup_is_idempotent(agent_env: dict[str, str], tmp_path: Path, harness: str) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    home.mkdir()
    project.mkdir()
    first = _run(["setup", "--harness", harness, "--project", str(project)], home, project)
    assert first.returncode == 0, first.stderr
    snapshot = {
        str(p.relative_to(tmp_path)): p.read_text() for p in tmp_path.rglob("*") if p.is_file()
    }
    assert snapshot
    second = _run(["setup", "--harness", harness, "--project", str(project)], home, project)
    assert second.returncode == 0, second.stderr
    assert "already set up" in second.stdout
    again = {
        str(p.relative_to(tmp_path)): p.read_text() for p in tmp_path.rglob("*") if p.is_file()
    }
    assert again == snapshot
    joined = "\n".join(snapshot.values())
    assert "somnia" in joined


def test_setup_preserves_existing_config(agent_env: dict[str, str], tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    (home / ".claude").mkdir(parents=True)
    project.mkdir()
    settings = home / ".claude" / "settings.json"
    settings.write_text(
        json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}})
    )
    done = _run(["setup", "--harness", "claude-code", "--project", str(project)], home, project)
    assert done.returncode == 0, done.stderr
    data = json.loads(settings.read_text())
    commands = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
    assert commands == ["other", "somnia-agent"]


def test_setup_symphony_reports_addon(agent_env: dict[str, str], tmp_path: Path) -> None:
    done = _run(["setup", "--harness", "symphony"], tmp_path, tmp_path)
    assert done.returncode == 0
    assert "plugins/symphony" in done.stdout


def test_parse_markdown_reads_bullet_sections() -> None:
    parsed = parse_markdown(MARKDOWN)
    assert [(m.type, m.content) for m in parsed] == [
        ("convention", "Use uv run pytest for the test suite."),
        ("convention", "Keep migrations additive and never delete rows."),
        ("decision", "Deploys go through fly.io from main only."),
    ]


def test_import_markdown_dry_run_and_import(fake_api: FakeApi, tmp_path: Path) -> None:
    path = tmp_path / "AGENTS.md"
    path.write_text(MARKDOWN)
    dry = _run(["import-markdown", str(path), "--dry-run"], tmp_path, tmp_path)
    assert dry.returncode == 0, dry.stderr
    assert "3 memories would be imported" in dry.stdout
    assert fake_api.state.memory_writes == []
    done = _run(["import-markdown", str(path)], tmp_path, tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "imported 3 memories"
    bodies = [body for _, path_, body in fake_api.state.memory_writes if path_ == "/v1/memories"]
    assert [b["type"] for b in bodies] == ["convention", "convention", "decision"]
    assert all(b["scope"] == "repo" for b in bodies)


def test_export_rules_renders_profile_and_pinned(fake_api: FakeApi, tmp_path: Path) -> None:
    fake_api.state.profile = {
        "repo": "acme/api",
        "entries": [{"section": "stack", "content": "FastAPI on Postgres"}],
    }
    fake_api.state.memories = {
        "items": [
            {"content": "Never commit secrets.", "type": "convention", "pinned": True},
            {"content": "Unpinned note.", "type": "fact", "pinned": False},
        ],
        "total": 2,
    }
    done = _run(["export-rules", "--repo", "acme/api"], tmp_path, tmp_path)
    assert done.returncode == 0, done.stderr
    assert "- stack: FastAPI on Postgres" in done.stdout
    assert "- Never commit secrets." in done.stdout
    assert "Unpinned note." not in done.stdout
