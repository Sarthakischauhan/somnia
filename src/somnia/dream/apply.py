"""Apply a reviewed dream plan (service connection, explicit user_id).

New memories and checkpoints are written first (new refs become ids), then each action runs
in its own transaction through the existing locked paths:

- merge: somnia_merge_memories as the user (owner check, id-ordered FOR UPDATE, active
  recheck, cross-scope refusal, conflict redirection).
- supersede / promote_to_learning: both rows locked FOR UPDATE in id order and rechecked,
  then a conflict row resolved through somnia_resolve_conflict (keep_candidate).
- link / flag: rows locked and rechecked, then record_conflict (coexist / flagged).

An action the database refuses (a row merged or archived meanwhile, a cross-scope merge)
is rejected and logged; nothing is applied silently. The caller holds `user_dream_lock`
from before it reads the pending sessions until apply ends, so two dreams of one user never
interleave; the session writes still recheck under row locks that the events are undreamt,
so a session another dream (or the pipeline) finished is skipped, not written twice.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from somnia.db.client import Conn, user_transaction
from somnia.db.vectors import to_vector_literal
from somnia.dream.plan import (
    DreamAction,
    FlagAction,
    LinkAction,
    MergeAction,
    PromoteAction,
    Rejection,
    SupersedeAction,
)
from somnia.dream.review import MemorySlot, PendingSession, Review, same_home
from somnia.ingestion.redaction import redact_secrets
from somnia.memory.conflicts import resolve_conflict
from somnia.memory.curation import InvalidMergeError, merge_memory_rows
from somnia.memory.dream_protection import is_pinned, pinned_among
from somnia.memory.dream_provenance import (
    absorb_provenance,
    merge_provenance,
    session_files,
    set_provenance,
)
from somnia.memory.memory_store import (
    identical_active,
    insert_memory,
    merge_into,
    record_conflict,
    target_for,
)
from somnia.memory.models import Embedder, MemoryCandidate, ProfileSection
from somnia.memory.run_log import DreamCounts
from somnia.sessions.continuity import CheckpointDraft, create_checkpoint

log = logging.getLogger(__name__)


class StaleActionError(RuntimeError):
    """A memory the action names was merged, superseded or archived since review."""


@contextmanager
def user_dream_lock(conn: Conn, user_id: UUID) -> Iterator[None]:
    """The user's session-level advisory lock (the key the pipeline's per-session
    transactions take too), held from reading the pending sessions to the end of apply."""
    conn.execute("select pg_advisory_lock(hashtextextended(%s, 0))", (str(user_id),))
    try:
        yield
    finally:
        conn.execute("select pg_advisory_unlock(hashtextextended(%s, 0))", (str(user_id),))


def _lock_active(conn: Conn, user_id: UUID, ids: list[UUID]) -> dict[UUID, MemorySlot]:
    """Locks the rows in id order and returns them; StaleActionError unless all are active."""
    rows = conn.execute(
        "select id, scope, repo, branch from public.memories where id = any(%s)"
        " and user_id = %s and superseded_by is null and archived_at is null"
        " order by id for update",
        (ids, user_id),
    ).fetchall()
    if len(rows) != len(set(ids)):
        raise StaleActionError("a memory was merged, superseded or archived meanwhile")
    return {
        UUID(str(r[0])): MemorySlot(id=UUID(str(r[0])), scope=r[1], repo=r[2], branch=r[3])
        for r in rows
    }


def _resolve(ref: str, new_ids: dict[str, UUID]) -> UUID:
    """A reviewed ref as a memory id: a `new:<n>` ref of this plan, or an existing id."""
    if not ref.startswith("new:"):
        return UUID(ref)
    if ref not in new_ids:
        raise StaleActionError(f"{ref} was not written: its session was already dreamt")
    return new_ids[ref]


def _replace_through_conflict(
    conn: Conn,
    user_id: UUID,
    old: UUID,
    new: UUID,
    repo: str | None,
    rationale: str,
    now: datetime,
) -> None:
    """old is superseded by new via an open conflict resolved keep_candidate, the same
    owner-checked function the dashboard resolves conflicts with."""
    conflict_id = record_conflict(
        conn,
        user_id=user_id,
        repo=repo,
        existing_id=old,
        candidate_id=new,
        outcome="flagged",
        rationale=f"dream agent: {rationale}",
        session_id=None,
        now=now,
    )
    with user_transaction(conn, user_id):
        if resolve_conflict(conn, conflict_id, "keep_candidate") is None:
            raise StaleActionError("conflict resolution found no conflict")


def _apply_action(
    conn: Conn,
    user_id: UUID,
    action: DreamAction,
    ids: dict[str, UUID],
    embedder: Embedder,
    now: datetime,
    counts: DreamCounts,
) -> tuple[UUID, ProfileSection] | None:
    """One action in one transaction. Returns a learning section to set after the rebuild."""
    with conn.transaction():
        match action:
            case MergeAction():
                keep = _resolve(action.keep_id, ids)
                # A new memory identical to an active one was absorbed by it when written.
                merged = [m for m in (_resolve(r, ids) for r in action.merge_ids) if m != keep]
                if not merged:
                    return None
                if pinned_among(conn, merged):
                    raise StaleActionError("a pinned memory is not merged away")
                if action.content is not None and is_pinned(conn, keep):
                    raise StaleActionError("a pinned memory's content is not rewritten by a merge")
                vector = (
                    None
                    if action.content is None
                    else to_vector_literal(embedder.embed([action.content])[0])
                )
                with user_transaction(conn, user_id):
                    kept = merge_memory_rows(conn, keep, merged, action.content, vector)
                if kept is None:
                    raise StaleActionError("a merged memory is no longer active")
                merge_provenance(conn, keep, merged)
                counts.memories_merged += len(merged)
            case SupersedeAction():
                old, new = _resolve(action.old_id, ids), _resolve(action.new_id, ids)
                rows = _lock_active(conn, user_id, [old, new])
                if is_pinned(conn, old):
                    record_conflict(
                        conn,
                        user_id=user_id,
                        repo=rows[old].repo,
                        existing_id=old,
                        candidate_id=new,
                        outcome="flagged",
                        rationale=f"dream agent: pinned memory kept for review: {action.rationale}",
                        session_id=None,
                        now=now,
                    )
                    counts.conflicts_flagged += 1
                    return None
                if rows[new].scope != "global" and not same_home(rows[old], rows[new]):
                    raise InvalidMergeError("a replacement must share scope, repo and branch")
                _replace_through_conflict(
                    conn, user_id, old, new, rows[old].repo, action.rationale or "superseded", now
                )
                counts.memories_superseded += 1
            case LinkAction() | FlagAction():
                a, b = (
                    (_resolve(action.a_id, ids), _resolve(action.b_id, ids))
                    if isinstance(action, LinkAction)
                    else (_resolve(action.existing_id, ids), _resolve(action.candidate_id, ids))
                )
                rows = _lock_active(conn, user_id, [a, b])
                repo = rows[a].repo or rows[b].repo
                if (
                    isinstance(action, FlagAction)
                    and conn.execute(
                        "select 1 from public.memory_conflicts where user_id = %s"
                        " and status = 'open'"
                        " and array[existing_memory_id, candidate_memory_id] @> %s::uuid[]",
                        (user_id, [a, b]),
                    ).fetchone()
                ):
                    raise StaleActionError("an open conflict already covers these memories")
                record_conflict(
                    conn,
                    user_id=user_id,
                    repo=repo,
                    existing_id=a,
                    candidate_id=b,
                    outcome="coexist" if isinstance(action, LinkAction) else "flagged",
                    rationale=action.rationale,
                    session_id=None,
                    now=now,
                )
                if isinstance(action, LinkAction):
                    counts.memories_coexisting += 1
                else:
                    counts.conflicts_flagged += 1
            case PromoteAction():
                memory_id = _resolve(action.memory_id, ids)
                slot = _lock_active(conn, user_id, [memory_id])[memory_id]
                if is_pinned(conn, memory_id):
                    raise StaleActionError("a pinned memory is not promoted away")
                if slot.scope == "branch":
                    memory_id = _lift_to_repo(conn, user_id, memory_id, now, action.rationale)
                return memory_id, action.section
    return None


def _lift_to_repo(conn: Conn, user_id: UUID, branch_id: UUID, now: datetime, why: str) -> UUID:
    row = conn.execute(
        "select type, repo, content, confidence, embedding::text, source_session_ids"
        " from public.memories where id = %s",
        (branch_id,),
    ).fetchone()
    if row is None:
        raise StaleActionError("memory vanished")
    candidate = MemoryCandidate(type=row[0], scope="repo", content=row[2], confidence=row[3])
    target = target_for(candidate, user_id, row[1], "")
    # The same learning promoted from two branches lifts to one repo memory, not two.
    existing = identical_active(conn, target, candidate, row[2])
    lifted = existing or insert_memory(conn, target, candidate, row[2], row[4], list(row[5]), now)
    merge_provenance(conn, lifted, [branch_id])
    _replace_through_conflict(
        conn, user_id, branch_id, lifted, row[1], why or "promoted to a project learning", now
    )
    return lifted


def apply_review(
    conn: Conn,
    user_id: UUID,
    review: Review,
    sessions: list[PendingSession],
    embedder: Embedder,
    now: datetime,
    counts: DreamCounts,
    merge_boost: float,
) -> tuple[list[Rejection], list[tuple[UUID, ProfileSection]]]:
    """Writes the reviewed plan; the caller holds `user_dream_lock`. Returns the rejections
    raised while applying and the learning sections to set once the profile is rebuilt."""
    by_session = {session.id: session for session in sessions}
    sections: list[tuple[UUID, ProfileSection]] = []
    counts.actions_applied = 0
    ids, rejected = _write_sessions(
        conn, user_id, review, by_session, embedder, now, counts, merge_boost
    )
    for index, action in review.actions:
        try:
            section = _apply_action(conn, user_id, action, ids, embedder, now, counts)
        except (StaleActionError, InvalidMergeError) as exc:
            rejected.append(
                Rejection(section="actions", index=index, kind=action.kind, reason=str(exc))
            )
            continue
        counts.actions_applied = (counts.actions_applied or 0) + 1
        if section is not None:
            sections.append(section)
    for rejection in rejected:
        log.warning("dream action rejected at apply: %s", rejection.model_dump_json())
    return rejected, sections


def _write_sessions(
    conn: Conn,
    user_id: UUID,
    review: Review,
    by_session: dict[UUID, PendingSession],
    embedder: Embedder,
    now: datetime,
    counts: DreamCounts,
    merge_boost: float,
) -> tuple[dict[str, UUID], list[Rejection]]:
    """New memories (identical active ones absorb the session instead), checkpoints, and the
    sessions' events marked dreamed, in one transaction. A session whose events are no longer
    undreamt (another run finished it) is skipped and its entries rejected. Returns
    ref -> memory id and those rejections."""
    ids: dict[str, UUID] = {}  # new:<n> ref -> memory id
    rejected: list[Rejection] = []
    contents = [redact_secrets(m.content).text for m in review.new_memories]
    vectors = embedder.embed(contents)
    with conn.transaction():
        live = _lock_undreamt(conn, list(by_session.values()))
        for index, (memory, content, vector) in enumerate(
            zip(review.new_memories, contents, vectors, strict=True)
        ):
            session = by_session[memory.session_id]
            if session.id not in live:
                rejected.append(_already_dreamt("new_memories", index, memory.type))
                continue
            candidate = MemoryCandidate(
                type=memory.type, scope=memory.scope, content=content, confidence=memory.confidence
            )
            target = target_for(candidate, user_id, session.repo, session.branch)
            duplicate = identical_active(conn, target, candidate, content)
            files = session_files(conn, session.id, session.through_event_id)
            if duplicate is not None:
                merge_into(
                    conn, duplicate, content, None, memory.confidence, merge_boost, session.id, now
                )
                absorb_provenance(conn, duplicate, files, session.git_ref)
                ids[memory.ref] = duplicate
                continue
            ids[memory.ref] = insert_memory(
                conn, target, candidate, content, to_vector_literal(vector), [session.id], now
            )
            set_provenance(conn, ids[memory.ref], files, session.git_ref)
            counts.memories_added += 1
        for index, checkpoint in enumerate(review.checkpoints):
            session = by_session[checkpoint.session_id]
            if session.id not in live:
                rejected.append(_already_dreamt("checkpoints", index, "checkpoint"))
                continue
            pushed = conn.execute(
                "select exists (select 1 from public.events where session_id = %s"
                " and id <= %s and kind = 'git_ref' and (payload->>'pushed')::boolean)",
                (session.id, session.through_event_id),
            ).fetchone()
            create_checkpoint(
                conn,
                user_id=user_id,
                session_id=session.id,
                repo=session.repo,
                branch=session.branch,
                source="dream",
                draft=CheckpointDraft(
                    goal=redact_secrets(checkpoint.goal).text,
                    state=redact_secrets(checkpoint.state).text,
                    next_steps=[redact_secrets(s).text for s in checkpoint.next_steps],
                    files_touched=checkpoint.files_touched,
                    git_ref=session.git_ref,
                    pushed=bool(pushed and pushed[0]),
                ),
            )
            counts.checkpoints_created += 1
        for session in by_session.values():
            if session.id not in live:
                continue
            conn.execute(
                "with done as (update public.events set dreamed = true where session_id = %s"
                " and id <= %s and not dreamed returning seq)"
                " update public.sessions set dreamed_through_seq = greatest(dreamed_through_seq,"
                " coalesce((select max(seq) from done), 0)) where id = %s",
                (session.id, session.through_event_id, session.id),
            )
            counts.sessions_processed += 1
    return ids, rejected


def _lock_undreamt(conn: Conn, sessions: list[PendingSession]) -> set[UUID]:
    """Locks the sessions' still-undreamt events up to each one's watermark and returns the
    sessions that have any; the others were dreamt by another run since they were read."""
    live: set[UUID] = set()
    for session in sessions:
        if conn.execute(
            "select id from public.events where session_id = %s and id <= %s and not dreamed"
            " order by id for update",
            (session.id, session.through_event_id),
        ).fetchall():
            live.add(session.id)
    return live


def _already_dreamt(
    section: Literal["checkpoints", "new_memories"], index: int, kind: str
) -> Rejection:
    return Rejection(
        section=section, index=index, kind=kind, reason="session already dreamt by another run"
    )
