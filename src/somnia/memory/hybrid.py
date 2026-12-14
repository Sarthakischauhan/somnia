"""Hybrid retrieval: dreamt memories ranked together with not-yet-dreamt chunks.

Chunks make a session's new context searchable before the next dream. They are fused from
the same two ranked lists as memories and weighted below them (chunk_weight stands in for
confidence in the prior), and dropped when a candidate memory already says the same thing
(cosine >= dedupe_similarity). The same threshold drops a memory that restates a
higher-ranked memory, so near-duplicates never take two of the k slots.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from somnia.memory.candidates import ChunkCandidateRow
from somnia.memory.models import MemoryScope, MemoryType
from somnia.memory.ranking import RankedMemory, fused_relevance, prior, recency_factor


class ContextItem(BaseModel):
    source: Literal["memory", "chunk"]
    id: str
    type: MemoryType | None
    scope: MemoryScope | None
    content: str
    confidence: float
    similarity: float
    relevance: float
    recency: float
    score: float
    session_id: UUID | None
    disputed: bool = False


def memory_item(memory: RankedMemory, disputed: bool = False) -> ContextItem:
    return ContextItem(
        source="memory",
        id=str(memory.id),
        type=memory.type,
        scope=memory.scope,
        content=memory.content,
        confidence=memory.confidence,
        similarity=memory.similarity,
        relevance=memory.relevance,
        recency=memory.recency,
        score=memory.score,
        session_id=None,
        disputed=disputed,
    )


def chunk_items(
    rows: Sequence[ChunkCandidateRow],
    now: datetime,
    half_life_days: float,
    weight: float,
    dedupe_similarity: float,
) -> list[ContextItem]:
    items = []
    for row in rows:
        if row.memory_overlap >= dedupe_similarity:
            continue
        recency = recency_factor(row.created_at, now, half_life_days)
        relevance = fused_relevance(row.vector_rank, row.text_rank)
        items.append(
            ContextItem(
                source="chunk",
                id=f"chunk:{row.id}",
                type=None,
                scope=None,
                content=row.content,
                confidence=weight,
                similarity=max(row.similarity, 0.0),
                relevance=relevance,
                recency=recency,
                score=relevance * prior(weight, recency),
                session_id=row.session_id,
            )
        )
    return items


def _restates_kept(
    memory_id: UUID, kept: list[UUID], duplicate_pairs: frozenset[tuple[UUID, UUID]]
) -> bool:
    return any((min(memory_id, k), max(memory_id, k)) in duplicate_pairs for k in kept)


def merge_ranked(
    memories: Sequence[RankedMemory],
    chunks: Sequence[ContextItem],
    k: int,
    exclude_memory_ids: frozenset[UUID] = frozenset(),
    disputed_ids: frozenset[UUID] = frozenset(),
    duplicate_pairs: frozenset[tuple[UUID, UUID]] = frozenset(),
) -> list[ContextItem]:
    """Top-k across both sources. Memories already present as profile entries (or withheld
    by an open dispute) are skipped; the served side of an open dispute is marked; a memory
    whose (lower id, higher id) pair with a better-ranked kept memory is in duplicate_pairs
    is dropped."""
    candidates: list[tuple[ContextItem, RankedMemory | None]] = [
        (memory_item(m, m.id in disputed_ids), m)
        for m in memories
        if m.id not in exclude_memory_ids
    ]
    candidates.extend((chunk, None) for chunk in chunks)
    candidates.sort(key=lambda pair: (pair[0].score, pair[0].relevance), reverse=True)
    kept: list[UUID] = []
    selected: list[ContextItem] = []
    for item, memory in candidates:
        if len(selected) == k:
            break
        if memory is not None:
            if _restates_kept(memory.id, kept, duplicate_pairs):
                continue
            kept.append(memory.id)
        selected.append(item)
    return selected
