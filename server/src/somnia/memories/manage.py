"""Memory browsing and curation for the admin UI (RLS-scoped, no deletes)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import errors, sql
from psycopg.rows import class_row
from pydantic import BaseModel, Field

from somnia.database import MAX_OFFSET, Conn
from somnia.ingestion.redaction import redact_secrets
from somnia.memories.cues import normalize_phrases
from somnia.memories.models import MemoryScope, MemoryType
from somnia.memories.provenance import normalize_file_paths
from somnia.sessions.models import SessionRecord

_COLUMNS = (
    "id, type, scope, repo, branch, content, confidence, use_count, last_used_at,"
    " created_at, updated_at, archived_at, superseded_by, source_session_ids,"
    " pinned, valid_from, valid_until,"
    " file_paths, git_commit, verified_at, stale_at, stale_reason,"
    " cues, avoid_when, on_failure_only"
)


class MemoryRecord(BaseModel):
    id: UUID
    type: MemoryType
    scope: MemoryScope
    repo: str | None
    branch: str | None
    content: str
    confidence: float
    use_count: int
    last_used_at: datetime | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None
    superseded_by: UUID | None
    source_session_ids: list[UUID]
    pinned: bool
    valid_from: datetime
    valid_until: datetime | None
    file_paths: list[str]
    git_commit: str | None
    verified_at: datetime | None
    stale_at: datetime | None
    stale_reason: str | None
    cues: list[str]
    avoid_when: list[str]
    on_failure_only: bool


MemorySort = Literal[
    "updated_at", "created_at", "last_used_at", "confidence", "use_count", "type", "scope"
]
SortOrder = Literal["asc", "desc"]


class MemoryFilter(BaseModel):
    repo: str | None = None
    branch: str | None = None
    type: MemoryType | None = None
    scope: MemoryScope | None = None
    q: str | None = None
    include_superseded: bool = False
    include_archived: bool = False
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=MAX_OFFSET)
    sort: MemorySort = "updated_at"
    order: SortOrder = "desc"


class MemoryPage(BaseModel):
    items: list[MemoryRecord]
    total: int


class MemoryOverview(BaseModel):
    memories: MemoryPage
    repos: list["RepoBranch"]


class MemoryDetail(BaseModel):
    memory: MemoryRecord
    sources: list[SessionRecord]
    supersedes: list[MemoryRecord]
    superseded_by_chain: list[MemoryRecord]


class MemoryPatch(BaseModel):
    content: str | None = Field(default=None, min_length=1)
    type: MemoryType | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    archived: bool | None = None
    pinned: bool | None = None
    valid_until: datetime | None = None
    file_paths: list[str] | None = None
    git_commit: str | None = None
    cues: list[str] | None = None
    avoid_when: list[str] | None = None
    on_failure_only: bool | None = None


_FILTER_SQL = (
    " from public.memories where (%(repo)s::text is null or repo = %(repo)s)"
    " and (%(branch)s::text is null or branch = %(branch)s)"
    " and (%(type)s::text is null or type = %(type)s)"
    " and (%(scope)s::text is null or scope = %(scope)s)"
    " and (%(q)s::text is null or content ilike '%%' || %(q)s || '%%')"
    " and (%(sup)s or superseded_by is null)"
    " and (%(arch)s or archived_at is null)"
)


def memory_overview(conn: Conn, f: MemoryFilter) -> MemoryOverview:
    return MemoryOverview(memories=list_memories(conn, f), repos=list_repo_branches(conn))


def list_memories(conn: Conn, f: MemoryFilter) -> MemoryPage:
    params = {
        "repo": f.repo,
        "branch": f.branch,
        "type": f.type,
        "scope": f.scope,
        "q": f.q or None,
        "sup": f.include_superseded,
        "arch": f.include_archived,
        "limit": f.limit,
        "offset": f.offset,
    }
    order = sql.SQL(
        "select {columns}{filters} order by {sort} {direction} nulls last, id"
        " limit %(limit)s offset %(offset)s"
    ).format(
        columns=sql.SQL(_COLUMNS),
        filters=sql.SQL(_FILTER_SQL),
        sort=sql.Identifier(f.sort),
        direction=sql.SQL("asc" if f.order == "asc" else "desc"),
    )
    with conn.cursor(row_factory=class_row(MemoryRecord)) as cur:
        cur.execute(order, params)
        items = cur.fetchall()
    row = conn.execute("select count(*)" + _FILTER_SQL, params).fetchone()
    return MemoryPage(items=items, total=int(row[0]) if row else 0)


def get_memory(conn: Conn, memory_id: UUID) -> MemoryRecord | None:
    with conn.cursor(row_factory=class_row(MemoryRecord)) as cur:
        cur.execute("select " + _COLUMNS + " from public.memories where id = %s", (memory_id,))
        return cur.fetchone()


def memory_detail(conn: Conn, memory: MemoryRecord) -> MemoryDetail:
    with conn.cursor(row_factory=class_row(MemoryRecord)) as cur:
        cur.execute(
            "with recursive newer as ("
            "  select m.*, 1 as depth from public.memories m where m.id = %(next)s"
            "  union all select m.*, n.depth + 1 from public.memories m"
            "  join newer n on m.id = n.superseded_by where n.depth < 50)"
            " select " + _COLUMNS + " from newer order by depth",
            {"next": memory.superseded_by},
        )
        newer = cur.fetchall()
        cur.execute(
            "with recursive older as ("
            "  select m.*, 1 as depth from public.memories m where m.superseded_by = %(id)s"
            "  union all select m.*, o.depth + 1 from public.memories m"
            "  join older o on m.superseded_by = o.id where o.depth < 50)"
            " select " + _COLUMNS + " from older order by depth",
            {"id": memory.id},
        )
        older = cur.fetchall()
    with conn.cursor(row_factory=class_row(SessionRecord)) as cur:
        cur.execute(
            "select id, device_id, repo, branch, git_ref, status, started_at, last_event_at,"
            " ended_at from public.sessions where id = any(%s) order by started_at",
            (memory.source_session_ids,),
        )
        sources = cur.fetchall()
    return MemoryDetail(memory=memory, sources=sources, supersedes=older, superseded_by_chain=newer)


class InvalidValidityError(ValueError):
    """valid_until is not after the memory's valid_from (memories_valid_window)."""


