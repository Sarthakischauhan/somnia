"""Session-start context: project profile, then the latest open checkpoint, then the
pinned repo/global memories, then the top-k memories and undreamt chunks, packed under a
tiktoken budget in that priority order
(when something must go, the lowest-priority pieces are dropped first)."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from somnia.database import Conn
from somnia.memories.disputes import OpenDisputes, load_open_disputes
from somnia.memories.links import coexist_neighbors, disputed_against
from somnia.memories.models import Embedder
from somnia.memories.profile_context import (
    ProfileEntryOut,
    ProjectProfileOut,
    entry_text,
    load_profile,
)
from somnia.memories.tokenizer import TiktokenCounter, TokenEncoding
from somnia.retrieval.candidates import (
    memory_candidates,
    pinned_memories,
    text_query,
    undreamt_chunks,
)
from somnia.retrieval.hybrid import ContextItem, chunk_items, memory_item, merge_ranked
from somnia.retrieval.packing import pack_under_budget
from somnia.retrieval.ranking import apply_provenance, rank_memories
from somnia.sessions.continuity import latest_open_checkpoint
from somnia.sessions.models import CheckpointRecord
from somnia.sessions.tasks import OpenTask, open_tasks
from somnia.vectors import to_vector_literal


class ContextRequest(BaseModel):
    repo: str
    branch: str
    token_budget: int
    k: int
    query: str | None = None
    checkpoint_first: bool = False
    files: list[str] = []


class RetrievalWeights(BaseModel):
    candidate_pool: int
    chunk_weight: float
    dedupe_similarity: float


class SessionContext(BaseModel):
    profile: ProjectProfileOut | None
    checkpoint: CheckpointRecord | None
    open_tasks: list[OpenTask]
    memories: list[ContextItem]
    token_budget: int
    token_encoding: TokenEncoding
    tokens_used: int
    dropped: int


def checkpoint_text(checkpoint: CheckpointRecord) -> str:
    return "\n".join(
        [
            f"goal: {checkpoint.goal}",
            f"state: {checkpoint.state}",
            *(f"next: {s}" for s in checkpoint.next_steps),
        ]
    )


def _profile_entries(
    profile: ProjectProfileOut | None, disputes: OpenDisputes
) -> list[ProfileEntryOut]:
    """Drops entries backed by a withheld memory and marks the served side disputed."""
    entries = profile.entries if profile else []
    return [
        e.model_copy(update={"disputed": e.source_memory_id in disputes.disputed})
        for e in entries
        if e.source_memory_id is None or e.source_memory_id not in disputes.withheld
    ]


def build_session_context(
    conn: Conn,
    embedder: Embedder,
    request: ContextRequest,
    now: datetime,
    weights: RetrievalWeights,
    counter: TiktokenCounter,
) -> SessionContext:
    """Must run inside user_transaction (RLS scopes every query to the caller)."""
    profile = load_profile(conn, request.repo, now)
    checkpoint = latest_open_checkpoint(conn, request.repo, request.branch)
    query = request.query or (
        checkpoint_text(checkpoint) if checkpoint else f"{request.repo} {request.branch}"
    )
    vector = to_vector_literal(embedder.embed([query])[0])
    disputes = load_open_disputes(conn)
    tq = text_query(conn, query)
    memory_rows = [
        row
        for row in memory_candidates(
            conn, vector, tq, request.repo, request.branch, weights.candidate_pool, now
        )
        if row.id not in disputes.withheld
    ]
    chunk_rows = undreamt_chunks(
        conn,
        vector,
        tq,
        request.repo,
        request.branch,
        [m.id for m in memory_rows],
        weights.candidate_pool,
    )
    entries = _profile_entries(profile, disputes)
    checkpoint_cost = counter.count(checkpoint_text(checkpoint)) if checkpoint else 0
    reserve = (
        checkpoint_cost
        if request.checkpoint_first and checkpoint_cost <= request.token_budget
        else 0
    )
    packed_profile = pack_under_budget(
        entries, [entry_text(e) for e in entries], request.token_budget, counter, reserve
    )
    in_profile = frozenset(
        e.source_memory_id for e in packed_profile.items if e.source_memory_id is not None
    )
    ranked_memories = apply_provenance(
        rank_memories(memory_rows),
        memory_rows,
        request.files,
        query=request.query,
        branch=request.branch,
    )
    relevant = frozenset(m.id for m in ranked_memories)
    pinned_rows = pinned_memories(conn, request.repo, request.branch, now)
    pinned = [
        memory_item(m, m.id in disputes.disputed)
        for m in apply_provenance(
            rank_memories(pinned_rows),
            pinned_rows,
            request.files,
            query=request.query,
            branch=request.branch,
        )
        if m.id not in in_profile
        and m.id not in disputes.withheld
        and (request.query is None or m.id in relevant)
    ]
    pinned_ids = frozenset(UUID(item.id) for item in pinned)
    ranked = pinned + merge_ranked(
        ranked_memories,
        chunk_items(chunk_rows, weights.chunk_weight, weights.dedupe_similarity),
        request.k,
        in_profile | pinned_ids,
        disputes.disputed,
    )
    used = packed_profile.tokens_used
    dropped = packed_profile.dropped
    if checkpoint is not None and not reserve:
        if used + checkpoint_cost <= request.token_budget:
            used += checkpoint_cost
        else:
            checkpoint, dropped = None, dropped + 1
    packed_items = pack_under_budget(
        ranked, [i.content for i in ranked], request.token_budget, counter, used
    )
    served = frozenset(UUID(i.id) for i in packed_items.items if i.source == "memory")
    neighbor_rows = coexist_neighbors(
        conn,
        sorted(served | pinned_ids),
        request.repo,
        request.branch,
        now,
        served | pinned_ids | in_profile | disputes.withheld,
    )
    linked = [
        memory_item(m, m.id in disputes.disputed).model_copy(update={"source": "linked_memory"})
        for m in apply_provenance(
            rank_memories(neighbor_rows),
            neighbor_rows,
            request.files,
            query=request.query,
            branch=request.branch,
        )
    ]
    packed_links = pack_under_budget(
        linked,
        [i.content for i in linked],
        request.token_budget,
        counter,
        packed_items.tokens_used,
    )
    against = disputed_against(conn, disputes.against)
    final_items = [
        i.model_copy(update={"disputed_against": against.get(UUID(i.id))})
        if i.source != "chunk" and i.disputed
        else i
        for i in [*packed_items.items, *packed_links.items]
    ]
    used_memory_ids = [
        *in_profile,
        *(UUID(i.id) for i in final_items if i.source != "chunk"),
    ]
    if used_memory_ids:
        conn.execute(
            "update public.memories set last_used_at = %s, use_count = use_count + 1"
            " where id = any(%s)",
            (now, used_memory_ids),
        )
    return SessionContext(
        profile=(
            profile.model_copy(update={"entries": packed_profile.items})
            if profile is not None and packed_profile.items
            else None
        ),
        checkpoint=checkpoint,
        open_tasks=open_tasks(conn, request.repo, request.branch),
        memories=final_items,
        token_budget=request.token_budget,
        token_encoding=counter.encoding_name,
        tokens_used=packed_links.tokens_used,
        dropped=dropped + packed_items.dropped + packed_links.dropped,
    )
