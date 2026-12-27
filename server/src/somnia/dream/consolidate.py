"""Consolidate one session's new events into a checkpoint and memories."""

from datetime import datetime
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel, JsonValue

from somnia.config import DreamPolicy
from somnia.database import Conn
from somnia.dream.protection import is_pinned
from somnia.dream.provenance import absorb_provenance, set_provenance
from somnia.ingestion.event_models import EVENT_ADAPTER, FilesTouchedEvent, GitRefEvent
from somnia.ingestion.event_text import render_event
from somnia.ingestion.redaction import redact_secrets
from somnia.memories.cues import embedding_text, normalize_phrases, union_phrases
from somnia.memories.models import Embedder, Llm, MemoryCandidate
from somnia.memories.provenance import union_file_paths
from somnia.memories.run_log import DreamCounts
from somnia.memories.store import (
    identical_active,
    insert_memory,
    merge_into,
    nearest_active,
    record_conflict,
    supersede,
    target_for,
)
from somnia.sessions.continuity import CheckpointDraft, create_checkpoint
from somnia.vectors import to_vector_literal


class SessionToDream(BaseModel):
    id: UUID
    user_id: UUID
    repo: str
    branch: str
    git_ref: str | None


class Provenance(BaseModel):
    """Files and commit a session's dreamt memories are anchored to."""

    file_paths: list[str]
    git_commit: str | None


class _RawEvent(BaseModel):
    id: int
    seq: int
    kind: str
    payload: dict[str, JsonValue]


def sessions_needing_dream(
    conn: Conn, user_id: UUID, repo: str | None = None
) -> list[SessionToDream]:
    """`repo` limits an event-triggered run to that repo; None means every repo."""
    with conn.cursor(row_factory=class_row(SessionToDream)) as cur:
        cur.execute(
            "select s.id, s.user_id, s.repo, s.branch, s.git_ref"
            " from public.sessions s where s.user_id = %s"
            " and (%s::text is null or s.repo = %s::text) and exists (select 1"
            "   from public.events e where e.session_id = s.id and not e.dreamed)"
            " order by s.started_at, s.id",
            (user_id, repo, repo),
        )
        return cur.fetchall()


def consolidate_session(
    conn: Conn,
    session: SessionToDream,
    llm: Llm,
    embedder: Embedder,
    policy: DreamPolicy,
    counts: DreamCounts,
    now: datetime,
) -> None:
    with conn.cursor(row_factory=class_row(_RawEvent)) as cur:
        cur.execute(
            "select id, seq, kind, payload from public.events where session_id = %s and not dreamed"
            " order by seq",
            (session.id,),
        )
        raw = cur.fetchall()
    if not raw:
        return
    events = [EVENT_ADAPTER.validate_python(r.model_dump(exclude={"id"})) for r in raw]
    transcript = redact_secrets("\n".join(render_event(e) for e in events)).text
    digest = llm.summarize_session(transcript)
    pushed = any(isinstance(e, GitRefEvent) and e.payload.pushed for e in events)
    create_checkpoint(
        conn,
        user_id=session.user_id,
        session_id=session.id,
        repo=session.repo,
        branch=session.branch,
        source="dream",
        draft=CheckpointDraft(
            goal=digest.goal or "(unknown)",
            state=digest.state or "(unknown)",
            next_steps=digest.next_steps,
            files_touched=digest.files_touched,
            git_ref=session.git_ref,
            pushed=pushed,
        ),
    )
    counts.checkpoints_created += 1
    touched = [path for e in events if isinstance(e, FilesTouchedEvent) for path in e.payload.paths]
    provenance = Provenance(
        file_paths=union_file_paths(touched, digest.files_touched), git_commit=session.git_ref
    )
    for candidate in digest.memories:
        _apply_candidate(conn, session, candidate, llm, embedder, policy, counts, now, provenance)
    conn.execute(
        "update public.events set dreamed = true where id = any(%s)", ([event.id for event in raw],)
    )
    conn.execute(
        "update public.sessions set dreamed_through_seq = greatest(dreamed_through_seq, %s)"
        " where id = (select id from public.sessions where id = %s"
        " for no key update skip locked)",
        (raw[-1].seq, session.id),
    )
    counts.sessions_processed += 1


