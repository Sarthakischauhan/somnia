"""Test-failure fallback recall ("Memory in the Last Place", arXiv:2612.41406).

Default proactive retrieval excludes on_failure_only repair procedures so noisy past fixes
never regress first-try solves. When a test or command actually fails, this module queries
non-stale repair memories (skipping fault-only records that describe a symptom without an
actionable fix) and returns the top-1 highest-confidence match above min_score.
"""

import re
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from somnia.database import Conn
from somnia.memories.disputes import load_open_disputes
from somnia.memories.links import disputed_against
from somnia.memories.models import Embedder
from somnia.memories.provenance import normalize_file_paths
from somnia.retrieval.candidates import failure_repair_candidates, text_query
from somnia.retrieval.hybrid import ContextItem, memory_item
from somnia.retrieval.ranking import MAX_BOOSTED_SCORE, apply_provenance, rank_memories
from somnia.vectors import to_vector_literal

FAILURE_ONLY_BOOST = 0.10
_ACTION_RE = re.compile(
    r"(?:\b(?:fix|run|set|pass|add|remove|delete|use|replace|restart|upgrade|downgrade|"
    r"pin|export|install|clear|reset|rebuild|migrate|ensure|switch|patch|bump|disable|"
    r"enable|avoid|configure|update|change|increase|decrease|wrap|guard|retry|flush|"
    r"regenerate|sync|reinstall)\b|\x60[^\x60]+\x60|->|=>|\b1\.\s)",
    re.IGNORECASE,
)


class FallbackRecallRequest(BaseModel):
    repo: str = Field(min_length=1)
    branch: str = Field(min_length=1)
    error: str = Field(min_length=1)
    files: list[str] = Field(default_factory=list)
    limit: int = Field(default=1, ge=1, le=5)
    min_score: float = Field(default=0.25, ge=0.0, le=1.5)


class FallbackRecallResponse(BaseModel):
    memories: list[ContextItem]


def has_actionable_repair(content: str) -> bool:
    """True when content contains a concrete fix/action rather than a fault-only symptom note."""
    return bool(_ACTION_RE.search(content))


def recall_for_failure(
    conn: Conn,
    embedder: Embedder,
    request: FallbackRecallRequest,
    now: datetime,
    candidate_pool: int = 20,
) -> FallbackRecallResponse:
    """Return up to request.limit non-stale actionable repair memories above min_score."""
    files = normalize_file_paths(request.files)
    vector = to_vector_literal(embedder.embed([request.error])[0])
    tq = text_query(conn, request.error)
    disputes = load_open_disputes(conn)
    rows = [
        row
        for row in failure_repair_candidates(
            conn, vector, tq, request.repo, request.branch, candidate_pool, now
        )
        if row.id not in disputes.withheld and has_actionable_repair(row.content)
    ]
    if not rows:
        return FallbackRecallResponse(memories=[])
    ranked = apply_provenance(
        rank_memories(rows),
        rows,
        files,
        query=request.error,
        branch=request.branch,
        suppress_avoid=True,
    )
    boosted = sorted(
        [
            m.model_copy(
                update={
                    "score": min(
                        m.score + (FAILURE_ONLY_BOOST if m.on_failure_only else 0.0),
                        MAX_BOOSTED_SCORE,
                    )
                }
            )
            for m in ranked
        ],
        key=lambda m: (-m.score, -m.confidence, m.id),
    )
    kept = [m for m in boosted if m.score >= request.min_score][: request.limit]
    if not kept:
        return FallbackRecallResponse(memories=[])
    against = disputed_against(conn, disputes.against)
    items = [
        memory_item(m, m.id in disputes.disputed).model_copy(
            update={
                "disputed_against": against.get(m.id) if m.id in disputes.disputed else None,
            }
        )
        for m in kept
    ]
    conn.execute(
        "update public.memories set last_used_at = %s, use_count = use_count + 1"
        " where id = any(%s)",
        (now, [UUID(item.id) for item in items]),
    )
    return FallbackRecallResponse(memories=items)
