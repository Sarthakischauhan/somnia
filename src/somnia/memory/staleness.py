"""Git-aware staleness, server side of the thin two-step protocol.

GET /v1/memories/anchored lists the caller's active, unexpired memories anchored to files.
The client checks those paths against its own git checkout and posts verdicts to
POST /v1/memories/staleness, so the server never needs repository access. Both run under RLS.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.db.client import Conn


class AnchoredMemory(BaseModel):
    id: UUID
    file_paths: list[str]
    git_commit: str | None
    verified_at: datetime | None
    stale_at: datetime | None
    stale_reason: str | None


class StalenessCheck(BaseModel):
    memory_id: UUID
    status: Literal["verified", "stale"]
    reason: str | None = Field(default=None, max_length=500)


class StalenessReport(BaseModel):
    repo: str = Field(min_length=1)
    checks: list[StalenessCheck] = Field(max_length=500)


class StalenessResult(BaseModel):
    updated: list[AnchoredMemory]
    not_found: list[UUID]


def anchored_memories(conn: Conn, repo: str, branch: str, now: datetime) -> list[AnchoredMemory]:
    """Active, unexpired memories with file anchors in the repo (repo or branch scope) or
    global ones, oldest first."""
    with conn.cursor(row_factory=class_row(AnchoredMemory)) as cur:
        cur.execute(
            "select id, file_paths, git_commit, verified_at, stale_at, stale_reason"
            " from public.memories where superseded_by is null and archived_at is null"
            " and (valid_until is null or valid_until > %(now)s)"
            " and cardinality(file_paths) > 0"
            " and (scope = 'global' or (repo = %(repo)s"
            "   and (scope = 'repo' or branch = %(branch)s)))"
            " order by created_at, id",
            {"repo": repo, "branch": branch, "now": now},
        )
        return cur.fetchall()


def apply_staleness(conn: Conn, report: StalenessReport, now: datetime) -> StalenessResult:
    """verified: verified_at = now, stale mark cleared. stale: stale_at = now and the reason.
    Only active memories of the report's repo (or global) and visible to the caller change;
    the rest are reported in not_found."""
    updated: list[AnchoredMemory] = []
    not_found: list[UUID] = []
    for check in report.checks:
        with conn.cursor(row_factory=class_row(AnchoredMemory)) as cur:
            if check.status == "verified":
                cur.execute(
                    "update public.memories set verified_at = %(now)s, stale_at = null,"
                    " stale_reason = null, updated_at = %(now)s"
                    " where id = %(id)s and superseded_by is null and archived_at is null"
                    " and (scope = 'global' or repo = %(repo)s)"
                    " returning id, file_paths, git_commit, verified_at, stale_at, stale_reason",
                    {"now": now, "id": check.memory_id, "repo": report.repo},
                )
            else:
                cur.execute(
                    "update public.memories set stale_at = %(now)s,"
                    " stale_reason = %(reason)s, updated_at = %(now)s"
                    " where id = %(id)s and superseded_by is null and archived_at is null"
                    " and (scope = 'global' or repo = %(repo)s)"
                    " returning id, file_paths, git_commit, verified_at, stale_at, stale_reason",
                    {
                        "now": now,
                        "id": check.memory_id,
                        "repo": report.repo,
                        "reason": check.reason or "reported stale",
                    },
                )
            row = cur.fetchone()
        if row is None:
            not_found.append(check.memory_id)
        else:
            updated.append(row)
    return StalenessResult(updated=updated, not_found=not_found)
