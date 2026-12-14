"""Retrieval latency on a seeded multi-user dataset (local Postgres + pgvector only).

Seeds deterministic synthetic memories and chunks for many users, then times GET /v1/context
for one user through the in-process API (device token auth + RLS, FakeEmbedder vectors).
With --explain, the database also logs EXPLAIN ANALYZE for two extra requests (a multi-word
query and a single-keyword one) through auto_explain (server log, needs superuser), after
timing so logging never skews the numbers.

    uv run python -m scripts.bench_retrieval_latency --output latency.json
"""

import argparse
import json
import os
import random
import statistics
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID

import psycopg
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from scripts.benchmark_memory import database
from somnia.api.app import create_app
from somnia.config import ApiSettings
from somnia.db.vectors import to_vector_literal
from tests.conftest import FIXED_NOW, Device, make_device
from tests.fixtures.providers import FakeEmbedder

Conn = psycopg.Connection[tuple[object, ...]]
TYPES = ("fact", "decision", "convention", "gotcha", "todo")


class BenchShape(BaseModel):
    """Dataset and workload size: users, repos, memories, sessions, chunks, timed queries,
    warmups, k and the random seed."""

    users: int
    repos_per_user: int
    memories_per_repo: int
    global_memories_per_user: int
    sessions_per_user: int
    chunks_per_session: int
    undreamt_share: float
    queries: int
    warmup: int
    k: int
    seed: int


class LatencyReport(BaseModel):
    """The bench result: the shape, the seeded row counts, the querying user's in-scope
    memories, latency percentiles in ms, and how many requests returned fewer than k items."""

    shape: BenchShape
    memories: int
    chunks: int
    eligible_memories_for_query_user: int
    p50_ms: float
    p95_ms: float
    mean_ms: float
    max_ms: float
    mean_items_returned: float
    short_results: int  # requests that returned fewer than k items (memories + chunks)


def _vocabulary(rng: random.Random, size: int) -> list[str]:
    letters = "abcdefghijklmnopqrstuvwxyz"
    return ["".join(rng.choice(letters) for _ in range(rng.randint(4, 9))) for _ in range(size)]


def _text(rng: random.Random, words: list[str]) -> str:
    return " ".join(rng.choice(words) for _ in range(rng.randint(8, 16)))


def _vector(embedder: FakeEmbedder, text: str) -> str:
    return to_vector_literal(embedder.embed([text])[0])


def _memory_rows(
    rng: random.Random, words: list[str], user: UUID, repos: list[str], shape: BenchShape
) -> Iterator[tuple[object, ...]]:
    embedder = FakeEmbedder()
    scoped: list[tuple[str, str | None]] = [
        (r, None) for r in repos for _ in range(shape.memories_per_repo)
    ]
    scoped += [("", None)] * shape.global_memories_per_user
    for repo, branch in scoped:
        text = _text(rng, words)
        created = FIXED_NOW - timedelta(days=rng.uniform(0, 180))
        yield (
            user,
            rng.choice(TYPES),
            "repo" if repo else "global",
            repo or None,
            branch,
            text,
            _vector(embedder, text),
            round(rng.uniform(0.3, 0.95), 2),
            created,
            created,
        )


def _seed_user(
    conn: Conn, rng: random.Random, words: list[str], shape: BenchShape, device: Device
) -> list[str]:
    repos = [f"org{device.user_id.hex[:6]}/repo{i}" for i in range(shape.repos_per_user)]
    with (
        conn.cursor() as cur,
        cur.copy(
            "copy public.memories (user_id, type, scope, repo, branch, content, embedding,"
            " confidence, created_at, updated_at) from stdin"
        ) as copy,
    ):
        for memory_row in _memory_rows(rng, words, device.user_id, repos, shape):
            copy.write_row(memory_row)
    embedder = FakeEmbedder()
    for s in range(shape.sessions_per_user):
        row = conn.execute(
            "insert into public.sessions (user_id, device_id, repo, branch, started_at)"
            " values (%s, %s, %s, 'main', %s) returning id",
            (device.user_id, device.device_id, repos[s % len(repos)], FIXED_NOW),
        ).fetchone()
        assert row is not None
        session_id = row[0]
        for seq in range(1, shape.chunks_per_session + 1):
            text = _text(rng, words)
            dreamt = rng.random() >= shape.undreamt_share
            event = conn.execute(
                "insert into public.events (user_id, session_id, seq, kind, payload,"
                " processed_at, dreamed) values (%s, %s, %s, 'message', '{}', %s, %s)"
                " returning id",
                (device.user_id, session_id, seq, FIXED_NOW, dreamt),
            ).fetchone()
            assert event is not None
            conn.execute(
                "insert into public.chunks (user_id, session_id, event_id, ord, content,"
                " embedding, created_at) values (%s, %s, %s, 0, %s, %s::extensions.vector, %s)",
                (device.user_id, session_id, event[0], text, _vector(embedder, text), FIXED_NOW),
            )
    return repos


