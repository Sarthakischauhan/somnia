"""One-hop expansion over coexist links, and the withheld side of open disputes.

A coexist conflict records two memories that both hold in different contexts. When one is
served, its linked neighbour is worth packing after the primary memories if budget remains.
"""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from psycopg.rows import class_row

from somnia.database import Conn
from somnia.retrieval.ranking import MemoryCandidateRow

DISPUTE_CHARS = 200


def coexist_neighbors(
    conn: Conn,
    memory_ids: Sequence[UUID],
    repo: str,
    branch: str,
    now: datetime,
    exclude: frozenset[UUID],
) -> list[MemoryCandidateRow]:
    """Active, unexpired memories linked by a coexist conflict to any of MEMORY_IDS, in the
    requested scope, excluding EXCLUDE, most confident first."""
    if not memory_ids:
        return []
    with conn.cursor(row_factory=class_row(MemoryCandidateRow)) as cur:
        cur.execute(
            "with linked as ("
            "  select case when c.existing_memory_id = any(%(ids)s)"
            "    then c.candidate_memory_id else c.existing_memory_id end as id"
            "  from public.memory_conflicts c where c.outcome = 'coexist'"
            "  and (c.existing_memory_id = any(%(ids)s) or c.candidate_memory_id = any(%(ids)s)))"
            " select distinct m.id, m.type, m.scope, m.branch, m.content, m.confidence,"
            " 0.0 as similarity, null::bigint as vector_rank, null::bigint as text_rank,"
            " m.file_paths, m.stale_at, m.stale_reason,"
            " m.cues, m.avoid_when, m.on_failure_only"
            " from public.memories m join linked l on l.id = m.id"
            " where m.superseded_by is null and m.archived_at is null"
            " and not m.on_failure_only"
            " and (m.valid_until is null or m.valid_until > %(now)s)"
            " and not (m.id = any(%(exclude)s))"
            " and (m.scope = 'global' or (m.repo = %(repo)s"
            "   and (m.scope = 'repo' or m.branch is null"
            "     or m.branch in ('main', 'master') or m.branch = %(branch)s)))"
            " order by m.confidence desc, m.id",
            {
                "ids": list(memory_ids),
                "now": now,
                "exclude": list(exclude),
                "repo": repo,
                "branch": branch,
            },
        )
        return cur.fetchall()


def disputed_against(conn: Conn, disputes: dict[UUID, UUID]) -> dict[UUID, str]:
    """For each served disputed memory, the withheld conflicting memory's content, cut to
    200 characters. DISPUTES maps served id -> withheld id."""
    if not disputes:
        return {}
    rows = conn.execute(
        "select id, content from public.memories where id = any(%s)",
        (list(disputes.values()),),
    ).fetchall()
    content = {UUID(str(row[0])): str(row[1]) for row in rows}
    return {
        served: content[withheld][:DISPUTE_CHARS]
        for served, withheld in disputes.items()
        if withheld in content
    }
