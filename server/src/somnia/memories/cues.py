"""Retrieval cue and negative applicability normalization and embedding text helpers."""

from collections.abc import Sequence

MAX_PHRASES = 16
MAX_PHRASE_LEN = 200
DEFAULT_BRANCHES = frozenset({"main", "master"})


def normalize_phrases(
    phrases: Sequence[str],
    *,
    max_items: int = MAX_PHRASES,
    max_len: int = MAX_PHRASE_LEN,
) -> list[str]:
    """Strip, deduplicate case-insensitively while preserving order, and bound length."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in phrases:
        item = " ".join(raw.split())[:max_len].strip()
        if not item:
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(item)
        if len(cleaned) >= max_items:
            break
    return cleaned


def union_phrases(existing: Sequence[str], incoming: Sequence[str]) -> list[str]:
    return normalize_phrases([*existing, *incoming])


def embedding_text(content: str, cues: Sequence[str] = ()) -> str:
    """Fold retrieval cues into the text sent to the embedder without changing cue-less text."""
    normalized = normalize_phrases(cues)
    if not normalized:
        return content
    return f"{content}\nCues: {'; '.join(normalized)}"


def is_default_branch(branch: str | None) -> bool:
    return branch is None or branch.strip() == "" or branch in DEFAULT_BRANCHES
