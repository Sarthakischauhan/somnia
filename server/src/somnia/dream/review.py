"""Validate a dream plan against what the user owns, before anything is written.

Read-only and RLS-scoped (the same `user_transaction` the tools use), so a dry run can show
exactly which entries would apply and which would be rejected, and why. The merge and
conflict rules checked here are the ones the locked database paths enforce again at apply
time; checking first only turns a refusal into a readable rejection.
"""

from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.database import Conn, user_transaction
from somnia.dream.plan import (
    DreamAction,
    DreamPlan,
    FlagAction,
    LinkAction,
    MergeAction,
    NewMemory,
    PromoteAction,
    Rejection,
    SessionCheckpoint,
    SupersedeAction,
)
from somnia.memories.models import MemoryScope


class PendingSession(BaseModel):
    """A session with undreamt events, as of the start of the run (events after
    through_event_id arrived during the run and wait for the next dream)."""

    id: UUID
    repo: str
    branch: str
    git_ref: str | None
    through_event_id: int


class MemorySlot(BaseModel):
    """Where a referenced memory lives. id is None for a memory this plan creates."""

    id: UUID | None
    scope: MemoryScope
    repo: str | None
    branch: str | None


class Review(BaseModel):
    """The plan entries that may be applied, and every rejection (shape and review)."""

    new_memories: list[NewMemory] = Field(default_factory=list)
    checkpoints: list[SessionCheckpoint] = Field(default_factory=list)
    actions: list[tuple[int, DreamAction]] = Field(default_factory=list)
    rejected: list[Rejection] = Field(default_factory=list)


class _ActiveRow(BaseModel):
    id: UUID
    scope: MemoryScope
    repo: str | None
    branch: str | None


class _Evidence(BaseModel):
    memories: set[UUID]
    events: dict[int, UUID]  # event id -> session id
    conflicts: set[UUID]


def same_home(a: MemorySlot, b: MemorySlot) -> bool:
    """Same scope, repo and branch: the rule somnia_merge_memories applies to merged rows."""
    return (a.scope, a.repo, a.branch) == (b.scope, b.repo, b.branch)


def _slot_of_new(memory: NewMemory, session: PendingSession) -> MemorySlot:
    return MemorySlot(
        id=None,
        scope=memory.scope,
        repo=None if memory.scope == "global" else session.repo,
        branch=session.branch if memory.scope == "branch" else None,
    )


def _parse_evidence(ids: list[str]) -> tuple[set[UUID], set[int], set[UUID]] | None:
    memories: set[UUID] = set()
    events: set[int] = set()
    conflicts: set[UUID] = set()
    for item in ids:
        kind, _, value = item.partition(":")
        try:
            if kind == "memory":
                memories.add(UUID(value))
            elif kind == "event":
                events.add(int(value))
            elif kind == "conflict":
                conflicts.add(UUID(value))
            else:
                return None
        except ValueError:
            return None
    return memories, events, conflicts


def _load_evidence(conn: Conn, ids: list[str]) -> _Evidence:
    """The cited ids the user can see (RLS); unparseable ids are simply never visible."""
    memories: set[UUID] = set()
    events: set[int] = set()
    conflicts: set[UUID] = set()
    for item in ids:
        parsed = _parse_evidence([item])
        if parsed is not None:
            memories |= parsed[0]
            events |= parsed[1]
            conflicts |= parsed[2]
    seen_memories = conn.execute(
        "select id from public.memories where id = any(%s)", (list(memories),)
    ).fetchall()
    seen_events = conn.execute(
        "select id, session_id from public.events where id = any(%s)", (list(events),)
    ).fetchall()
    seen_conflicts = conn.execute(
        "select id from public.memory_conflicts where id = any(%s)", (list(conflicts),)
    ).fetchall()
    return _Evidence(
        memories={UUID(str(r[0])) for r in seen_memories},
        events={int(r[0]): UUID(str(r[1])) for r in seen_events},
        conflicts={UUID(str(r[0])) for r in seen_conflicts},
    )


def _evidence_problem(ids: list[str], seen: _Evidence) -> str | None:
    if not ids:
        return "uncited: no evidence ids"
    parsed = _parse_evidence(ids)
    if parsed is None:
        return "malformed evidence id"
    memories, events, conflicts = parsed
    if not memories <= seen.memories or not events <= seen.events.keys():
        return "evidence cites a memory or event the user does not own"
    if not conflicts <= seen.conflicts:
        return "evidence cites a conflict the user does not own"
    return None


def _refs(action: DreamAction) -> list[str]:
    """The memory refs (ids or new:<n>) an action touches, in order."""
    match action:
        case MergeAction():
            return [action.keep_id, *action.merge_ids]
        case SupersedeAction():
            return [action.old_id, action.new_id]
        case LinkAction():
            return [action.a_id, action.b_id]
        case PromoteAction():
            return [action.memory_id]
        case FlagAction():
            return [action.existing_id, action.candidate_id]


