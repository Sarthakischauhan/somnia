"""Project learnings: the caller's project-profile entries across repos, curated from the
dashboard (RLS-scoped, entries are retired, never deleted).

A memory-backed entry is a projection of its memory, which stays the source of truth: its
wording is edited on the memory (re-embedded, so retrieval sees the edit too) and the next
profile rebuild carries it over. Choices the rebuild would otherwise overwrite are recorded
on the entry: a user-chosen section pins it (section_pinned) and a user retirement sticks
(user_retired). Retiring a learning removes it from the profile; its memory stays active.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import sql
from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.db.client import Conn
from somnia.memory.curation import StaleMergeError, merge_memory_rows
from somnia.memory.models import ProfileSection

LearningSort = Literal["updated_at", "created_at", "confidence", "section", "repo"]

_COLUMNS = (
    "e.id, p.repo, e.section, e.content, e.confidence, e.source_memory_id,"
    " e.source_checkpoint_id, e.source_branch, e.source_session_ids, e.section_pinned,"
    " e.user_retired, e.retired_at, e.created_at, e.updated_at"
)
_FROM = (
    " from public.project_profile_entries e join public.project_profiles p on p.id = e.profile_id"
)
_FILTER = (
    " where (%(repo)s::text is null or p.repo = %(repo)s)"
    " and (%(section)s::text is null or e.section = %(section)s)"
    " and (%(q)s::text is null or e.content ilike '%%' || %(q)s || '%%')"
    " and (%(retired)s or e.retired_at is null)"
)


class LearningRecord(BaseModel):
    """A project-profile entry with its repo and provenance (source memory or checkpoint)."""

    id: UUID
    repo: str
    section: ProfileSection
    content: str
    confidence: float
    source_memory_id: UUID | None
    source_checkpoint_id: UUID | None
    source_branch: str | None
    source_session_ids: list[UUID]
    section_pinned: bool
    user_retired: bool
    retired_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LearningFilter(BaseModel):
    """Filters, sort and paging for list_learnings (q is a case-insensitive substring)."""

    repo: str | None = None
    section: ProfileSection | None = None
    q: str | None = None
    include_retired: bool = False
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    sort: LearningSort = "updated_at"
    order: Literal["asc", "desc"] = "desc"


class LearningPage(BaseModel):
    """One page of learnings, the total matches, and the matches per section."""

    items: list[LearningRecord]
    total: int
    # Matches per section under the same filters with the section filter left out.
    sections: dict[ProfileSection, int]


class LearningPatch(BaseModel):
    """Edits to one learning: wording, section (pins it unless section_pinned is false),
    section_pinned (false hands the section back to the profile rebuild) or retired
    (retire or restore)."""

    content: str | None = Field(default=None, min_length=1)
    section: ProfileSection | None = None
    section_pinned: bool | None = None
    retired: bool | None = None


class LearningMerge(BaseModel):
    """Keep one learning and retire the others (same repo); memory-backed ones merge at source."""

    keep_id: UUID
    merge_ids: list[UUID] = Field(min_length=1)


def list_learnings(conn: Conn, f: LearningFilter) -> LearningPage:
    """The caller's learnings across repos, filtered, sorted and paged (RLS-scoped)."""
    params = {
        "repo": f.repo,
        "section": f.section,
        "q": f.q or None,
        "retired": f.include_retired,
        "limit": f.limit,
        "offset": f.offset,
    }
    query = sql.SQL(
        "select {columns}{source}{filters} order by {sort} {direction} nulls last, e.id"
        " limit %(limit)s offset %(offset)s"
    ).format(
        columns=sql.SQL(_COLUMNS),
        source=sql.SQL(_FROM),
        filters=sql.SQL(_FILTER),
        sort=sql.Identifier("p" if f.sort == "repo" else "e", f.sort),
        direction=sql.SQL("asc" if f.order == "asc" else "desc"),
    )
    with conn.cursor(row_factory=class_row(LearningRecord)) as cur:
        cur.execute(query, params)
        items = cur.fetchall()
    row = conn.execute("select count(*)" + _FROM + _FILTER, params).fetchone()
    by_section = conn.execute(
        "select e.section, count(*)" + _FROM + _FILTER + " group by e.section",
        {**params, "section": None},
    ).fetchall()
    return LearningPage(
        items=items,
        total=int(row[0]) if row else 0,
        sections={section: int(count) for section, count in by_section},
    )


