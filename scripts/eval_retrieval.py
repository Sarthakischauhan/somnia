"""Deterministic retrieval eval: recall@k and MRR for /v1/context on a fixed fixture.

Every fixture memory is embedded with the deterministic offline FakeEmbedder (hashed bag of
words, tests/fixtures/providers.py), inserted into a throwaway migrated database and queried
through the real API. Memories that say the same thing share a fact key, so returning both
near-duplicates counts once. Run with SOMNIA_TEST_DATABASE_URL pointing at Postgres+pgvector:

    uv run python -m scripts.eval_retrieval --output eval.json
"""

import argparse
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from statistics import fmean
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from scripts.benchmark_memory import database
from somnia.api.app import create_app
from somnia.config import ApiSettings
from somnia.db.vectors import to_vector_literal
from somnia.memory.models import MemoryScope, MemoryType
from tests.conftest import ROOT, make_device
from tests.fixtures.providers import FakeEmbedder

K_VALUES = (1, 3, 5, 10)
FIXTURE = ROOT / "benchmarks/retrieval/fixture.json"


class FixtureMemory(BaseModel):
    """One fixture memory: KEY identifies the row, FACT the fact it states (restatements share it).
    AGE_DAYS places it before the fixture's NOW."""

    key: str
    fact: str
    type: MemoryType
    scope: MemoryScope
    repo: str | None
    branch: str | None
    content: str
    confidence: float
    age_days: float


class FixtureQuery(BaseModel):
    """One labelled query: the facts (FixtureMemory.fact) that count as relevant, and a KIND
    naming what the query tests."""

    query: str
    relevant: list[str]
    kind: str


class Fixture(BaseModel):
    """The whole fixture: the memories, the labelled queries, and the repo, branch and NOW the
    queries run against."""

    description: str
    now: datetime
    repo: str
    branch: str
    memories: list[FixtureMemory]
    queries: list[FixtureQuery]


class QueryResult(BaseModel):
    """One query's outcome: the relevant and returned facts, and the 1-based rank of the first
    relevant one (None when none was returned)."""

    query: str
    kind: str
    relevant: list[str]
    returned: list[str]
    first_relevant_rank: int | None


class EvalReport(BaseModel):
    """The eval result: recall at each k, MRR@10, how many out-of-scope memories were returned
    (must be 0), and every query's result."""

    memories: int
    queries: int
    k_values: list[int]
    recall: dict[str, float]
    mrr: float
    out_of_scope_returned: int
    results: list[QueryResult]


def load_fixture(path: Path = FIXTURE) -> Fixture:
    """Read and validate the fixture JSON (benchmarks/retrieval/fixture.json by default)."""
    return Fixture.model_validate_json(path.read_text())


def _seed(
    conn: psycopg.Connection[tuple[object, ...]], user_id: UUID, fixture: Fixture
) -> dict[UUID, FixtureMemory]:
    vectors = FakeEmbedder().embed([m.content for m in fixture.memories])
    seeded: dict[UUID, FixtureMemory] = {}
    for memory, vector in zip(fixture.memories, vectors, strict=True):
        created = fixture.now - timedelta(days=memory.age_days)
        row = conn.execute(
            "insert into public.memories (id, user_id, type, scope, repo, branch, content,"
            " embedding, confidence, created_at, updated_at)"
            " values (%s, %s, %s, %s, %s, %s, %s, %s::extensions.vector, %s, %s, %s) returning id",
            (
                # Fixed ids keep id tie-breaks (equal scores) identical across runs.
                uuid5(NAMESPACE_URL, f"somnia-retrieval-eval/{memory.key}"),
                user_id,
                memory.type,
                memory.scope,
                memory.repo,
                memory.branch,
                memory.content,
                to_vector_literal(vector),
                memory.confidence,
                created,
                created,
            ),
        ).fetchone()
        assert row is not None
        seeded[UUID(str(row[0]))] = memory
    return seeded


