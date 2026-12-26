"""Dreaming protections: pinned memories are never silently superseded or merged away, and
expired or long-stale unpinned memories are archived (never deleted) during dreaming."""

import os
from datetime import datetime
from uuid import UUID

from somnia.db.client import Conn

DEFAULT_STALE_ARCHIVE_DAYS = 30.0


def stale_archive_days() -> float:
    """SOMNIA_STALE_ARCHIVE_DAYS, default 30. Invalid or non-positive values use the default."""
    raw = os.environ.get("SOMNIA_STALE_ARCHIVE_DAYS")
    try:
        days = float(raw) if raw else DEFAULT_STALE_ARCHIVE_DAYS
    except ValueError:
        return DEFAULT_STALE_ARCHIVE_DAYS
    return days if days > 0 else DEFAULT_STALE_ARCHIVE_DAYS


def is_pinned(conn: Conn, memory_id: UUID) -> bool:
    row = conn.execute("select pinned from public.memories where id = %s", (memory_id,)).fetchone()
    return bool(row and row[0])


def pinned_among(conn: Conn, ids: list[UUID]) -> bool:
    if not ids:
        return False
    return (
        conn.execute(
            "select 1 from public.memories where id = any(%s) and pinned limit 1", (ids,)
        ).fetchone()
        is not None
    )


def archive_expired_and_stale(conn: Conn, user_id: UUID, now: datetime) -> int:
    """Archive active unpinned memories whose valid_until has passed, or whose stale_at is
    older than SOMNIA_STALE_ARCHIVE_DAYS. Pinned memories stay. Returns rows archived."""
    cur = conn.execute(
        "update public.memories set archived_at = %(now)s, updated_at = %(now)s"
        " where user_id = %(u)s and superseded_by is null and archived_at is null and not pinned"
        " and ((valid_until is not null and valid_until <= %(now)s)"
        "   or (stale_at is not null"
        "       and stale_at < %(now)s - make_interval(secs => %(secs)s)))",
        {"u": user_id, "now": now, "secs": stale_archive_days() * 86400},
    )
    return cur.rowcount