def get_learning(conn: Conn, entry_id: UUID) -> LearningRecord | None:
    """One learning, or None when it does not exist or is not the caller's."""
    with conn.cursor(row_factory=class_row(LearningRecord)) as cur:
        cur.execute("select " + _COLUMNS + _FROM + " where e.id = %s", (entry_id,))
        return cur.fetchone()


def patch_learning(
    conn: Conn, entry_id: UUID, patch: LearningPatch, vector: str | None
) -> LearningRecord | None:
    """vector is the embedding of patch.content, used when the entry has a source memory."""
    entry = get_learning(conn, entry_id)
    if entry is None:
        return None
    if patch.content is not None and entry.source_memory_id is not None:
        conn.execute(
            "update public.memories set content = %s, embedding = %s::extensions.vector,"
            " updated_at = now() where id = %s",
            (patch.content, vector, entry.source_memory_id),
        )
    conn.execute(
        "update public.project_profile_entries set"
        " content = coalesce(%(content)s, content),"
        " section = coalesce(%(section)s, section),"
        " section_pinned = coalesce(%(pinned)s::boolean,"
        "   section_pinned or %(section)s::text is not null),"
        " user_retired = coalesce(%(retired)s, user_retired),"
        " retired_at = case when %(retired)s::boolean is null then retired_at"
        "   when %(retired)s then coalesce(retired_at, now()) else null end,"
        " updated_at = now() where id = %(id)s",
        {
            "content": patch.content,
            "section": patch.section,
            "pinned": patch.section_pinned,
            "retired": patch.retired,
            "id": entry_id,
        },
    )
    return get_learning(conn, entry_id)


def merge_learnings(conn: Conn, merge: LearningMerge) -> LearningRecord | None:
    """Keeps one entry and retires the rest (same repo, all active). Duplicates backed by
    memories are merged at the source too, so retrieval stops serving them twice."""
    keep = get_learning(conn, merge.keep_id)
    others = [get_learning(conn, entry_id) for entry_id in dict.fromkeys(merge.merge_ids)]
    merged = [o for o in others if o is not None and o.id != merge.keep_id]
    if (
        keep is None
        or keep.retired_at is not None
        or len(merged) != len(others)
        or any(o.retired_at is not None or o.repo != keep.repo for o in merged)
    ):
        return None
    memory_ids = list(
        dict.fromkeys(
            o.source_memory_id
            for o in merged
            if o.source_memory_id is not None and o.source_memory_id != keep.source_memory_id
        )
    )
    memories_merged = (
        keep.source_memory_id is None
        or not memory_ids
        or merge_memory_rows(conn, keep.source_memory_id, memory_ids, None, None) is not None
    )
    if not memories_merged:
        # Raised inside the request transaction, so nothing is committed.
        raise StaleMergeError("a memory behind these learnings was archived or merged")
    conn.execute(
        "update public.project_profile_entries set user_retired = true,"
        " retired_at = now(), updated_at = now() where id = any(%s)",
        ([o.id for o in merged],),
    )
    conn.execute(
        "update public.project_profile_entries k set"
        " confidence = greatest(k.confidence, %(confidence)s),"
        " source_session_ids = array(select unnest(k.source_session_ids)"
        "   union select unnest(%(sessions)s::uuid[])),"
        " updated_at = now() where k.id = %(id)s",
        {
            "confidence": max(o.confidence for o in merged),
            "sessions": [s for o in merged for s in o.source_session_ids],
            "id": keep.id,
        },
    )
    return get_learning(conn, keep.id)
