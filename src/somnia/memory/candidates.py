"""Candidate generation for retrieval: exact, scope-filtered vector and full-text ranks.

Both lists are computed over the caller's scope only (RLS user, plus repo/branch or global).
The vector list is an exact scan of that scope (a materialized CTE fed by the scope's B-tree
partial indexes), never a filtered HNSW scan, which can run out of neighbours on other users,
repos or branches and return fewer rows than asked. The full-text list uses the partial GIN
index on memories.content_tsv when the planner finds it selective. A cosine <= 0 is not
similarity, so such rows get no vector rank.

Free text becomes an OR of its stemmed english lexemes: an AND (plainto/websearch) query
would only match memories containing every word of a natural-language question.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from psycopg.rows import class_row
from pydantic import BaseModel

from somnia.db.client import Conn
from somnia.memory.ranking import MemoryCandidateRow

_QUERY_CTE = (
    "q as materialized (select %(v)s::extensions.vector as v, to_tsquery('simple', ("
    "  select string_agg(quote_literal(lexeme), ' | ')"
    "  from unnest(tsvector_to_array(to_tsvector('english', %(text)s))) lexeme)) as tq)"
)
_ACTIVE = "m.superseded_by is null and m.archived_at is null"
_REPO_SCOPE = (
    f"{_ACTIVE} and m.scope <> 'global' and m.repo = %(repo)s"
    " and (m.scope = 'repo' or m.branch = %(branch)s)"
)
_GLOBAL_SCOPE = f"{_ACTIVE} and m.scope = 'global'"

_MEMORY_SQL = f"""
with {_QUERY_CTE},
scoped as materialized (
    select m.id, m.embedding <=> q.v as distance from public.memories m, q where {_REPO_SCOPE}
    union all
    select m.id, m.embedding <=> q.v from public.memories m, q where {_GLOBAL_SCOPE}
), vector_ranked as (
    select id, row_number() over (order by distance, id) as vector_rank
    from scoped where distance < 1 order by distance, id limit %(limit)s
), text_matches as (
    select m.id, ts_rank_cd(m.content_tsv, q.tq) as text_score
    from public.memories m, q where m.content_tsv @@ q.tq and {_REPO_SCOPE}
    union all
    select m.id, ts_rank_cd(m.content_tsv, q.tq)
    from public.memories m, q where m.content_tsv @@ q.tq and {_GLOBAL_SCOPE}
), text_ranked as (
    select id, row_number() over (order by text_score desc, id) as text_rank
    from text_matches order by text_score desc, id limit %(limit)s
)
select m.id, m.type, m.scope, m.content, m.confidence, m.created_at, m.last_used_at,
       1 - (m.embedding <=> q.v) as similarity, v.vector_rank, t.text_rank
from (select id from vector_ranked union select id from text_ranked) c
join public.memories m on m.id = c.id
cross join q
left join vector_ranked v on v.id = c.id
left join text_ranked t on t.id = c.id
order by coalesce(v.vector_rank, t.text_rank), m.id
"""


def memory_candidates(
    conn: Conn, vector: str, text: str, repo: str, branch: str, limit: int
) -> list[MemoryCandidateRow]:
    """Union of the best LIMIT memories by vector and the best LIMIT by full text, in scope."""
    with conn.cursor(row_factory=class_row(MemoryCandidateRow)) as cur:
        cur.execute(
            _MEMORY_SQL,
            {"v": vector, "text": text, "repo": repo, "branch": branch, "limit": limit},
        )
        return cur.fetchall()


class ChunkCandidateRow(BaseModel):
    id: int
    session_id: UUID
    content: str
    created_at: datetime
    similarity: float
    vector_rank: int | None
    text_rank: int | None
    memory_overlap: float


_CHUNK_SQL = f"""
with {_QUERY_CTE},
eligible_events as materialized (
    select e.id from public.events e join public.sessions s on s.id = e.session_id
    where s.repo = %(repo)s and s.branch = %(branch)s and not e.dreamed
), scored as materialized (
    select c.id, c.session_id, c.content, c.created_at, c.embedding,
           c.embedding <=> q.v as distance,
           to_tsvector('english', c.content) @@ q.tq as text_match,
           ts_rank_cd(to_tsvector('english', c.content), q.tq) as text_score
    from eligible_events e join public.chunks c on c.event_id = e.id cross join q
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
    text: str,
    repo: str,
    branch: str,
    memory_ids: Sequence[UUID],
    limit: int,
) -> list[ChunkCandidateRow]:
    """Chunks of undreamt events on the requested branch (RLS-scoped), ranked both ways."""
    with conn.cursor(row_factory=class_row(ChunkCandidateRow)) as cur:
        cur.execute(
            _CHUNK_SQL,
            {
                "v": vector,
                "text": text,
                "repo": repo,
                "branch": branch,
                "mids": list(memory_ids),
                "limit": limit,
            },
        )
        return cur.fetchall()


def near_duplicate_pairs(
    conn: Conn, memory_ids: Sequence[UUID], threshold: float
) -> frozenset[tuple[UUID, UUID]]:
    """Pairs (lower id, higher id) among the given memories whose cosine is >= threshold."""
    rows = conn.execute(
        "select a.id, b.id from public.memories a join public.memories b on a.id < b.id"
        " where a.id = any(%(ids)s) and b.id = any(%(ids)s)"
        " and 1 - (a.embedding <=> b.embedding) >= %(t)s",
        {"ids": list(memory_ids), "t": threshold},
    ).fetchall()
    return frozenset((UUID(str(a)), UUID(str(b))) for a, b in rows)
