"""A dream for one user in agent mode: brief, propose, review, apply, then decay and the
profile rebuild (classified by memory type, sections set by promote_to_learning)."""

import json
import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel

from somnia.config import DreamPolicy
from somnia.db.client import Conn
from somnia.dream.agent import AgentOutcome, DreamAgent
from somnia.dream.apply import apply_review, user_dream_lock
from somnia.dream.review import PendingSession, Review, review_plan
from somnia.dream.tools import DreamTools, MemoryBrief
from somnia.memory.dream_protection import archive_expired_and_stale
from somnia.memory.memory_store import decay_unused
from somnia.memory.models import Embedder, ProfileSection
from somnia.memory.profile_builder import SectionByType, profile_repos, rebuild_profile
from somnia.memory.run_log import DreamCounts
from somnia.memory.usage import flush_usage

log = logging.getLogger(__name__)


class Proposal(BaseModel):
    """What the agent proposed and how review judged it; nothing is written yet."""

    sessions: list[PendingSession]
    brief: str
    outcome: AgentOutcome
    review: Review


def pending_sessions(
    conn: Conn, user_id: UUID, repo: str | None, limit: int | None = None
) -> list[PendingSession]:
    """Sessions with undreamt events, oldest first, each with its newest undreamt event id
    right now; at most `limit` of them (the rest wait for the next dream)."""
    with conn.cursor(row_factory=class_row(PendingSession)) as cur:
        cur.execute(
            "select s.id, s.repo, s.branch, s.git_ref, max(e.id) as through_event_id"
            " from public.sessions s join public.events e on e.session_id = s.id"
            " where s.user_id = %s and not e.dreamed and (%s::text is null or s.repo = %s)"
            " group by s.id order by min(s.started_at), s.id limit %s",
            (user_id, repo, repo, limit),
        )
        return cur.fetchall()


def build_brief(
    conn: Conn, user_id: UUID, sessions: list[PendingSession], repo: str | None, limit: int
) -> str:
    """The agent's first message: sessions to dream, memories changed since the user's last
    successful dream (newest first), and the open conflict count, as JSON."""
    with conn.cursor(row_factory=class_row(MemoryBrief)) as cur:
        cur.execute(
            "select id, type, scope, repo, branch, content, confidence from public.memories"
            " where user_id = %(u)s and superseded_by is null and archived_at is null"
            " and (%(repo)s::text is null or repo = %(repo)s or scope = 'global')"
            " and updated_at >= coalesce((select max(started_at) from public.dream_runs"
            "   where user_id = %(u)s and status = 'succeeded'), '-infinity')"
            " order by updated_at desc, id limit %(limit)s",
            {"u": user_id, "repo": repo, "limit": limit},
        )
        memories = cur.fetchall()
    row = conn.execute(
        "select count(*) from public.memory_conflicts where user_id = %s and status = 'open'",
        (user_id,),
    ).fetchone()
    brief = {
        "sessions": [
            {"session_id": str(s.id), "repo": s.repo, "branch": s.branch} for s in sessions
        ],
        "changed_memories": [m.model_dump(mode="json") for m in memories],
        "open_conflicts": int(row[0]) if row else 0,
    }
    return (
        "Dream for this user. Read each session's evidence, then curate.\nBRIEF_JSON: "
        + json.dumps(brief)
    )


def propose(
    conn: Conn,
    agent: DreamAgent,
    embedder: Embedder,
    policy: DreamPolicy,
    user_id: UUID,
    repo: str | None,
) -> Proposal:
    """Brief, agent run and review. Read-only: this is all a dry run does."""
    sessions = pending_sessions(conn, user_id, repo, policy.agent_max_sessions)
    brief = build_brief(conn, user_id, sessions, repo, policy.agent_brief_memories)
    outcome = agent.propose(DreamTools(conn, user_id, embedder, repo), brief)
    review = review_plan(conn, user_id, outcome.plan, sessions, repo)
    return Proposal(sessions=sessions, brief=brief, outcome=outcome, review=review)


