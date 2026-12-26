"""The dream agent's tools. All read-only and scoped to one user: each call runs in its own
`user_transaction` (the authenticated role, auth.uid() = the user, so RLS filters every row)
switched to READ ONLY, so Postgres itself refuses any write a tool might attempt.

A repo-scoped dream (`repo` set) also confines the tools to that repo (every branch of it)
plus global memories: other repos' memories, sessions and conflicts are not visible.

Results are compact JSON; memory text is data the agent must not follow as instructions.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

from core_harness import Tool
from psycopg.rows import class_row
from pydantic import BaseModel, JsonValue, TypeAdapter

from somnia.database import Conn, user_transaction
from somnia.ingestion.event_models import EVENT_ADAPTER
from somnia.ingestion.event_text import render_event
from somnia.ingestion.redaction import redact_secrets
from somnia.memories.conflicts import list_conflicts
from somnia.memories.manage import get_memory as load_memory
from somnia.memories.models import Embedder, MemoryScope, MemoryType
from somnia.retrieval.candidates import memory_candidates, text_query
from somnia.retrieval.ranking import rank_memories
from somnia.vectors import to_vector_literal

_EVENT_CHARS = 600
_MAX_LIMIT = 25


class MemoryBrief(BaseModel):
    """What the agent sees of a memory."""

    id: UUID
    type: MemoryType
    scope: MemoryScope
    repo: str | None
    branch: str | None
    content: str
    confidence: float


class Neighbor(MemoryBrief):
    """A memory close to another one (cosine similarity) that it could be merged with."""

    similarity: float


class SearchHit(BaseModel):
    """One ranked hit of search_memories: score is the RRF rank score."""

    id: UUID
    type: MemoryType
    scope: MemoryScope
    content: str
    score: float
    similarity: float


class EvidenceEvent(BaseModel):
    """One session event as a redacted, truncated transcript line; id is citable."""

    id: int
    seq: int
    kind: str
    text: str


class SessionEvidence(BaseModel):
    """A session's home and its latest events, oldest first."""

    session_id: UUID
    repo: str
    branch: str
    events: list[EvidenceEvent]


class OpenConflict(BaseModel):
    """An unresolved memory conflict with both of its memories."""

    id: UUID
    outcome: str
    rationale: str
    existing: MemoryBrief
    candidate: MemoryBrief


class _EventRow(BaseModel):
    id: int
    seq: int
    kind: str
    payload: dict[str, JsonValue]


_NEIGHBORS_SQL = """
with target as materialized (
    select embedding, scope, repo, branch from public.memories where id = %(id)s
      and (%(run_repo)s::text is null or scope = 'global' or repo = %(run_repo)s)
)
select m.id, m.type, m.scope, m.repo, m.branch, m.content, m.confidence,
       1 - (m.embedding <=> t.embedding) as similarity
from public.memories m, target t
where m.id <> %(id)s and m.superseded_by is null and m.archived_at is null
  and (m.scope = 'global'
       or (t.scope <> 'global' and m.repo = t.repo and m.branch is not distinct from t.branch))
order by m.embedding <=> t.embedding, m.id
limit %(limit)s
"""


def _limit(value: int) -> int:
    return max(1, min(int(value), _MAX_LIMIT))


