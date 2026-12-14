"""Memory ranking: reciprocal rank fusion of vector and full-text ranks.

Relevance comes from two ranked lists over the caller's scope: cosine distance (semantic) and
ts_rank_cd over an english tsvector (exact terms, stemmed, stopwords ignored). Cosine and
ts_rank_cd live on unrelated scales, so they are fused by rank (RRF, Cormack et al. 2009, with
its standard k = 60) instead of by a weighted sum of raw scores, which would need per-corpus
calibration. The score is normalised so that first place in both lists is 1.0.

Nothing else scales it. Confidence and age used to multiply the score; on a rank-fused score
that is nearly flat between neighbouring ranks (rank 1 in one list is 0.50, rank 10 is 0.44) any
multiplier outweighs the rank difference, so a fresh weak match beat an old strong one. Staleness
is handled where it is decided: decay lowers confidence during dreaming, and the reconciler
supersedes outdated facts. Confidence only breaks exact ties.
"""

from collections.abc import Sequence
from uuid import UUID

from pydantic import BaseModel

from somnia.memory.models import MemoryScope, MemoryType

RRF_K = 60


class MemoryCandidateRow(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    confidence: float
    similarity: float
    vector_rank: int | None
    text_rank: int | None


class RankedMemory(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    confidence: float
    similarity: float
    score: float


def fused_relevance(vector_rank: int | None, text_rank: int | None) -> float:
    """RRF over the vector and full-text lists (1-based ranks, None = not in that list)."""
    total = sum(1.0 / (RRF_K + rank) for rank in (vector_rank, text_rank) if rank is not None)
    return total / (2.0 / (RRF_K + 1))


def rank_memories(rows: Sequence[MemoryCandidateRow]) -> list[RankedMemory]:
    """Candidates by fused score, best first; equal scores go to the more confident memory."""
    ranked = [
        RankedMemory(
            id=row.id,
            type=row.type,
            scope=row.scope,
            content=row.content,
            confidence=row.confidence,
            similarity=max(row.similarity, 0.0),
            score=fused_relevance(row.vector_rank, row.text_rank),
        )
        for row in rows
    ]
    return sorted(ranked, key=lambda m: (-m.score, -m.confidence, m.id))