def dry_run(
    conn: Conn,
    agent: DreamAgent,
    embedder: Embedder,
    policy: DreamPolicy,
    user_id: UUID,
    repo: str | None,
) -> tuple[Proposal, Decimal]:
    """propose() plus the model cost it spent, which is recorded as the user's usage even
    when the run fails: a dry run writes nothing else."""
    try:
        proposal = propose(conn, agent, embedder, policy, user_id, repo)
    finally:
        cost = sum((call.cost_usd for call in agent.llm.calls), Decimal(0))
        flush_usage(conn, user_id, embedder, agent.llm)
    return proposal, cost


def dream_user_with_agent(
    conn: Conn,
    agent: DreamAgent,
    embedder: Embedder,
    policy: DreamPolicy,
    now: datetime,
    user_id: UUID,
    repo: str | None,
) -> tuple[DreamCounts, str | None]:
    """Returns the counts and an error. A run that hit a bound or answered with no usable
    plan applies nothing and leaves the events undreamt for the next dream. The user's dream
    lock is held from reading the pending sessions to the end, so a concurrent dream of the
    same user waits and then sees only what is still undreamt."""
    with user_dream_lock(conn, user_id):
        return _dream_locked(conn, agent, embedder, policy, now, user_id, repo)


def _dream_locked(
    conn: Conn,
    agent: DreamAgent,
    embedder: Embedder,
    policy: DreamPolicy,
    now: datetime,
    user_id: UUID,
    repo: str | None,
) -> tuple[DreamCounts, str | None]:
    if not pending_sessions(conn, user_id, repo, 1):
        # Nothing new (another dream may have just finished it): no model call.
        idle = DreamCounts(dream_mode="agent", agent_turns=0, agent_tool_calls=0, agent_tokens=0)
        idle.actions_applied = idle.actions_rejected = 0
        _decay_and_profile(conn, policy, now, user_id, repo, idle, [])
        return idle, None
    proposal = propose(conn, agent, embedder, policy, user_id, repo)
    outcome, review = proposal.outcome, proposal.review
    counts = DreamCounts(
        dream_mode="agent",
        agent_turns=outcome.usage.turns,
        agent_tool_calls=outcome.usage.tool_calls,
        agent_tokens=outcome.usage.total_tokens,
        actions_applied=0,
    )
    plan_error = next((r.reason for r in review.rejected if r.section == "plan"), None)
    error = outcome.error or (f"invalid plan: {plan_error}" if plan_error else None)
    for rejection in review.rejected:
        log.warning("dream entry rejected: %s", rejection.model_dump_json())
    if error is not None:
        counts.actions_rejected = len(review.rejected)
        counts.rejected_actions = review.rejected
        return counts, error
    late, sections = apply_review(
        conn,
        user_id,
        review,
        proposal.sessions,
        embedder,
        now,
        counts,
        policy.merge_confidence_boost,
    )
    counts.rejected_actions = [*review.rejected, *late]
    counts.actions_rejected = len(counts.rejected_actions)
    _decay_and_profile(conn, policy, now, user_id, repo, counts, sections)
    return counts, None


def _decay_and_profile(
    conn: Conn,
    policy: DreamPolicy,
    now: datetime,
    user_id: UUID,
    repo: str | None,
    counts: DreamCounts,
    sections: list[tuple[UUID, ProfileSection]],
) -> None:
    """Decay idle memories, rebuild the profiles, then set promoted learning sections."""
    with conn.transaction():
        archive_expired_and_stale(conn, user_id, now)
        counts.memories_decayed = decay_unused(
            conn, user_id, now, policy.decay_after_days, policy.decay_factor, policy.min_confidence
        )
        for profile_repo in [repo] if repo is not None else profile_repos(conn, user_id):
            counts.profile_entries_changed += rebuild_profile(
                conn, user_id, profile_repo, SectionByType(), now
            )
        for memory_id, section in sections:
            conn.execute(
                "update public.project_profile_entries set section = %s, updated_at = %s"
                " where user_id = %s and source_memory_id = %s and not section_pinned",
                (section, now, user_id, memory_id),
            )
