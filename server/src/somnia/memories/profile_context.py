"""The caller's project profile for a repo (RLS-scoped), highest-priority entries first."""

from datetime import datetime
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel

from somnia.database import Conn
from somnia.memories.models import ProfileSection

# Order sections appear in (and are kept in) when packing under a token budget.
SECTION_PRIORITY: tuple[ProfileSection, ...] = (
    "stack",
    "conventions",
    "architecture",
    "decisions",
    "pitfalls",
    "open_work",
)


class ProfileEntryOut(BaseModel):
    id: UUID
    section: ProfileSection
    content: str
    confidence: float
    source_memory_id: UUID | None
    source_checkpoint_id: UUID | None
    source_session_ids: list[UUID]
    updated_at: datetime
    disputed: bool = False


class ProjectProfileOut(BaseModel):
    repo: str
    version: int
    updated_at: datetime
    entries: list[ProfileEntryOut]


class _ProfileHead(BaseModel):
    id: UUID
    repo: str
    version: int
    updated_at: datetime


def entry_text(entry: ProfileEntryOut) -> str:
    return f"[{entry.section}] {entry.content}"


def load_profile(conn: Conn, repo: str, now: datetime | None = None) -> ProjectProfileOut | None:
    """The profile and its unretired entries. With NOW, entries backed by a memory whose
    valid_until has passed are left out too."""
    with conn.cursor(row_factory=class_row(_ProfileHead)) as cur:
        cur.execute(
            "select id, repo, version, updated_at from public.project_profiles where repo = %s",
            (repo,),
        )
        head = cur.fetchone()
    if head is None:
        return None
    with conn.cursor(row_factory=class_row(ProfileEntryOut)) as cur:
        cur.execute(
            "select id, section, content, confidence, source_memory_id, source_checkpoint_id,"
            " source_session_ids, updated_at from public.project_profile_entries"
            " where profile_id = %s and retired_at is null"
            " and (%s::timestamptz is null or source_memory_id is null or exists ("
            "   select 1 from public.memories m where m.id = source_memory_id"
            "   and (m.valid_until is null or m.valid_until > %s::timestamptz)))"
            " order by array_position(%s::text[], section), confidence desc, updated_at desc",
            (head.id, now, now, list(SECTION_PRIORITY)),
        )
        entries = cur.fetchall()
    return ProjectProfileOut(
        repo=head.repo, version=head.version, updated_at=head.updated_at, entries=entries
    )