def patch_memory(
    conn: Conn, memory_id: UUID, patch: MemoryPatch, vector: str | None
) -> MemoryRecord | None:
    """vector is the embedding of patch.content (None when content is unchanged). pinned and
    valid_until change only when the request names them, so valid_until: null clears the
    expiry. Raises InvalidValidityError when valid_until is not after valid_from."""
    fields = patch.model_fields_set
    try:
        with conn.transaction(), conn.cursor(row_factory=class_row(MemoryRecord)) as cur:
            cur.execute(
                "update public.memories set"
                " content = coalesce(%(content)s, content),"
                " embedding = coalesce(%(vector)s::extensions.vector, embedding),"
                " type = coalesce(%(type)s, type),"
                " confidence = coalesce(%(confidence)s, confidence),"
                " archived_at = case when %(archived)s::boolean is null then archived_at"
                "   when %(archived)s then coalesce(archived_at, now()) else null end,"
                " pinned = case when %(set_pinned)s then %(pinned)s::boolean else pinned end,"
                " valid_until = case when %(set_valid_until)s then %(valid_until)s::timestamptz"
                "   else valid_until end,"
                " file_paths = case when %(set_paths)s then %(file_paths)s::text[]"
                "   else file_paths end,"
                " git_commit = case when %(set_commit)s then %(git_commit)s::text"
                "   else git_commit end,"
                " stale_at = case when %(set_paths)s or %(set_commit)s then null"
                "   else stale_at end,"
                " stale_reason = case when %(set_paths)s or %(set_commit)s then null"
                "   else stale_reason end,"
                " cues = case when %(set_cues)s then %(cues)s::text[] else cues end,"
                " avoid_when = case when %(set_avoid)s then %(avoid_when)s::text[]"
                "   else avoid_when end,"
                " on_failure_only = case when %(set_failure_only)s"
                "   then %(on_failure_only)s::boolean else on_failure_only end,"
                " updated_at = now() where id = %(id)s returning " + _COLUMNS,
                {
                    "content": patch.content,
                    "vector": vector,
                    "type": patch.type,
                    "confidence": patch.confidence,
                    "archived": patch.archived,
                    "set_pinned": "pinned" in fields and patch.pinned is not None,
                    "pinned": patch.pinned,
                    "set_valid_until": "valid_until" in fields,
                    "valid_until": patch.valid_until,
                    "set_paths": "file_paths" in fields and patch.file_paths is not None,
                    "file_paths": normalize_file_paths(patch.file_paths or []),
                    "set_commit": "git_commit" in fields and patch.git_commit is not None,
                    "git_commit": patch.git_commit,
                    "set_cues": "cues" in fields and patch.cues is not None,
                    "cues": normalize_phrases([redact_secrets(p).text for p in (patch.cues or [])]),
                    "set_avoid": "avoid_when" in fields and patch.avoid_when is not None,
                    "avoid_when": normalize_phrases(
                        [redact_secrets(p).text for p in (patch.avoid_when or [])]
                    ),
                    "set_failure_only": (
                        "on_failure_only" in fields and patch.on_failure_only is not None
                    ),
                    "on_failure_only": patch.on_failure_only,
                    "id": memory_id,
                },
            )
            return cur.fetchone()
    except errors.CheckViolation as exc:
        if exc.diag.constraint_name == "memories_valid_window":
            raise InvalidValidityError("valid_until must be after valid_from") from exc
        raise


class RepoBranch(BaseModel):
    repo: str
    branch: str


def list_repo_branches(conn: Conn) -> list[RepoBranch]:
    with conn.cursor(row_factory=class_row(RepoBranch)) as cur:
        cur.execute(
            "select distinct repo, branch from public.sessions"
            " union select distinct repo, coalesce(branch, '') from public.memories"
            "   where repo is not null"
            " order by repo, branch"
        )
        return [r for r in cur.fetchall() if r.branch]