def _queries(rng: random.Random, words: list[str], count: int) -> list[str]:
    return [" ".join(rng.choice(words) for _ in range(rng.randint(3, 6))) for _ in range(count)]


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


def run(service: str, api: str, shape: BenchShape, explain: bool) -> LatencyReport:
    """Seed a throwaway database (SERVICE_URL as owner, API_URL as the API role) and time the
    context requests; EXPLAIN logs two more requests after timing when asked."""
    rng = random.Random(shape.seed)
    words = _vocabulary(rng, 3000)
    with psycopg.connect(service, autocommit=True) as conn:
        devices = [make_device(conn, f"bench-{i}") for i in range(shape.users)]
        target_repos: list[str] = []
        for i, device in enumerate(devices):
            repos = _seed_user(conn, rng, words, shape, device)
            target_repos = repos if i == 0 else target_repos
        conn.execute("analyze")
        counts = conn.execute(
            "select (select count(*) from public.memories), (select count(*) from public.chunks)"
        ).fetchone()
        assert counts is not None
        target = devices[0]
        eligible = conn.execute(
            "select count(*) from public.memories where user_id = %s"
            " and (scope = 'global' or repo = %s)",
            (target.user_id, target_repos[0]),
        ).fetchone()
        assert eligible is not None
        queries = _queries(rng, words, shape.queries + shape.warmup)
        timings, returned = _time_requests(api, target, target_repos[0], queries, shape)
        if explain:
            db = conn.info.dbname
            conn.execute(f'alter database "{db}" set session_preload_libraries = auto_explain')
            conn.execute(f'alter database "{db}" set auto_explain.log_min_duration = 0')
            conn.execute(f'alter database "{db}" set auto_explain.log_analyze = on')
            conn.execute(f'alter database "{db}" set auto_explain.log_buffers = on')
            # One multi-word query (the timed shape) and one single-keyword lookup.
            _time_requests(api, target, target_repos[0], [queries[0], words[0]], shape)
    return LatencyReport(
        shape=shape,
        memories=int(str(counts[0])),
        chunks=int(str(counts[1])),
        eligible_memories_for_query_user=int(str(eligible[0])),
        p50_ms=statistics.median(timings),
        p95_ms=_percentile(timings, 95),
        mean_ms=statistics.fmean(timings),
        max_ms=max(timings),
        mean_items_returned=statistics.fmean(returned),
        short_results=sum(n < shape.k for n in returned),
    )


def _time_requests(
    api: str, device: Device, repo: str, queries: list[str], shape: BenchShape
) -> tuple[list[float], list[int]]:
    app = create_app(
        ApiSettings(api_database_url=SecretStr(api)), FakeEmbedder(), clock=lambda: FIXED_NOW
    )
    timings: list[float] = []
    returned: list[int] = []
    with TestClient(app) as client:
        for i, query in enumerate(queries):
            started = perf_counter()
            response = client.get(
                "/v1/context",
                headers=device.headers,
                params={
                    "repo": repo,
                    "branch": "main",
                    "query": query,
                    "k": shape.k,
                    "token_budget": 200_000,
                },
            )
            elapsed = (perf_counter() - started) * 1000
            response.raise_for_status()
            if i >= min(shape.warmup, len(queries) - 1):
                timings.append(elapsed)
                returned.append(len(response.json()["memories"]))
    return timings, returned


def main() -> None:
    """Parse the shape from the command line, run the bench and print the report; --output
    writes it as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--repos-per-user", type=int, default=5)
    parser.add_argument("--memories-per-repo", type=int, default=500)
    parser.add_argument("--global-memories-per-user", type=int, default=50)
    parser.add_argument("--sessions-per-user", type=int, default=10)
    parser.add_argument("--chunks-per-session", type=int, default=50)
    parser.add_argument("--undreamt-share", type=float, default=0.1)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    shape = BenchShape(
        users=args.users,
        repos_per_user=args.repos_per_user,
        memories_per_repo=args.memories_per_repo,
        global_memories_per_user=args.global_memories_per_user,
        sessions_per_user=args.sessions_per_user,
        chunks_per_session=args.chunks_per_session,
        undreamt_share=args.undreamt_share,
        queries=args.queries,
        warmup=args.warmup,
        k=args.k,
        seed=args.seed,
    )
    started = datetime.now()
    with database(os.environ["SOMNIA_TEST_DATABASE_URL"]) as (service, api):
        report = run(service, api, shape, args.explain)
    if args.output:
        args.output.write_text(json.dumps(report.model_dump(), indent=2) + "\n")
    print(report.model_dump_json(indent=2, exclude={"shape"}))
    print(f"wall time {(datetime.now() - started).total_seconds():.0f} s")


if __name__ == "__main__":
    main()
