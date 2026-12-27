"""Hybrid retrieval: dreamt memories ranked together with not-yet-dreamt chunks.

Chunks make a session's new context searchable before the next dream. They are fused from
the same two ranked lists as memories and weighted below them (their score is scaled by
chunk_weight), and dropped when a candidate memory already says the same thing (cosine >=
dedupe_similarity). Memories are never deduped against each other here: two active memories
that are close but distinct were kept apart by the dream reconciler, and retrieval serves both.
"""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from somnia.memories.models import MemoryScope, MemoryType
from somnia.retrieval.candidates import ChunkCandidateRow
from somnia.retrieval.ranking import RankedMemory, fused_relevance


class ContextItem(BaseModel):
    source: Literal["memory", "chunk", "linked_memory"]
    id: str
    type: MemoryType | None
    scope: MemoryScope | None
    branch: str | None = None
    content: str
    confidence: float
    similarity: float
    score: float
    session_id: UUID | None
    disputed: bool = False
    disputed_against: str | None = None
    stale_reason: str | None = None
    stale: bool = False
    cues: list[str] = []
    avoid_when: list[str] = []
    on_failure_only: bool = False


def memory_item(memory: RankedMemory, disputed: bool = False) -> ContextItem:
    return ContextItem(
        source="memory",
        id=str(memory.id),
        type=memory.type,
        scope=memory.scope,
        branch=memory.branch,
        content=memory.content,
        confidence=memory.confidence,
        similarity=memory.similarity,
        score=memory.score,
        session_id=None,
        disputed=disputed,
        stale=memory.stale,
        stale_reason=memory.stale_reason,
        cues=list(memory.cues),
        avoid_when=list(memory.avoid_when),
        on_failure_only=memory.on_failure_only,
    )


def chunk_items(
    rows: Sequence[ChunkCandidateRow], weight: float, dedupe_similarity: float
) -> list[ContextItem]:
    """Undreamt chunks as context items scored below memories (fused score x weight). A chunk
    a candidate memory already restates (cosine >= dedupe_similarity) is dropped."""
    return [
        ContextItem(
            source="chunk",
            id=f"chunk:{row.id}",
            type=None,
            scope=None,
            content=row.content,
            confidence=weight,
            similarity=max(row.similarity, 0.0),
            score=fused_relevance(row.vector_rank, row.text_rank) * weight,
            session_id=row.session_id,
        )
        for row in rows
        if row.memory_overlap < dedupe_similarity
    ]


def merge_ranked(
    memories: Sequence[RankedMemory],
    chunks: Sequence[ContextItem],
    k: int,
    exclude_memory_ids: frozenset[UUID] = frozenset(),
    disputed_ids: frozenset[UUID] = frozenset(),
) -> list[ContextItem]:
    """Top-k across both sources by score (memories first on ties). Memories already present
    as profile entries (or withheld by an open dispute) are skipped; the served side of an
    open dispute is marked."""
    items = [
        memory_item(m, m.id in disputed_ids) for m in memories if m.id not in exclude_memory_ids
    ]
    items.extend(chunks)
    return sorted(items, key=lambda item: -item.score)[:k]
