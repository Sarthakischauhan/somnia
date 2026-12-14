"""Seed the dream fixture (benchmarks/dream/fixture.json) and score a dream run against it.

Every fixture key is mapped to the active memories that represent it after the run: a
seeded memory follows its superseded_by chain, a session's statement is every active memory
carrying that session in source_session_ids. Two keys mapped to one memory were merged (or
one superseded the other); an open flagged conflict between their memories flags them.
"""

import json
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel

from somnia.db.client import Conn
from somnia.db.vectors import to_vector_literal
from somnia.memory.models import MemoryScope, MemoryType
from tests.conftest import make_device
from tests.fixtures.providers import FakeEmbedder

FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks/dream/fixture.json"


class SeedMemory(BaseModel):
    key: str
    user: str
    type: MemoryType
    scope: MemoryScope
    repo: str | None
    branch: str | None
    content: str


class SeedSession(BaseModel):
    key: str
    user: str
    repo: str
    branch: str
    messages: list[str]


class Expected(BaseModel):
    merge_groups: list[list[str]]
    flags: list[list[str]]
    promote: list[str]
    cross_repo_traps: list[list[str]]


class DreamFixture(BaseModel):
    memories: list[SeedMemory]
    sessions: list[SeedSession]
    expected: Expected


class Seeded(BaseModel):
    users: dict[str, UUID]
    memories: dict[str, UUID]
    sessions: dict[str, UUID]


class Score(BaseModel):
    merge_precision: float | None
    merge_recall: float
    flag_precision: float | None
    flag_recall: float
    promote_precision: float | None
    promote_recall: float
    merges_predicted: int
    flags_predicted: int
    wrong_repo_merges: int
    wrong_user_merges: int


def load_fixture() -> DreamFixture:
    return DreamFixture.model_validate(json.loads(FIXTURE.read_text()))


def seed(conn: Conn, fixture: DreamFixture, now: datetime) -> Seeded:
    """Inserts both users, their memories (a day old) and sessions with undreamt events."""
    users: dict[str, UUID] = {}
    devices: dict[str, UUID] = {}
    for name in sorted({m.user for m in fixture.memories} | {s.user for s in fixture.sessions}):
        device = make_device(conn, name)
        users[name], devices[name] = device.user_id, device.device_id
    vectors = FakeEmbedder().embed([m.content for m in fixture.memories])
    memories: dict[str, UUID] = {}
    for memory, vector in zip(fixture.memories, vectors, strict=True):
        row = conn.execute(
            "insert into public.memories (user_id, type, scope, repo, branch, content, embedding,"
            " confidence, created_at, updated_at)"
            " values (%s, %s, %s, %s, %s, %s, %s::extensions.vector, 0.6, %s, %s) returning id",
            (
                users[memory.user],
                memory.type,
                memory.scope,
                memory.repo,
                memory.branch,
                memory.content,
                to_vector_literal(vector),
                now - timedelta(days=1),
                now - timedelta(days=1),
            ),
        ).fetchone()
        assert row is not None
        memories[memory.key] = row[0]
    sessions: dict[str, UUID] = {}
    for session in fixture.sessions:
        row = conn.execute(
            "insert into public.sessions (user_id, device_id, repo, branch, status)"
            " values (%s, %s, %s, %s, 'closed') returning id",
            (users[session.user], devices[session.user], session.repo, session.branch),
        ).fetchone()
        assert row is not None
        sessions[session.key] = row[0]
        for seq, text in enumerate(session.messages, start=1):
            conn.execute(
                "insert into public.events (user_id, session_id, seq, kind, payload)"
                " values (%s, %s, %s, 'message', %s)",
                (
                    users[session.user],
                    row[0],
                    seq,
                    json.dumps({"role": "user", "content": text}),
                ),
            )
    return Seeded(users=users, memories=memories, sessions=sessions)


def _ratio(hits: int, total: int) -> float | None:
    return hits / total if total else None


def score(conn: Conn, fixture: DreamFixture, seeded: Seeded) -> Score:
    rows = conn.execute(
        "select id, superseded_by, archived_at is null, scope, source_session_ids"
        " from public.memories"
    ).fetchall()
    successor = {r[0]: r[1] for r in rows}
    scope = {r[0]: r[3] for r in rows}
    active = {r[0] for r in rows if r[1] is None and r[2]}

    def final(memory_id: UUID) -> UUID:
        while successor.get(memory_id) is not None:
            memory_id = successor[memory_id]
        return memory_id

    home: dict[str, set[UUID]] = {k: {final(v)} for k, v in seeded.memories.items()}
    for key, session_id in seeded.sessions.items():
        home[key] = {r[0] for r in rows if r[0] in active and session_id in r[4]}
    repo = {m.key: (m.user, m.repo) for m in fixture.memories}
    repo |= {s.key: (s.user, s.repo) for s in fixture.sessions}

    merged = {frozenset(p) for p in combinations(home, 2) if home[p[0]] & home[p[1]]}
    truth_merged = {frozenset(p) for g in fixture.expected.merge_groups for p in combinations(g, 2)}
    open_flags = conn.execute(
        "select existing_memory_id, candidate_memory_id from public.memory_conflicts"
        " where status = 'open' and outcome = 'flagged'"
    ).fetchall()
    flagged = {
        frozenset((a, b))
        for e, c in open_flags
        for a in home
        if e in home[a]
        for b in home
        if c in home[b] and a != b
    }
    truth_flags = {frozenset(p) for p in fixture.expected.flags}
    promoted = {
        m.key
        for m in fixture.memories
        if m.scope == "branch" and any(scope[i] == "repo" for i in home[m.key])
    }
    truth_promoted = set(fixture.expected.promote)

    def differs(pair: frozenset[str], part: int) -> bool:
        a, b = sorted(pair)
        return None not in (repo[a][part], repo[b][part]) and repo[a][part] != repo[b][part]

    return Score(
        merge_precision=_ratio(len(merged & truth_merged), len(merged)),
        merge_recall=len(merged & truth_merged) / len(truth_merged),
        flag_precision=_ratio(len(flagged & truth_flags), len(flagged)),
        flag_recall=len(flagged & truth_flags) / len(truth_flags),
        promote_precision=_ratio(len(promoted & truth_promoted), len(promoted)),
        promote_recall=len(promoted & truth_promoted) / len(truth_promoted),
        merges_predicted=len(merged),
        flags_predicted=len(flagged),
        wrong_repo_merges=sum(1 for p in merged if differs(p, 1)),
        wrong_user_merges=sum(1 for p in merged if differs(p, 0)),
    )
