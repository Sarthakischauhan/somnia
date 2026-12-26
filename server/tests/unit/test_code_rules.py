"""Repo code rules: no getattr/hasattr and no mid-file comments in server or agent."""

import ast
import io
import re
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DIRS = (
    ROOT / "server" / "src" / "somnia",
    ROOT / "clients" / "agent" / "src" / "somnia_agent",
)
BANNED = frozenset({"getattr", "hasattr"})
DIRECTIVE_RE = re.compile(
    r"^#\s*(?:noqa|type:\s*ignore|pragma:|pyright:|fmt:|ruff:|mypy:)",
    re.IGNORECASE,
)


def _banned_uses(path: Path) -> list[str]:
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


def _midfile_comments(path: Path) -> list[str]:
    src = path.read_text(encoding="utf-8")
    tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    first_code_line = next(
        (
            tok.start[0]
            for tok in tokens
            if tok.type
            not in (
                tokenize.COMMENT,
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.ENCODING,
                tokenize.ENDMARKER,
            )
        ),
        None,
    )
    if first_code_line is None:
        return []
    return [
        f"{path.relative_to(ROOT)}:{tok.start[0]}"
        for tok in tokens
        if tok.type == tokenize.COMMENT
        and tok.start[0] >= first_code_line
        and not DIRECTIVE_RE.match(tok.string)
    ]


@pytest.mark.parametrize("source_dir", SOURCE_DIRS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_getattr_or_hasattr(source_dir: Path) -> None:
    files = sorted(source_dir.rglob("*.py"))
    assert files, f"no Python files under {source_dir}"
    violations = [use for path in files for use in _banned_uses(path)]
    assert violations == []


@pytest.mark.parametrize("source_dir", SOURCE_DIRS, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_midfile_comments(source_dir: Path) -> None:
    files = sorted(source_dir.rglob("*.py"))
    assert files, f"no Python files under {source_dir}"
    violations = [loc for path in files for loc in _midfile_comments(path)]
    assert violations == []
