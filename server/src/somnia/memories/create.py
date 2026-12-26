"""Direct memory writes (POST /v1/memories), RLS-scoped to the caller.

Content, cues, and avoid_when phrases are redacted before embedding or storage. An exact
normalized match in the same (user, scope, repo, branch, type) refreshes that memory instead
of inserting a duplicate. supersedes_id marks an existing owned memory superseded by the
written one, through the owner-checked somnia_supersede_memory, which also logs the resolved
conflict.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from psycopg import errors
from pydantic import BaseModel, Field, model_validator

from somnia.database import Conn
from somnia.ingestion.redaction import redact_secrets
from somnia.memories.cues import embedding_text, normalize_phrases, union_phrases
from somnia.memories.manage import MemoryRecord, get_memory
from somnia.memories.models import Embedder, MemoryScope, MemoryType
from somnia.memories.provenance import normalize_file_paths, union_file_paths
from somnia.vectors import to_vector_literal


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1)
    type: MemoryType = "fact"
    scope: MemoryScope = "repo"
    repo: str | None = None
    branch: str | None = None
    pinned: bool = False
    valid_until: datetime | None = None
    confidence: float = Field(default=0.85, ge=0, le=1)
    supersedes_id: UUID | None = None
    file_paths: list[str] = Field(default_factory=list)
    git_commit: str | None = None
    cues: list[str] = Field(default_factory=list)
    avoid_when: list[str] = Field(default_factory=list)
    on_failure_only: bool = False

    @model_validator(mode="after")
    def scope_matches_location(self) -> "MemoryCreate":
        if self.scope == "global" and (self.repo is not None or self.branch is not None):
            raise ValueError("global memories carry no repo or branch")
        if self.scope != "global" and not self.repo:
            raise ValueError("repo is required unless scope is global")
        if self.scope == "branch" and not self.branch:
            raise ValueError("branch is required when scope is branch")
        if self.scope == "repo" and self.branch is not None:
            raise ValueError("branch is only allowed when scope is branch")
        return self


class EmptyContentError(ValueError):
    """Nothing is left of the content after secret redaction."""


class SupersedeError(ValueError):
    """supersedes_id is missing, not the caller's, or no longer active."""


class InvalidCreateValidityError(ValueError):
    """valid_until is not in the future of the insert (memories_valid_window)."""


class CreatedMemory(BaseModel):
    memory: MemoryRecord
    outcome: Literal["created", "deduplicated"]


def normalize(content: str) -> str:
    """Case- and whitespace-insensitive form used for exact-match dedupe."""
    return " ".join(content.split()).lower()


def _caller(conn: Conn) -> UUID:
    row = conn.execute("select auth.uid()").fetchone()
    if row is None or row[0] is None:
        raise RuntimeError("direct memory writes need an RLS-scoped connection")
    return UUID(str(row[0]))


def _duplicate(conn: Conn, body: MemoryCreate, content: str) -> UUID | None:
    rows = conn.execute(
        "select id, content from public.memories where scope = %s"
        " and repo is not distinct from %s and branch is not distinct from %s and type = %s"
        " and superseded_by is null and archived_at is null order by created_at, id",
        (body.scope, body.repo, body.branch, body.type),
    ).fetchall()
    wanted = normalize(content)
    for memory_id, existing in rows:
        if normalize(str(existing)) == wanted:
            return UUID(str(memory_id))
    return None


def _supersede(conn: Conn, old_id: UUID, new_id: UUID) -> None:
    if old_id == new_id:
        raise SupersedeError("a memory cannot supersede itself")
    row = conn.execute("select public.somnia_supersede_memory(%s, %s)", (old_id, new_id)).fetchone()
    if row is None or row[0] is not True:
        raise SupersedeError("supersedes_id is not an active memory of the caller")


def _clean_phrases(phrases: list[str]) -> list[str]:
    return normalize_phrases([redact_secrets(p).text for p in phrases])


