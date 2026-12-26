"""Repo code rule: no getattr / hasattr in the server or the agent CLI."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DIRS = (
    ROOT / "server" / "src" / "somnia",
    ROOT / "clients" / "agent" / "src" / "somnia_agent",
)
BANNED = frozenset({"getattr", "hasattr"})


def _banned_uses(path: Path) -> list[str]:
    """`path:line name` for every getattr/hasattr reference: a call, an alias, or a
    lookup through builtins."""
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        name: str | None = None
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        if name in BANNED and isinstance(node, ast.Name | ast.Attribute):
            found.append(f"{path.relative_to(ROOT)}:{node.lineno} {name}")
    return found


@pytest.mark.parametrize("source_dir", SOURCE_DIRS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_getattr_or_hasattr(source_dir: Path) -> None:
    files = sorted(source_dir.rglob("*.py"))
    assert files, f"no Python files under {source_dir}"
    violations = [use for path in files for use in _banned_uses(path)]
    assert violations == []
