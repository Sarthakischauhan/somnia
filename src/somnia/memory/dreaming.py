"""Dream runs: per user, consolidate sessions and decay unused memories, logging one
dream_runs row per user so stats never mix across users.

With a DreamAgent (dream_mode=agent) each user gets one agent run instead of the pipeline's
per-session summarize and per-candidate reconcile calls (see somnia.dream)."""

import logging
from datetime import datetime
from uuid import UUID

from somnia.config import DreamPolicy
from somnia.db.client import Conn
from somnia.dream.agent import DreamAgent
from somnia.dream.run import dream_user_with_agent
from somnia.memory.consolidate import consolidate_session, sessions_needing_dream
from somnia.memory.dream_protection import archive_expired_and_stale
from somnia.memory.memory_store import decay_unused
from somnia.memory.models import Embedder, Llm
from somnia.memory.profile_builder import profile_repos, rebuild_profile
from somnia.memory.run_log import DreamCounts, finish_run, load_request, start_user_run
from somnia.memory.usage import flush_usage

log = logging.getLogger(__name__)


def dream_users(conn: Conn) -> list[UUID]:
    """Users with sessions to consolidate or active memories that may decay."""
    rows = conn.execute(
        "select s.user_id from public.sessions s where exists (select 1 from public.events e"
        "   where e.session_id = s.id and not e.dreamed)"
        " union select m.user_id from public.memories m"
        "   where m.superseded_by is null and m.archived_at is null"
        " order by 1"
    ).fetchall()
    return [UUID(str(r[0])) for r in rows]


def run_dream(
    conn: Conn,
    llm: Llm,
    embedder: Embedder,
    policy: DreamPolicy,
    now: datetime,
    *,
    trigger: str = "schedule",
    run_id: UUID | None = None,
    agent: DreamAgent | None = None,
) -> list[UUID]:
    """Requires the service connection (autocommit). `now` is the logical time used for
    decay. With `run_id` (a claimed request): a user-owned request is processed for that
    user in place; a global request fans out to per-user rows linked by parent_run_id.
    Returns the per-user dream_runs ids. `agent` set: agent mode for every user."""
    if run_id is not None:
        request = load_request(conn, run_id)
        if request.user_id is not None:
            _dream_for_user(
                conn, llm, embedder, policy, now, request.user_id, run_id, request.repo, agent
            )
            return [run_id]
        try:
            ids = _fan_out(conn, llm, embedder, policy, now, request.trigger, run_id, agent)
        except Exception as exc:
            finish_run(conn, run_id, DreamCounts(), type(exc).__name__, now)
            raise
        finish_run(conn, run_id, DreamCounts(), None, now)
        return ids
    return _fan_out(conn, llm, embedder, policy, now, trigger, None, agent)


def _fan_out(
    conn: Conn,
    llm: Llm,
    embedder: Embedder,
    policy: DreamPolicy,
    now: datetime,
    trigger: str,
    parent_run_id: UUID | None,
    agent: DreamAgent | None,
) -> list[UUID]:
    ids = []
    for user_id in dream_users(conn):
        user_run = start_user_run(conn, user_id, trigger, now, parent_run_id)
        _dream_for_user(conn, llm, embedder, policy, now, user_id, user_run, None, agent)
        ids.append(user_run)
    return ids


def _dream_for_user(
    conn: Conn,
    llm: Llm,
    embedder: Embedder,
    policy: DreamPolicy,
    now: datetime,
    user_id: UUID,
    run_id: UUID,
    repo: str | None,
    agent: DreamAgent | None,
) -> None:
    """`repo` set: an event-triggered run consolidates and re-profiles only that repo."""
    if agent is not None:
        try:
            counts, error = dream_user_with_agent(conn, agent, embedder, policy, now, user_id, repo)
        except Exception as exc:
            _charge_failed(conn, user_id, embedder, agent.llm)
            finish_run(conn, run_id, DreamCounts(dream_mode="agent"), type(exc).__name__, now)
            raise
        flush_usage(conn, user_id, embedder, agent.llm)
        finish_run(conn, run_id, counts, error, now)
        log.info(
            "dream run=%s user=%s mode=agent status=%s turns=%s tool_calls=%s tokens=%s"
            " applied=%s rejected=%s",
            run_id,
            user_id,
            error or "succeeded",
            counts.agent_turns,
            counts.agent_tool_calls,
            counts.agent_tokens,
            counts.actions_applied,
            counts.actions_rejected,
        )
        return
    counts = DreamCounts(dream_mode="pipeline")
    try:
        for session in sessions_needing_dream(conn, user_id, repo):
            with conn.transaction():
                # Serialize this user without retaining the lock during model calls.
                conn.execute(
                    "select pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(user_id),)
                )
                consolidate_session(conn, session, llm, embedder, policy, counts, now)
                flush_usage(conn, user_id, embedder, llm)
        with conn.transaction():
            archive_expired_and_stale(conn, user_id, now)
            counts.memories_decayed = decay_unused(
                conn,
                user_id,
                now,
                policy.decay_after_days,
                policy.decay_factor,
                policy.min_confidence,
            )
            for profile_repo in [repo] if repo is not None else profile_repos(conn, user_id):
                counts.profile_entries_changed += rebuild_profile(
                    conn, user_id, profile_repo, llm, now
                )
            flush_usage(conn, user_id, embedder, llm)
    except Exception as exc:
        _charge_failed(conn, user_id, embedder, llm)
        finish_run(conn, run_id, DreamCounts(dream_mode="pipeline"), type(exc).__name__, now)
        raise
    finish_run(conn, run_id, counts, None, now)


def _charge_failed(conn: Conn, user_id: UUID, embedder: Embedder, llm: object) -> None:
    """A failed dream still paid for the requests that succeeded before the failure, and
    its rolled-back transaction did not record them: charge them to this user now, in
    their own transaction, instead of leaving them for whichever user is flushed next."""
    try:
        with conn.transaction():
            flush_usage(conn, user_id, embedder, llm)
    except Exception:
        log.exception("dream usage for user=%s could not be recorded", user_id)
