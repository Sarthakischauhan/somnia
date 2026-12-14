"""dream_runs history, manual trigger and schedule status (RLS-scoped)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel, StringConstraints

from somnia.db.client import Conn

_COLUMNS = (
    "id, user_id, trigger, status, requested_at, started_at, finished_at, sessions_processed,"
    " checkpoints_created, memories_added, memories_merged, memories_superseded,"
    " memories_decayed, error, parent_run_id, logical_now, repo, coalesced,"
    " conflicts_flagged, memories_coexisting, profile_entries_changed, dream_mode,"
    " agent_turns, agent_tool_calls, agent_tokens, actions_applied, actions_rejected"
)


class DreamRunRecord(BaseModel):
    id: UUID
    user_id: UUID | None
    trigger: Literal["schedule", "pg_cron", "manual", "session_end", "idle", "chunk_threshold"]
    status: Literal["requested", "running", "succeeded", "failed"]
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    sessions_processed: int
    checkpoints_created: int
    memories_added: int
    memories_merged: int
    memories_superseded: int
    memories_decayed: int
    error: str | None
    parent_run_id: UUID | None
    logical_now: datetime | None
    repo: str | None
    coalesced: int
    conflicts_flagged: int
    memories_coexisting: int
    profile_entries_changed: int
    dream_mode: Literal["pipeline", "agent"] | None
    agent_turns: int | None
    agent_tool_calls: int | None
    agent_tokens: int | None
    actions_applied: int | None
    actions_rejected: int | None


class DreamSchedule(BaseModel):
    pg_cron_schedule: str | None
    worker_interval_s: float
    last_run: DreamRunRecord | None
    last_success_at: datetime | None
    pending_requests: int


class DreamRunPage(BaseModel):
    """One page of dream runs, newest first, and the total number of runs."""

    items: list[DreamRunRecord]
    total: int


def list_dream_runs(conn: Conn, limit: int, offset: int = 0) -> DreamRunPage:
    """The caller dream runs, newest first (id breaks ties), one page at a time."""
    with conn.cursor(row_factory=class_row(DreamRunRecord)) as cur:
        cur.execute(
            "select " + _COLUMNS + " from public.dream_runs"
            " order by requested_at desc, id limit %s offset %s",
            (limit, offset),
        )
        items = cur.fetchall()
    row = conn.execute("select count(*) from public.dream_runs").fetchone()
    return DreamRunPage(items=items, total=int(row[0]) if row else 0)


class DreamRequest(BaseModel):
    """POST /v1/dream-runs body. With repo: dream only that repo's sessions (and re-profile
    it); a pending dream of the same repo absorbs the request."""

    repo: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
        | None
    ) = None


def request_dream(conn: Conn, repo: str | None = None) -> DreamRunRecord:
    """Queue a manual dream for the caller, of one repo or of everything."""
    row = (
        conn.execute("select public.somnia_request_user_dream(%s)", (repo,)).fetchone()
        if repo is not None
        else conn.execute("select public.somnia_request_user_dream()").fetchone()
    )
    if row is None:
        raise RuntimeError("dream request returned no id")
    with conn.cursor(row_factory=class_row(DreamRunRecord)) as cur:
        cur.execute("select " + _COLUMNS + " from public.dream_runs where id = %s", (row[0],))
        run = cur.fetchone()
    if run is None:
        raise RuntimeError("requested dream run not visible")
    return run


def dream_schedule(conn: Conn, worker_interval_s: float) -> DreamSchedule:
    cron = conn.execute("select public.somnia_dream_cron_schedule()").fetchone()
    runs = list_dream_runs(conn, 1).items
    stats = conn.execute(
        "select max(finished_at) filter (where status = 'succeeded'),"
        " count(*) filter (where status = 'requested') from public.dream_runs"
    ).fetchone()
    return DreamSchedule(
        pg_cron_schedule=cron[0] if cron else None,
        worker_interval_s=worker_interval_s,
        last_run=runs[0] if runs else None,
        last_success_at=stats[0] if stats else None,
        pending_requests=int(stats[1]) if stats else 0,
    )
