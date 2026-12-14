"""Memory ranking: reciprocal rank fusion of vector and full-text ranks, scaled by bounded
confidence and recency priors.

Relevance comes from two ranked lists over the caller's scope: cosine distance (semantic) and
ts_rank_cd over an english tsvector (exact terms, stemmed, stopwords ignored). Cosine and
ts_rank_cd live on unrelated scales, so they are fused by rank (RRF, Cormack et al. 2009, with
its standard k = 60) instead of by a weighted sum of raw scores, which would need per-corpus
calibration. The result is normalised so that first place in both lists is 1.0.

Confidence and recency are priors, not relevance: each maps into [PRIOR_FLOOR, 1] and the two
multiply, so together they can lower a result to at most a quarter of its relevance but can
never zero it out. Before this, score = similarity x confidence x recency let a 30-day
half-life erase old but still-true conventions and decisions (0.125 after 90 days).
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from somnia.memory.models import MemoryScope, MemoryType

RRF_K = 60
PRIOR_FLOOR = 0.5


class MemoryCandidateRow(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    confidence: float
    similarity: float
    created_at: datetime
    last_used_at: datetime | None
    vector_rank: int | None
    text_rank: int | None


class RankedMemory(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    confidence: float
    similarity: float
    relevance: float
    recency: float
    score: float


def recency_factor(last_activity: datetime, now: datetime, half_life_days: float) -> float:
    """Exponential decay: 1.0 now, 0.5 after one half-life."""
    age_days = max((now - last_activity).total_seconds(), 0.0) / 86400.0
    return float(0.5 ** (age_days / half_life_days))


def fused_relevance(vector_rank: int | None, text_rank: int | None) -> float:
    """RRF over the vector and full-text lists (1-based ranks, None = not in that list)."""
    total = sum(1.0 / (RRF_K + rank) for rank in (vector_rank, text_rank) if rank is not None)
    return total / (2.0 / (RRF_K + 1))


def prior(confidence: float, recency: float) -> float:
    def bounded(value: float) -> float:
        return PRIOR_FLOOR + (1.0 - PRIOR_FLOOR) * min(max(value, 0.0), 1.0)

    return bounded(confidence) * bounded(recency)


def rank_memories(
    rows: Sequence[MemoryCandidateRow], now: datetime, half_life_days: float
) -> list[RankedMemory]:
    ranked = []
    for row in rows:
        recency = recency_factor(row.last_used_at or row.created_at, now, half_life_days)
        relevance = fused_relevance(row.vector_rank, row.text_rank)
        ranked.append(
            RankedMemory(
                id=row.id,
                type=row.type,
                scope=row.scope,
                content=row.content,
                confidence=row.confidence,
                similarity=max(row.similarity, 0.0),
                relevance=relevance,
                recency=recency,
                score=relevance * prior(row.confidence, recency),
            )
        )
    return sorted(ranked, key=lambda m: (m.score, m.relevance), reverse=True)
