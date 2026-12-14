"""Curation the dashboard needs beyond browsing: merging duplicates and finding them.

Merging never deletes: the merged memories are superseded by the kept one (through the
owner-checked somnia_merge_memories), which takes the highest confidence, the summed use
count and the union of their source sessions.
"""

from uuid import UUID

from psycopg import errors
from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.db.client import Conn
from somnia.memory.manage import MemoryRecord, get_memory


class MemoryMerge(BaseModel):
    keep_id: UUID
    merge_ids: list[UUID] = Field(min_length=1)
    content: str | None = Field(default=None, min_length=1)


class InvalidMergeError(ValueError):
    """The keeper is among the merged memories (somnia_merge_memories errcode 22023)."""


def merge_memories(conn: Conn, merge: MemoryMerge, vector: str | None) -> MemoryRecord | None:
    """None when any memory is missing, not the caller's, superseded or archived. vector is
    the embedding of merge.content (None keeps the keeper's wording and embedding)."""
    try:
        row = conn.execute(
            "select public.somnia_merge_memories(%s, %s, %s, %s::extensions.vector)",
            (merge.keep_id, merge.merge_ids, merge.content, vector),
        ).fetchone()
    except errors.InvalidParameterValue as exc:
        raise InvalidMergeError(str(exc)) from exc
    if row is None or row[0] is None:
        return None
    return get_memory(conn, merge.keep_id)


class SimilarMemory(BaseModel):
    memory: MemoryRecord
    similarity: float


_SIMILAR_COLUMNS = (
    "m.id, m.type, m.scope, m.repo, m.branch, m.content, m.confidence, m.use_count,"
    " m.last_used_at, m.created_at, m.updated_at, m.archived_at, m.superseded_by,"
    " m.source_session_ids"
)


class _SimilarRow(MemoryRecord):
    similarity: float


def similar_memories(conn: Conn, memory_id: UUID, limit: int) -> list[SimilarMemory] | None:
    """The caller's closest active memories to one memory (exact cosine, RLS-scoped), the
    candidates for a merge. None when the memory is not visible to the caller."""
    if get_memory(conn, memory_id) is None:
        return None
    with conn.cursor(row_factory=class_row(_SimilarRow)) as cur:
        cur.execute(
            "with target as materialized (select embedding from public.memories where id = %(id)s),"
            " scored as materialized ("
            "  select m.id, 1 - (m.embedding <=> t.embedding) as similarity"
            "  from public.memories m, target t"
            "  where m.id <> %(id)s and m.superseded_by is null and m.archived_at is null)"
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