def _apply_candidate(
    conn: Conn,
    session: SessionToDream,
    candidate: MemoryCandidate,
    llm: Llm,
    embedder: Embedder,
    policy: DreamPolicy,
    counts: DreamCounts,
    now: datetime,
    provenance: Provenance,
) -> None:
    content = redact_secrets(candidate.content).text
    cues = normalize_phrases([redact_secrets(c).text for c in candidate.cues])
    avoid_when = normalize_phrases([redact_secrets(a).text for a in candidate.avoid_when])
    cleaned = candidate.model_copy(update={"cues": cues, "avoid_when": avoid_when})
    target = target_for(cleaned, session.user_id, session.repo, session.branch)
    duplicate = identical_active(conn, target, cleaned, content)
    if duplicate is not None:
        stored = conn.execute(
            "select cues from public.memories where id = %s", (duplicate,)
        ).fetchone()
        old_cues = [str(item) for item in stored[0]] if stored is not None else []
        merged_cues = union_phrases(old_cues, cues)
        merged_vector = (
            to_vector_literal(embedder.embed([embedding_text(content, merged_cues)])[0])
            if merged_cues != old_cues
            else None
        )
        merge_into(
            conn,
            duplicate,
            content,
            merged_vector,
            cleaned.confidence,
            policy.merge_confidence_boost,
            session.id,
            now,
            cues=cues,
            avoid_when=avoid_when,
            on_failure_only=cleaned.on_failure_only,
        )
        absorb_provenance(conn, duplicate, provenance.file_paths, provenance.git_commit)
        counts.memories_merged += 1
        return
    vector = to_vector_literal(embedder.embed([embedding_text(content, cues)])[0])
    nearest = nearest_active(conn, target, candidate.scope, vector)
    if nearest is None or nearest.similarity < policy.similarity_threshold:
        new_id = insert_memory(conn, target, cleaned, content, vector, [session.id], now)
        set_provenance(conn, new_id, provenance.file_paths, provenance.git_commit)
        counts.memories_added += 1
        return
    decision = llm.reconcile(nearest.content, content, candidate.scope)
    if decision.action in ("merge", "supersede") and is_pinned(conn, nearest.id):
        decision = decision.model_copy(
            update={
                "action": "flag",
                "content": content,
                "rationale": f"pinned memory kept for review: {decision.rationale}",
            }
        )
    decided = redact_secrets(decision.content).text
    decided_vector = (
        vector
        if decided == content
        else to_vector_literal(embedder.embed([embedding_text(decided, cues)])[0])
    )
    if decision.action == "merge":
        stored = conn.execute(
            "select cues from public.memories where id = %s", (nearest.id,)
        ).fetchone()
        old_cues = [str(item) for item in stored[0]] if stored is not None else []
        merged_cues = union_phrases(old_cues, cues)
        if merged_cues != old_cues or decided != content:
            decided_vector = to_vector_literal(
                embedder.embed([embedding_text(decided, merged_cues)])[0]
            )
        merge_into(
            conn,
            nearest.id,
            decided,
            decided_vector,
            cleaned.confidence,
            policy.merge_confidence_boost,
            session.id,
            now,
            cues=cues,
            avoid_when=avoid_when,
            on_failure_only=cleaned.on_failure_only,
        )
        absorb_provenance(conn, nearest.id, provenance.file_paths, provenance.git_commit)
        counts.memories_merged += 1
        return
    if decision.action == "add":
        added = insert_memory(conn, target, cleaned, decided, decided_vector, [session.id], now)
        set_provenance(conn, added, provenance.file_paths, provenance.git_commit)
        counts.memories_added += 1
        return
    if decision.action == "supersede":
        new_id = supersede(
            conn, nearest.id, target, cleaned, decided, decided_vector, session.id, now
        )
        outcome = "superseded"
        counts.memories_superseded += 1
    elif decision.action == "coexist":
        narrowed = cleaned.model_copy(update={"scope": decision.narrowed_scope or cleaned.scope})
        narrow_target = target_for(narrowed, session.user_id, session.repo, session.branch)
        new_id = insert_memory(
            conn, narrow_target, narrowed, decided, decided_vector, [session.id], now
        )
        outcome = "coexist"
        counts.memories_coexisting += 1
    else:
        new_id = insert_memory(conn, target, cleaned, decided, decided_vector, [session.id], now)
        outcome = "flagged"
        counts.conflicts_flagged += 1
    set_provenance(conn, new_id, provenance.file_paths, provenance.git_commit)
    record_conflict(
        conn,
        user_id=session.user_id,
        repo=session.repo,
        existing_id=nearest.id,
        candidate_id=new_id,
        outcome=outcome,
        rationale=decision.rationale,
        session_id=session.id,
        now=now,
    )