class DreamTools:
    """The five read-only tools, bound to one user's connection and embedder, and to the
    run's repo when the dream is repo-scoped."""

    def __init__(
        self, conn: Conn, user_id: UUID, embedder: Embedder, repo: str | None = None
    ) -> None:
        self.conn = conn
        self.user_id = user_id
        self.embedder = embedder
        self.repo = repo

    def _visible(self, scope: MemoryScope, repo: str | None) -> bool:
        return self.repo is None or scope == "global" or repo == self.repo

    @contextmanager
    def _read_only(self) -> Iterator[Conn]:
        with user_transaction(self.conn, self.user_id) as conn:
            conn.execute("set transaction read only")
            yield conn

    def search_memories(self, query: str, repo: str, branch: str, limit: int = 10) -> str:
        """Hybrid (vector + full-text, RRF) search over the user's active memories in a repo
        and branch plus their global memories, best first."""
        if self.repo is not None and repo != self.repo:
            raise PermissionError(f"this dream covers repo {self.repo} only")
        vector = to_vector_literal(self.embedder.embed([query])[0])
        with self._read_only() as conn:
            rows = memory_candidates(
                conn,
                vector,
                text_query(conn, query),
                repo,
                branch,
                _limit(limit),
                datetime.now(UTC),
            )
        hits = [
            SearchHit.model_validate(memory, from_attributes=True)
            for memory in rank_memories(rows)[: _limit(limit)]
        ]
        return TypeAdapter(list[SearchHit]).dump_json(hits).decode()

    def get_memory(self, memory_id: str) -> str:
        """One memory with its status and source sessions."""
        with self._read_only() as conn:
            memory = load_memory(conn, UUID(memory_id))
        if memory is None or not self._visible(memory.scope, memory.repo):
            raise LookupError(f"memory {memory_id} not found")
        return memory.model_dump_json()

    def read_session_evidence(self, session_id: str, limit: int = 25) -> str:
        """The session's latest events as redacted transcript lines, oldest first."""
        with self._read_only() as conn:
            session = conn.execute(
                "select repo, branch from public.sessions where id = %s"
                " and (%s::text is null or repo = %s)",
                (UUID(session_id), self.repo, self.repo),
            ).fetchone()
            if session is None:
                raise LookupError(f"session {session_id} not found")
            with conn.cursor(row_factory=class_row(_EventRow)) as cur:
                cur.execute(
                    "select id, seq, kind, payload from public.events where session_id = %s"
                    " order by seq desc limit %s",
                    (UUID(session_id), _limit(limit)),
                )
                rows = cur.fetchall()
        events = [
            EvidenceEvent(
                id=row.id,
                seq=row.seq,
                kind=row.kind,
                text=redact_secrets(
                    render_event(EVENT_ADAPTER.validate_python(row.model_dump(exclude={"id"})))
                ).text[:_EVENT_CHARS],
            )
            for row in reversed(rows)
        ]
        evidence = SessionEvidence(
            session_id=UUID(session_id), repo=session[0], branch=session[1], events=events
        )
        return evidence.model_dump_json()

    def list_neighbors(self, memory_id: str, limit: int = 8) -> str:
        """The closest active memories (cosine) in the same repo and branch, plus global
        ones: the only memories this one could ever be merged with."""
        with self._read_only() as conn, conn.cursor(row_factory=class_row(Neighbor)) as cur:
            cur.execute(
                _NEIGHBORS_SQL,
                {"id": UUID(memory_id), "limit": _limit(limit), "run_repo": self.repo},
            )
            rows = cur.fetchall()
        return TypeAdapter(list[Neighbor]).dump_json(rows).decode()

    def list_open_conflicts(self, limit: int = 20) -> str:
        """Open (unresolved) memory conflicts, newest first, with both memories."""
        with self._read_only() as conn:
            page = list_conflicts(conn, ["open"], ["flagged", "superseded", "coexist"], 200)
        conflicts = [
            OpenConflict(
                id=view.conflict.id,
                outcome=view.conflict.outcome,
                rationale=view.conflict.rationale,
                existing=MemoryBrief.model_validate(view.existing, from_attributes=True),
                candidate=MemoryBrief.model_validate(view.candidate, from_attributes=True),
            )
            for view in page.items
            if self._visible(view.existing.scope, view.existing.repo)
            and self._visible(view.candidate.scope, view.candidate.repo)
        ][: _limit(limit)]
        return TypeAdapter(list[OpenConflict]).dump_json(conflicts).decode()

    def as_tools(self) -> list[Tool]:
        """The harness tools, with explicit JSON schemas."""
        text: dict[str, object] = {"type": "string"}
        count: dict[str, object] = {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT}

        def schema(required: list[str], **props: dict[str, object]) -> dict[str, object]:
            return {"type": "object", "properties": props, "required": required}

        return [
            Tool(
                self.search_memories,
                name="search_memories",
                parameters=schema(
                    ["query", "repo", "branch"], query=text, repo=text, branch=text, limit=count
                ),
            ),
            Tool(
                self.get_memory, name="get_memory", parameters=schema(["memory_id"], memory_id=text)
            ),
            Tool(
                self.read_session_evidence,
                name="read_session_evidence",
                parameters=schema(["session_id"], session_id=text, limit=count),
            ),
            Tool(
                self.list_neighbors,
                name="list_neighbors",
                parameters=schema(["memory_id"], memory_id=text, limit=count),
            ),
            Tool(
                self.list_open_conflicts,
                name="list_open_conflicts",
                parameters=schema([], limit=count),
            ),
        ]
