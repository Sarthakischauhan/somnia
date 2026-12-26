"""File-path provenance on memories: repo-relative POSIX paths, normalized and deduplicated."""

from collections.abc import Iterable

MAX_FILE_PATHS = 50


def normalize_file_paths(paths: Iterable[str]) -> list[str]:
    """Backslashes become '/', leading './' and '/' are dropped, '.' segments and empty
    segments collapse, and duplicates keep their first position. Paths that escape the repo
    ('..') or are absolute Windows paths are dropped."""
    seen: dict[str, None] = {}
    for raw in paths:
        path = raw.strip().replace("\\", "/")
        if not path or (len(path) > 1 and path[1] == ":"):
            continue
        parts = [p for p in path.split("/") if p not in ("", ".")]
        if not parts or ".." in parts:
            continue
        seen.setdefault("/".join(parts), None)
    return list(seen)[:MAX_FILE_PATHS]


def union_file_paths(existing: Iterable[str], added: Iterable[str]) -> list[str]:
    return normalize_file_paths([*existing, *added])