def _in_scope(memory: FixtureMemory, fixture: Fixture) -> bool:
    if memory.scope == "global":
        return True
    return memory.repo == fixture.repo and (
        memory.scope == "repo" or memory.branch == fixture.branch
    )


def _score(results: list[QueryResult], seeded_out_of_scope: int, fixture: Fixture) -> EvalReport:
    recall: dict[str, float] = {}
    for k in K_VALUES:
        recall[f"recall@{k}"] = fmean(
            len(set(r.returned[:k]) & set(r.relevant)) / len(r.relevant) for r in results
        )
    mrr = fmean(1 / r.first_relevant_rank if r.first_relevant_rank else 0.0 for r in results)
    return EvalReport(
        memories=len(fixture.memories),
        queries=len(results),
        k_values=list(K_VALUES),
        recall=recall,
        mrr=mrr,
        out_of_scope_returned=seeded_out_of_scope,
        results=results,
    )


def evaluate(service_url: str, api_url: str, fixture: Fixture) -> EvalReport:
    """Seeds the fixture as one fresh user, then runs every query through /v1/context."""
    with psycopg.connect(service_url, autocommit=True) as conn:
        device = make_device(conn)
        seeded = _seed(conn, device.user_id, fixture)
        settings = ApiSettings(api_database_url=SecretStr(api_url))
        app = create_app(settings, FakeEmbedder(), clock=lambda: fixture.now)
        results: list[QueryResult] = []
        out_of_scope = 0
        with TestClient(app) as client:
            for query in fixture.queries:
                response = client.get(
                    "/v1/context",
                    headers=device.headers,
                    params={
                        "repo": fixture.repo,
                        "branch": fixture.branch,
                        "query": query.query,
                        "k": max(K_VALUES),
                        "token_budget": 200_000,
                    },
                )
                response.raise_for_status()
                memories = [
                    seeded[UUID(item["id"])]
                    for item in response.json()["memories"]
                    if item["source"] == "memory"
                ]
                # Serving a memory refreshes last_used_at; reset it so every query sees the
                # same fixture state regardless of order.
                conn.execute(
                    "update public.memories set last_used_at = null, use_count = 0"
                    " where user_id = %s",
                    (device.user_id,),
                )
                out_of_scope += sum(not _in_scope(m, fixture) for m in memories)
                returned = [m.fact for m in memories]
                ranks = [i + 1 for i, fact in enumerate(returned) if fact in query.relevant]
                results.append(
                    QueryResult(
                        query=query.query,
                        kind=query.kind,
                        relevant=query.relevant,
                        returned=returned,
                        first_relevant_rank=ranks[0] if ranks else None,
                    )
                )
    return _score(results, out_of_scope, fixture)


def markdown(report: EvalReport) -> str:
    """The report as a markdown table, followed by the queries with no relevant memory in the
    top k."""
    keys = [f"recall@{k}" for k in report.k_values]
    header = "| " + " | ".join([*keys, "MRR@10"]) + " |"
    divider = "|" + "---:|" * (len(keys) + 1)
    values = "| " + " | ".join(f"{report.recall[k]:.3f}" for k in keys) + f" | {report.mrr:.3f} |"
    misses = [r.query for r in report.results if r.first_relevant_rank is None]
    return "\n".join(
        [
            f"{report.queries} queries, {report.memories} memories,"
            f" out-of-scope returned: {report.out_of_scope_returned}",
            header,
            divider,
            values,
            f"no relevant memory in the top {max(report.k_values)}: {misses or 'none'}",
        ]
    )


def main() -> None:
    """Run the eval on a throwaway database and print the markdown table; --output writes JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    url = os.environ["SOMNIA_TEST_DATABASE_URL"]
    with database(url) as (service, api):
        report = evaluate(service, api, load_fixture())
    if args.output:
        args.output.write_text(json.dumps(report.model_dump(), indent=2) + "\n")
    print(markdown(report))


if __name__ == "__main__":
    main()
