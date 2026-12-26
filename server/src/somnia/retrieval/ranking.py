"""Memory ranking: reciprocal rank fusion of vector and full-text ranks, plus
provenance, cue, branch proximity, and negative applicability scoring.

Relevance comes from two ranked lists over the caller's scope: cosine distance (semantic) and
ts_rank_cd over an english tsvector (exact terms, stemmed, stopwords ignored). Cosine and
ts_rank_cd live on unrelated scales, so they are fused by rank (RRF, Cormack et al. 2009, with
its standard k = 60) instead of by a weighted sum of raw scores, which would need per-corpus
calibration. The score is normalised so that first place in both lists is 1.0.
"""

import re
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from somnia.memories.cues import DEFAULT_BRANCHES
from somnia.memories.models import MemoryScope, MemoryType

RRF_K = 60
EXACT_PATH_BOOST = 0.25
PARENT_DIR_BOOST = 0.10
CUE_MATCH_BOOST = 0.20
ACTIVE_BRANCH_BOOST = 0.15
DEFAULT_BRANCH_BOOST = 0.05
MAX_BOOSTED_SCORE = 1.25
STALE_FACTOR = 0.5
AVOID_PENALTY_FACTOR = 0.15

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "when",
        "into",
        "your",
        "only",
        "not",
        "use",
        "using",
        "are",
        "was",
        "were",
        "has",
        "have",
        "can",
        "will",
        "should",
        "about",
        "after",
        "before",
        "during",
        "under",
        "over",
        "in",
        "on",
        "to",
        "of",
        "is",
        "it",
        "be",
        "by",
        "or",
        "as",
        "at",
    }
)


class MemoryCandidateRow(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    branch: str | None = None
    content: str
    confidence: float
    similarity: float
    vector_rank: int | None
    text_rank: int | None
    file_paths: list[str] = []
    stale_at: datetime | None = None
    stale_reason: str | None = None
    cues: list[str] = []
    avoid_when: list[str] = []
    on_failure_only: bool = False


class RankedMemory(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    branch: str | None = None
    content: str
    confidence: float
    similarity: float
    score: float
    stale_reason: str | None = None
    stale: bool = False
    cues: list[str] = []
    avoid_when: list[str] = []
    on_failure_only: bool = False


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
            branch=row.branch,
            content=row.content,
            confidence=row.confidence,
            similarity=max(row.similarity, 0.0),
            score=fused_relevance(row.vector_rank, row.text_rank),
            cues=list(row.cues),
            avoid_when=list(row.avoid_when),
            on_failure_only=row.on_failure_only,
        )
        for row in rows
    ]
    return sorted(ranked, key=lambda m: (-m.score, -m.confidence, m.id))


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def _content_tokens(text: str) -> frozenset[str]:
    return frozenset(tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS)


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


def cue_match_boost(cues: Sequence[str], query: str | None) -> float:
    """Up to +0.20 when a retrieval cue overlaps the query's content tokens."""
    if not cues or not query:
        return 0.0
    query_tokens = _content_tokens(query)
    if not query_tokens:
        return 0.0
    best_ratio = 0.0
    for cue in cues:
        cue_tokens = _content_tokens(cue)
        if not cue_tokens:
            continue
        overlap = len(cue_tokens & query_tokens)
        ratio = overlap / len(cue_tokens)
        if ratio >= 0.5 and ratio > best_ratio:
            best_ratio = ratio
    return CUE_MATCH_BOOST * best_ratio


def avoid_when_matches(avoid_when: Sequence[str], query: str | None) -> bool:
    """True when any negative applicability rule explicitly matches the query context."""
    if not avoid_when or not query:
        return False
    query_tokens = _content_tokens(query)
    if not query_tokens:
        return False
    for rule in avoid_when:
        rule_tokens = _content_tokens(rule)
        if not rule_tokens:
            continue
        overlap = len(rule_tokens & query_tokens)
        if len(rule_tokens) == 1 and overlap == 1:
            return True
        if len(rule_tokens) >= 2 and overlap >= 2 and (overlap / len(rule_tokens)) >= 0.5:
            return True
    return False


def branch_proximity_boost(memory_branch: str | None, request_branch: str | None) -> float:
    """+0.15 for an exact active feature-branch match, +0.05 on default branches, 0 otherwise."""
    if not memory_branch or not request_branch or memory_branch != request_branch:
        return 0.0
    if memory_branch in DEFAULT_BRANCHES:
        return DEFAULT_BRANCH_BOOST
    return ACTIVE_BRANCH_BOOST


def apply_provenance(
    ranked: Sequence[RankedMemory],
    rows: Sequence[MemoryCandidateRow],
    files: Sequence[str],
    *,
    query: str | None = None,
    branch: str | None = None,
    suppress_avoid: bool = True,
) -> list[RankedMemory]:
    """Applies file proximity, cue match, and branch proximity boosts (capped at 1.25),
    suppresses or demotes negative-applicability matches, halves stale scores, and re-sorts."""
    by_id = {row.id: row for row in rows}
    rescored: list[RankedMemory] = []
    for memory in ranked:
        row = by_id[memory.id]
        avoided = avoid_when_matches(row.avoid_when, query)
        if avoided and suppress_avoid:
            continue
        boost = (
            file_proximity_boost(row.file_paths, files)
            + cue_match_boost(row.cues, query)
            + branch_proximity_boost(row.branch, branch)
        )
        score = min(memory.score + boost, MAX_BOOSTED_SCORE)
        if avoided:
            score *= AVOID_PENALTY_FACTOR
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
