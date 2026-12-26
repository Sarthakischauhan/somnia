"""File-path and git-commit provenance written by dreaming.

A memory dreamt from a session is anchored to the files that session touched and to the
session's git ref. Merging unions file_paths and keeps the newest git_commit: the incoming
session's commit when it has one, otherwise the stored one.
"""

from collections.abc import Iterable, Sequence
from uuid import UUID

from somnia.database import Conn
from somnia.memories.provenance import normalize_file_paths, union_file_paths


def set_provenance(
    conn: Conn, memory_id: UUID, file_paths: Sequence[str], git_commit: str | None
) -> None:
    """Anchor a freshly inserted memory."""
    paths = normalize_file_paths(file_paths)
    if not paths and git_commit is None:
        return
    conn.execute(
        "update public.memories set file_paths = %s, git_commit = coalesce(%s, git_commit)"
        " where id = %s",
        (paths, git_commit, memory_id),
    )


def absorb_provenance(
    conn: Conn, memory_id: UUID, file_paths: Sequence[str], git_commit: str | None
) -> None:
    """Union FILE_PATHS into MEMORY_ID and take GIT_COMMIT when it is set."""
    row = conn.execute(
        "select file_paths from public.memories where id = %s for update", (memory_id,)
    ).fetchone()
    existing: list[str] = list(row[0]) if row else []
    conn.execute(
        "update public.memories set file_paths = %s, git_commit = coalesce(%s, git_commit)"
        " where id = %s",
        (union_file_paths(existing, file_paths), git_commit, memory_id),
    )


def merge_provenance(conn: Conn, keep_id: UUID, merged_ids: Iterable[UUID]) -> None:
    """After rows are merged into KEEP_ID, union their file_paths into it and, when the
    keeper has no git_commit, take the newest merged row's."""
    ids = [i for i in merged_ids if i != keep_id]
    if not ids:
        return
    keep = conn.execute(
        "select file_paths, git_commit from public.memories where id = %s for update", (keep_id,)
    ).fetchone()
    if keep is None:
        return
    rows = conn.execute(
        "select file_paths, git_commit from public.memories where id = any(%s)"
        " order by created_at desc, id",
        (ids,),
    ).fetchall()
    paths = list(keep[0])
    for row in rows:
        paths = union_file_paths(paths, list(row[0]))
    commit = keep[1] or next((row[1] for row in rows if row[1]), None)
    conn.execute(
        "update public.memories set file_paths = %s, git_commit = %s where id = %s",
        (paths, commit, keep_id),
    )


def session_files(conn: Conn, session_id: UUID, through_event_id: int | None = None) -> list[str]:
    """Normalized paths from the session's files_touched events (up to THROUGH_EVENT_ID)."""
    rows = conn.execute(
        "select payload->'paths' from public.events where session_id = %s"
        " and kind = 'files_touched' and (%s::bigint is null or id <= %s::bigint) order by seq",
        (session_id, through_event_id, through_event_id),
    ).fetchall()
    paths: list[str] = []
    for (value,) in rows:
        if isinstance(value, list):
            paths.extend(p for p in value if isinstance(p, str))
    return normalize_file_paths(paths)
