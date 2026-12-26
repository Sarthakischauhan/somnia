"""Candidate generation for retrieval: exact, scope-filtered vector and full-text ranks.

Both lists are computed over the caller's scope only (RLS user, plus repo/branch or global).
The vector list is an exact scan of that scope (a materialized CTE fed by the scope's B-tree
partial indexes), never a filtered HNSW scan, which can run out of neighbours on other users,
repos or branches and return fewer rows than asked. HNSW only serves the dream-time nearest
neighbour lookups. The full-text list evaluates to_tsvector('english', content || ' ' || cues)
over the same scope rows; there is no full-text index, because a GIN index on that expression
can never serve this query under RLS (see migration 12). A cosine <= 0 is not similarity, so
such rows get no vector rank.

Free text becomes an OR of its stemmed english lexemes: an AND (plainto/websearch) query
would only match memories containing every word of a natural-language question.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel

from somnia.database import Conn
from somnia.retrieval.ranking import MemoryCandidateRow

_TSV = (
    "to_tsvector('english'::regconfig,"
    " {alias}.content || ' ' || array_to_string({alias}.cues, ' '))"
)
_TSQUERY = "%(tq)s::tsquery"
_ACTIVE = (
    "m.superseded_by is null and m.archived_at is null"
    " and (m.valid_until is null or m.valid_until > %(now)s)"
)
_REPO_SCOPE = (
    f"{_ACTIVE} and m.scope <> 'global' and m.repo = %(repo)s"
    " and (m.scope = 'repo' or m.branch is null"
    " or m.branch in ('main', 'master') or m.branch = %(branch)s)"
)
_GLOBAL_SCOPE = f"{_ACTIVE} and m.scope = 'global'"
_PROACTIVE_REPO_SCOPE = f"{_REPO_SCOPE} and not m.on_failure_only"
_PROACTIVE_GLOBAL_SCOPE = f"{_GLOBAL_SCOPE} and not m.on_failure_only"
_REPAIR_REPO_SCOPE = (
    f"{_REPO_SCOPE} and m.stale_at is null and (m.on_failure_only or m.type = 'procedure')"
)
_REPAIR_GLOBAL_SCOPE = (
    f"{_GLOBAL_SCOPE} and m.stale_at is null and (m.on_failure_only or m.type = 'procedure')"
)

_CANDIDATE_SELECT = (
    "select m.id, m.type, m.scope, m.branch, m.content, m.confidence,"
    " 1 - (m.embedding <=> %(v)s::extensions.vector) as similarity, v.vector_rank, t.text_rank,"
    " m.file_paths, m.stale_at, m.stale_reason, m.cues, m.avoid_when, m.on_failure_only"
)


def text_query(conn: Conn, text: str) -> str | None:
    """The tsquery text for free text: its stemmed lexemes OR-ed, None when it has none
    (only stopwords)."""
    row = conn.execute(
        "select string_agg(quote_literal(lexeme), ' | ')"
        " from unnest(tsvector_to_array(to_tsvector('english'::regconfig, %s))) lexeme",
        (text,),
    ).fetchone()
    return None if row is None else row[0]


def _build_memory_sql(repo_scope: str, global_scope: str) -> str:
    return f"""