def create_memory(conn: Conn, body: MemoryCreate, embedder: Embedder) -> CreatedMemory:
    """Runs inside the caller's RLS transaction. Raises EmptyContentError,
    SupersedeError or InvalidCreateValidityError; the route maps them to 422, and the
    transaction rolls back a supersede that fails after the insert."""
    content = redact_secrets(body.content).text.strip()
    if not content:
        raise EmptyContentError("content is empty after secret redaction")
    cues = _clean_phrases(body.cues)
    avoid_when = _clean_phrases(body.avoid_when)
    try:
        with conn.transaction():
            paths = normalize_file_paths(body.file_paths)
            duplicate = _duplicate(conn, body, content)
            if duplicate is not None:
                stored = conn.execute(
                    "select file_paths, cues, avoid_when from public.memories"
                    " where id = %s for update",
                    (duplicate,),
                ).fetchone()
                old_paths = [str(p) for p in stored[0]] if stored is not None else []
                old_cues = [str(p) for p in stored[1]] if stored is not None else []
                old_avoid = [str(p) for p in stored[2]] if stored is not None else []
                merged_paths = union_file_paths(old_paths, paths)
                merged_cues = union_phrases(old_cues, cues)
                merged_avoid = union_phrases(old_avoid, avoid_when)
                reembed = (
                    to_vector_literal(embedder.embed([embedding_text(content, merged_cues)])[0])
                    if merged_cues != old_cues
                    else None
                )
                conn.execute(
                    "update public.memories set updated_at = now(),"
                    " pinned = pinned or %s, confidence = greatest(confidence, %s),"
                    " valid_until = coalesce(%s, valid_until), file_paths = %s,"
                    " git_commit = coalesce(%s, git_commit),"
                    " cues = %s, avoid_when = %s,"
                    " on_failure_only = on_failure_only or %s,"
                    " embedding = coalesce(%s::extensions.vector, embedding),"
                    " stale_at = case when %s then null else stale_at end,"
                    " stale_reason = case when %s then null else stale_reason end"
                    " where id = %s",
                    (
                        body.pinned,
                        body.confidence,
                        body.valid_until,
                        merged_paths,
                        body.git_commit,
                        merged_cues,
                        merged_avoid,
                        body.on_failure_only,
                        reembed,
                        bool(paths) or body.git_commit is not None,
                        bool(paths) or body.git_commit is not None,
                        duplicate,
                    ),
                )
                if body.supersedes_id is not None:
                    _supersede(conn, body.supersedes_id, duplicate)
                memory = get_memory(conn, duplicate)
                if memory is None:
                    raise RuntimeError("deduplicated memory disappeared")
                return CreatedMemory(memory=memory, outcome="deduplicated")
            vector = embedder.embed([embedding_text(content, cues)])[0]
            row = conn.execute(
                "insert into public.memories (user_id, type, scope, repo, branch, content,"
                " embedding, confidence, pinned, valid_until, file_paths, git_commit,"
                " cues, avoid_when, on_failure_only)"
                " values (%s, %s, %s, %s, %s, %s, %s::extensions.vector, %s, %s, %s, %s, %s,"
                " %s, %s, %s) returning id",
                (
                    _caller(conn),
                    body.type,
                    body.scope,
                    body.repo,
                    body.branch,
                    content,
                    to_vector_literal(vector),
                    body.confidence,
                    body.pinned,
                    body.valid_until,
                    paths,
                    body.git_commit,
                    cues,
                    avoid_when,
                    body.on_failure_only,
                ),
            ).fetchone()
            if row is None:
                raise RuntimeError("memory insert returned no row")
            new_id = UUID(str(row[0]))
            if body.supersedes_id is not None:
                _supersede(conn, body.supersedes_id, new_id)
            memory = get_memory(conn, new_id)
            if memory is None:
                raise RuntimeError("inserted memory is not visible")
            return CreatedMemory(memory=memory, outcome="created")
    except errors.CheckViolation as exc:
        if exc.diag.constraint_name == "memories_valid_window":
            raise InvalidCreateValidityError("valid_until must be after valid_from") from exc
        raise
