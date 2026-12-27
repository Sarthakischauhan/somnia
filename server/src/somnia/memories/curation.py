"""Curation the dashboard needs beyond browsing: merging duplicates and finding them.

Merging never deletes: the merged memories are superseded by the kept one (through the
owner-checked somnia_merge_memories), which takes the highest confidence, the summed use
count and the union of their source sessions. The function locks every row it merges and
refuses to merge across scopes, repos or branches, so these rules hold for every caller.
"""

from uuid import UUID

from psycopg import errors
from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.database import Conn
from somnia.memories.manage import MemoryRecord, get_memory


class MemoryMerge(BaseModel):
    """Fold merge_ids into keep_id, optionally rewording the keeper."""

    keep_id: UUID
    merge_ids: list[UUID] = Field(min_length=1)
    content: str | None = Field(default=None, min_length=1)


class InvalidMergeError(ValueError):
    """The merge is not allowed: the keeper is among the merged memories, or they differ in
    scope, repo or branch (somnia_merge_memories errcode 22023)."""


class StaleMergeError(RuntimeError):
    """A memory behind a learning merge was archived or merged since it was listed."""


def merge_memory_rows(
    conn: Conn, keep_id: UUID, merge_ids: list[UUID], content: str | None, vector: str | None
) -> UUID | None:
    """Runs somnia_merge_memories. None when any memory is missing, not the caller's,
    superseded or archived; InvalidMergeError when the merge is not allowed."""
    try:
        row = conn.execute(
            "select public.somnia_merge_memories(%s, %s, %s, %s::extensions.vector)",
            (keep_id, merge_ids, content, vector),
        ).fetchone()
    except errors.InvalidParameterValue as exc:
        raise InvalidMergeError(str(exc)) from exc
    return None if row is None else row[0]


def merge_memories(conn: Conn, merge: MemoryMerge, vector: str | None) -> MemoryRecord | None:
    """None when any memory is missing, not the caller's, superseded or archived. vector is
    the embedding of merge.content (None keeps the keeper's wording and embedding)."""
    if merge_memory_rows(conn, merge.keep_id, merge.merge_ids, merge.content, vector) is None:
        return None
    return get_memory(conn, merge.keep_id)


class SimilarMemory(BaseModel):
    """An active memory that could be merged into the one asked about, with its cosine."""

    memory: MemoryRecord
    similarity: float


_SIMILAR_COLUMNS = (
    "m.id, m.type, m.scope, m.repo, m.branch, m.content, m.confidence, m.use_count,"
    " m.last_used_at, m.created_at, m.updated_at, m.archived_at, m.superseded_by,"
    " m.source_session_ids, m.pinned, m.valid_from, m.valid_until,"
    " m.file_paths, m.git_commit, m.verified_at, m.stale_at, m.stale_reason,"
    " m.cues, m.avoid_when, m.on_failure_only"
)


class _SimilarRow(MemoryRecord):
    similarity: float


def similar_memories(conn: Conn, memory_id: UUID, limit: int) -> list[SimilarMemory] | None:
    """The caller's closest active memories to one memory (exact cosine, RLS-scoped) that
    could be merged into it: the same scope, repo and branch, or any when it is global.
    None when the memory is not visible to the caller."""
    if get_memory(conn, memory_id) is None:
        return None
    with conn.cursor(row_factory=class_row(_SimilarRow)) as cur:
        cur.execute(
            "with target as materialized ("
            "  select embedding, scope, repo, branch from public.memories where id = %(id)s),"
            " scored as materialized ("
            "  select m.id, 1 - (m.embedding <=> t.embedding) as similarity"
            "  from public.memories m, target t"
            "  where m.id <> %(id)s and m.superseded_by is null and m.archived_at is null"
            "    and (t.scope = 'global' or (m.scope, m.repo, m.branch)"
            "      is not distinct from (t.scope, t.repo, t.branch)))"
            " select " + _SIMILAR_COLUMNS + ", s.similarity"
            " from scored s join public.memories m on m.id = s.id"
            " order by s.similarity desc, m.id limit %(limit)s",
            {"id": memory_id, "limit": limit},
        )
        rows = cur.fetchall()
    return [
        SimilarMemory(
            memory=MemoryRecord.model_validate(row, from_attributes=True), similarity=row.similarity
        )
        for row in rows
    ]
