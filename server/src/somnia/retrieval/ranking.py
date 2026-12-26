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
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from somnia.memories.models import MemoryScope, MemoryType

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
    file_paths: list[str] = []
    stale_at: datetime | None = None
    stale_reason: str | None = None


class RankedMemory(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    confidence: float
    similarity: float
    score: float
    stale_reason: str | None = None
    stale: bool = False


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


EXACT_PATH_BOOST = 0.25
PARENT_DIR_BOOST = 0.10
MAX_BOOSTED_SCORE = 1.25
STALE_FACTOR = 0.5


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def file_proximity_boost(memory_paths: Sequence[str], files: Sequence[str]) -> float:
    """+0.25 when a memory is anchored to one of FILES, +0.10 when anchored to another file
    in the same directory, 0 otherwise."""
    if not memory_paths or not files:
        return 0.0
    if set(memory_paths) & set(files):
        return EXACT_PATH_BOOST
    if {_parent(p) for p in memory_paths} & {_parent(f) for f in files}:
        return PARENT_DIR_BOOST
    return 0.0


def apply_provenance(
    ranked: Sequence[RankedMemory],
    rows: Sequence[MemoryCandidateRow],
    files: Sequence[str],
) -> list[RankedMemory]:
    """Adds the file-proximity boost (capped at 1.25), halves stale memories' scores, and
    re-sorts. RANKED must come from rank_memories over ROWS."""
    by_id = {row.id: row for row in rows}
    rescored: list[RankedMemory] = []
    for memory in ranked:
        row = by_id[memory.id]
        score = min(memory.score + file_proximity_boost(row.file_paths, files), MAX_BOOSTED_SCORE)
        stale = row.stale_at is not None
        if stale:
            score *= STALE_FACTOR
        rescored.append(
            memory.model_copy(
                update={
                    "score": score,
                    "stale": stale,
                    "stale_reason": row.stale_reason if stale else None,
                }
            )
        )
    return sorted(rescored, key=lambda m: (-m.score, -m.confidence, m.id))
