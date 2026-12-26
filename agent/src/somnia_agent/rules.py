"""export-rules renders profile and pinned conventions as Markdown; import-markdown reads
bullet sections from CLAUDE.md, AGENTS.md or MEMORY.md into memories."""

import re
from pathlib import Path

import httpx
from pydantic import BaseModel, ConfigDict, JsonValue

from somnia_agent.memory_api import MemoryApi

RULES_START = "<!-- somnia-rules:start -->"
RULES_END = "<!-- somnia-rules:end -->"
_HEADING = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
MIN_BULLET_CHARS = 8
MAX_BULLET_CHARS = 2000


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class RuleMemory(_Lenient):
    content: str
    type: str
    pinned: bool = False
    scope: str = "repo"


class _Page(_Lenient):
    items: list[RuleMemory]


class _Entry(_Lenient):
    section: str
    content: str


class _Profile(_Lenient):
    entries: list[_Entry]


class MarkdownMemory(BaseModel):
    content: str
    type: str


def render_rules(http: httpx.Client, repo: str) -> str:
    profile_response = http.get("/v1/project-profile", params={"repo": repo})
    entries = (
        _Profile.model_validate(profile_response.json()).entries
        if profile_response.status_code == 200
        else []
    )
    memories_response = http.get("/v1/memories", params={"repo": repo, "limit": 200})
    memories_response.raise_for_status()
    pinned = [
        m
        for m in _Page.model_validate(memories_response.json()).items
        if m.pinned and m.type in {"convention", "decision", "procedure", "gotcha"}
    ]
    lines = [RULES_START, f"# somnia rules for {repo}", ""]
    if entries:
        lines.append("## Project profile")
        lines.extend(f"- {e.section}: {e.content}" for e in entries)
        lines.append("")
    if pinned:
        lines.append("## Pinned conventions")
        lines.extend(f"- {m.content}" for m in pinned)
        lines.append("")
    if not entries and not pinned:
        lines.extend(["No profile entries or pinned conventions yet.", ""])
    lines.append(RULES_END)
    return "\n".join(lines) + "\n"


def parse_markdown(text: str) -> list[MarkdownMemory]:
    """Bullets under a heading become memories. Headings naming conventions, decisions,
    gotchas or todos set the type; other bullets are facts. Duplicates are dropped."""
    section = ""
    seen: set[str] = set()
    found: list[MarkdownMemory] = []
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            section = heading.group(1).lower()
            continue
        bullet = _BULLET.match(line)
        if not bullet:
            continue
        content = bullet.group(1).strip()
        if not MIN_BULLET_CHARS <= len(content) <= MAX_BULLET_CHARS or content in seen:
            continue
        seen.add(content)
        kind = "fact"
        for word, memory_type in (
            ("convention", "convention"),
            ("decision", "decision"),
            ("gotcha", "gotcha"),
            ("todo", "todo"),
            ("procedure", "procedure"),
        ):
            if word in section:
                kind = memory_type
                break
        found.append(MarkdownMemory(content=content, type=kind))
    return found


def import_markdown(
    http: httpx.Client, path: Path, repo: str, branch: str, git_commit: str | None
) -> int:
    written = 0
    api = MemoryApi(http)
    for memory in parse_markdown(path.read_text(encoding="utf-8")):
        body: dict[str, JsonValue] = {
            "content": memory.content,
            "type": memory.type,
            "scope": "repo",
            "repo": repo,
        }
        if git_commit:
            body["git_commit"] = git_commit
        api.create_memory(body)
        written += 1
    return written