def _all_refs(plan: DreamPlan) -> set[UUID]:
    ids: set[UUID] = set()
    for ref in (ref for _, action in plan.actions for ref in _refs(action)):
        try:
            ids.add(UUID(ref))
        except ValueError:
            continue
    return ids


def _action_problem(action: DreamAction, slots: dict[str, MemorySlot]) -> str | None:
    """Why the action cannot apply, or None. slots maps every resolvable ref."""
    refs = _refs(action)
    unknown = [ref for ref in refs if ref not in slots]
    if unknown:
        return f"unknown or inactive memory {unknown[0]}"
    if len(set(refs)) != len(refs):
        return "a memory appears twice in one action"
    first, rest = slots[refs[0]], [slots[ref] for ref in refs[1:]]
    match action:
        case MergeAction():
            if first.scope != "global" and not all(same_home(first, slot) for slot in rest):
                return "cross-scope: merged memories must share scope, repo and branch"
        case SupersedeAction():
            replacement = rest[0]
            if replacement.scope != "global" and not same_home(first, replacement):
                return "cross-scope: a replacement must share scope, repo and branch"
        case LinkAction() | FlagAction():
            other = rest[0]
            if "global" not in (first.scope, other.scope) and first.repo != other.repo:
                return "cross-repo: only memories of one repo (or global) can be related"
        case PromoteAction():
            if first.scope == "global":
                return "a global memory is not a project learning"
    return None


def _outside_problem(action: DreamAction, outside: set[str], repo: str | None) -> str | None:
    if any(ref in outside for ref in _refs(action)):
        return f"out of scope: this dream covers repo {repo} and global memories only"
    return None


def review_plan(
    conn: Conn,
    user_id: UUID,
    plan: DreamPlan,
    sessions: list[PendingSession],
    repo: str | None = None,
) -> Review:
    """Splits the plan into entries that may apply and rejections. Runs read-only as the user.
    A repo-scoped run (repo set) may only act on that repo's memories and global ones."""
    by_session = {session.id: session for session in sessions}
    review = Review(rejected=list(plan.rejected))
    cited = [
        *(e for m in plan.new_memories for e in m.evidence),
        *(e for c in plan.checkpoints for e in c.evidence),
        *(e for _, a in plan.actions for e in a.evidence),
    ]
    with user_transaction(conn, user_id):
        conn.execute("set transaction read only")
        seen = _load_evidence(conn, cited)
        with conn.cursor(row_factory=class_row(_ActiveRow)) as cur:
            cur.execute(
                "select id, scope, repo, branch from public.memories where id = any(%s)"
                " and superseded_by is null and archived_at is null",
                (list(_all_refs(plan)),),
            )
            active = cur.fetchall()
    outside = {
        str(row.id)
        for row in active
        if repo is not None and row.scope != "global" and row.repo != repo
    }
    slots = {
        str(row.id): MemorySlot.model_validate(row, from_attributes=True)
        for row in active
        if str(row.id) not in outside
    }
    for index, memory in enumerate(plan.new_memories):
        session = by_session.get(memory.session_id)
        problem = (
            "session is not part of this dream"
            if session is None
            else "duplicate ref"
            if memory.ref in slots
            else _evidence_problem(memory.evidence, seen)
        )
        if problem is None and not any(
            seen.events.get(int(e.partition(":")[2])) == memory.session_id
            for e in memory.evidence
            if e.startswith("event:")
        ):
            problem = "uncited: no event of its session is cited"
        if problem is not None or session is None:
            review.rejected.append(
                Rejection(section="new_memories", index=index, kind="memory", reason=str(problem))
            )
            continue
        slots[memory.ref] = _slot_of_new(memory, session)
        review.new_memories.append(memory)
    checkpointed: set[UUID] = set()
    for index, checkpoint in enumerate(plan.checkpoints):
        problem = (
            "session is not part of this dream"
            if checkpoint.session_id not in by_session
            else "second checkpoint for one session"
            if checkpoint.session_id in checkpointed
            else None
        )
        if problem is not None:
            review.rejected.append(
                Rejection(section="checkpoints", index=index, kind="checkpoint", reason=problem)
            )
            continue
        checkpointed.add(checkpoint.session_id)
        review.checkpoints.append(checkpoint)
    for index, action in plan.actions:
        problem = (
            _evidence_problem(action.evidence, seen)
            or _outside_problem(action, outside, repo)
            or _action_problem(action, slots)
        )
        if problem is not None:
            review.rejected.append(
                Rejection(section="actions", index=index, kind=action.kind, reason=problem)
            )
            continue
        review.actions.append((index, action))
    return review