with scoped as materialized (
    select m.id, m.embedding <=> %(v)s::extensions.vector as distance
    from public.memories m where {repo_scope}
    union all
    select m.id, m.embedding <=> %(v)s::extensions.vector
    from public.memories m where {global_scope}
), vector_ranked as (
    select id, row_number() over (order by distance, id) as vector_rank
    from scoped where distance < 1 order by distance, id limit %(limit)s
), text_matches as (
    select m.id, ts_rank_cd({_TSV.format(alias="m")}, {_TSQUERY}) as text_score
    from public.memories m where {_TSV.format(alias="m")} @@ {_TSQUERY} and {repo_scope}
    union all
    select m.id, ts_rank_cd({_TSV.format(alias="m")}, {_TSQUERY})
    from public.memories m where {_TSV.format(alias="m")} @@ {_TSQUERY} and {global_scope}
), text_ranked as (
    select id, row_number() over (order by text_score desc, id) as text_rank
    from text_matches order by text_score desc, id limit %(limit)s
)
{_CANDIDATE_SELECT}
from (select id from vector_ranked union select id from text_ranked) c
join public.memories m on m.id = c.id
left join vector_ranked v on v.id = c.id
left join text_ranked t on t.id = c.id
order by coalesce(v.vector_rank, t.text_rank), m.id
"""


_MEMORY_SQL = _build_memory_sql(_PROACTIVE_REPO_SCOPE, _PROACTIVE_GLOBAL_SCOPE)
_REPAIR_SQL = _build_memory_sql(_REPAIR_REPO_SCOPE, _REPAIR_GLOBAL_SCOPE)


def memory_candidates(
    conn: Conn, vector: str, tq: str | None, repo: str, branch: str, limit: int, now: datetime
) -> list[MemoryCandidateRow]:
    """Union of the best LIMIT proactive memories by vector and by full text, in scope.
    TQ is the query's tsquery text from text_query (None when the query has no lexemes).
    Memories whose valid_until is at or before NOW or on_failure_only are excluded."""
    with conn.cursor(row_factory=class_row(MemoryCandidateRow)) as cur:
        cur.execute(
            _MEMORY_SQL,
            {
                "v": vector,
                "tq": tq,
                "repo": repo,
                "branch": branch,
                "limit": limit,
                "now": now,
            },
        )
        return cur.fetchall()


def failure_repair_candidates(
    conn: Conn, vector: str, tq: str | None, repo: str, branch: str, limit: int, now: datetime
) -> list[MemoryCandidateRow]:
    """Non-stale repair memories (on_failure_only or procedure) in scope for fallback recall."""
    with conn.cursor(row_factory=class_row(MemoryCandidateRow)) as cur:
        cur.execute(
            _REPAIR_SQL,
            {
                "v": vector,
                "tq": tq,
                "repo": repo,
                "branch": branch,
                "limit": limit,
                "now": now,
            },
        )
        return cur.fetchall()


class ChunkCandidateRow(BaseModel):
    """An undreamt chunk with its ranks in the vector and full-text lists and its highest
    cosine to the candidate memories (memory_overlap)."""

    id: int
    session_id: UUID
    content: str
    created_at: datetime
    similarity: float
    vector_rank: int | None
    text_rank: int | None
    memory_overlap: float


_CHUNK_SQL = """
with eligible_events as materialized (
    select e.id from public.events e join public.sessions s on s.id = e.session_id
    where s.repo = %(repo)s and s.branch = %(branch)s and not e.dreamed
), scored as materialized (
    select c.id, c.session_id, c.content, c.created_at, c.embedding,
           c.embedding <=> %(v)s::extensions.vector as distance,
           to_tsvector('english'::regconfig, c.content) @@ %(tq)s::tsquery as text_match,
           ts_rank_cd(to_tsvector('english'::regconfig, c.content), %(tq)s::tsquery) as text_score
    from eligible_events e join public.chunks c on c.event_id = e.id
), ranked as (
    select s.*,
           case when distance < 1 then row_number() over (
               partition by distance < 1 order by distance, id) end as vector_rank,
           case when text_match then row_number() over (
               partition by text_match order by text_score desc, id) end as text_rank
    from scored s
)
select c.id, c.session_id, c.content, c.created_at, 1 - c.distance as similarity,
       c.vector_rank, c.text_rank,
       coalesce((select max(1 - (m.embedding <=> c.embedding)) from public.memories m
                 where m.id = any(%(mids)s)), 0) as memory_overlap
from ranked c
where c.vector_rank <= %(limit)s or c.text_rank <= %(limit)s
order by coalesce(c.vector_rank, c.text_rank), c.id
"""


def undreamt_chunks(
    conn: Conn,
    vector: str,
    tq: str | None,
    repo: str,
    branch: str,
    memory_ids: Sequence[UUID],
    limit: int,
) -> list[ChunkCandidateRow]:
    """Chunks of undreamt events on the requested branch (RLS-scoped), ranked both ways.
    TQ is the query's tsquery text from text_query, the same one memory_candidates gets."""
    with conn.cursor(row_factory=class_row(ChunkCandidateRow)) as cur:
        cur.execute(
            _CHUNK_SQL,
            {
                "v": vector,
                "tq": tq,
                "repo": repo,
                "branch": branch,
                "mids": list(memory_ids),
                "limit": limit,
            },
        )
        return cur.fetchall()


def pinned_memories(conn: Conn, repo: str, branch: str, now: datetime) -> list[MemoryCandidateRow]:
    """Active, unexpired pinned memories of the repo (repo or branch scope) and the user's
    global ones, most confident first. They are packed right after the profile."""
    with conn.cursor(row_factory=class_row(MemoryCandidateRow)) as cur:
        cur.execute(
            f"select m.id, m.type, m.scope, m.branch, m.content, m.confidence, 0.0 as similarity,"
            f" null::bigint as vector_rank, null::bigint as text_rank,"
            f" m.file_paths, m.stale_at, m.stale_reason, m.cues, m.avoid_when, m.on_failure_only"
            f" from public.memories m"
            f" where m.pinned and ({_PROACTIVE_REPO_SCOPE} or {_PROACTIVE_GLOBAL_SCOPE})"
            f" order by m.confidence desc, m.id",
            {"repo": repo, "branch": branch, "now": now},
        )
        return cur.fetchall()
