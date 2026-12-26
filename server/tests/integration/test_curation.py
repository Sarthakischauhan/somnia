"""Dashboard curation of memories: edit (re-embedded), archive-as-delete, merge duplicates,
similar memories, and server-side sorting. All RLS-scoped to the caller."""

import threading
import uuid
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import errors

from somnia.db.client import Conn, user_transaction
from somnia.db.vectors import to_vector_literal
from tests.conftest import FIXED_NOW, Device, TestDatabase, make_device
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    confidence: float = 0.6,
    sessions: list[uuid.UUID] | None = None,
    age_days: float = 1,
    repo: str = "acme/api",
    scope: str = "repo",
    use_count: int = 0,
) -> str:
    created = FIXED_NOW - timedelta(days=age_days)
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding, confidence,"
        " source_session_ids, created_at, updated_at, use_count)"
        " values (%s, 'fact', %s, %s, %s, %s::extensions.vector, %s, %s, %s, %s, %s) returning id",
        (
            device.user_id,
            scope,
            repo,
            content,
            to_vector_literal(FakeEmbedder().embed([content])[0]),
            confidence,
            sessions or [],
            created,
            created,
            use_count,
        ),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _context(client: TestClient, device: Device, query: str) -> list[str]:
    response = client.get(
        "/v1/context",
        headers=device.headers,
        params={"repo": "acme/api", "branch": "main", "query": query},
    )
    assert response.status_code == 200, response.text
    return [m["content"] for m in response.json()["memories"]]


def test_edit_rewords_and_re_embeds_a_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device, "deploys go through fly")
    edited = client.patch(
        f"/v1/memories/{memory_id}",
        headers=device.headers,
        json={"content": "deploys go through render blueprints", "type": "decision"},
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["content"], edited.json()["type"]) == (
        "deploys go through render blueprints",
        "decision",
    )
    assert _context(client, device, "render blueprints") == ["deploys go through render blueprints"]
    stored = service_conn.execute(
        "select embedding::text = %s::extensions.vector::text from public.memories where id = %s",
        (
            to_vector_literal(FakeEmbedder().embed(["deploys go through render blueprints"])[0]),
            memory_id,
        ),
    ).fetchone()
    assert stored == (True,)
    stranger = make_device(service_conn, "stranger")
    path = f"/v1/memories/{memory_id}"
    assert client.patch(path, headers=stranger.headers, json={"content": "x"}).status_code == 404
    assert client.patch(path, headers=device.headers, json={"content": ""}).status_code == 422


def test_delete_archives_instead_of_removing(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    memory_id = _memory(service_conn, device, "the cache lives in redis")
    stranger = make_device(service_conn, "stranger")
    assert client.delete(f"/v1/memories/{memory_id}", headers=stranger.headers).status_code == 404
    deleted = client.delete(f"/v1/memories/{memory_id}", headers=device.headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["archived_at"] is not None
    assert client.get("/v1/memories", headers=device.headers).json()["items"] == []
    assert service_conn.execute("select count(*) from public.memories").fetchone() == (1,)
    assert _context(client, device, "cache redis") == []


def test_merge_supersedes_duplicates_into_the_kept_memory(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    s1, s2, s3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    keep = _memory(service_conn, device, "run tests with uv run pytest", 0.5, [s1])
    dup = _memory(service_conn, device, "tests run with uv run pytest -q", 0.9, [s2, s1])
    dup2 = _memory(service_conn, device, "use uv run pytest for the tests", 0.4, [s3])
    other = make_device(service_conn, "stranger")
    theirs = _memory(service_conn, other, "their memory")
    body: dict[str, Any] = {"keep_id": keep, "merge_ids": [dup, dup2]}

    assert client.post("/v1/memories/merge", headers=other.headers, json=body).status_code == 404
    with_theirs = {"keep_id": keep, "merge_ids": [dup, theirs]}
    assert (
        client.post("/v1/memories/merge", headers=device.headers, json=with_theirs).status_code
        == 404
    )
    itself = {"keep_id": keep, "merge_ids": [keep]}
    assert client.post("/v1/memories/merge", headers=device.headers, json=itself).status_code == 422

    merged = client.post(
        "/v1/memories/merge",
        headers=device.headers,
        json={**body, "content": "run the tests with uv run pytest"},
    )
    assert merged.status_code == 200, merged.text
    kept = merged.json()
    assert kept["content"] == "run the tests with uv run pytest"
    assert kept["confidence"] == pytest.approx(0.9)
    assert sorted(kept["source_session_ids"]) == sorted(str(s) for s in (s1, s2, s3))
    rows = service_conn.execute(
        "select id::text, superseded_by::text from public.memories where id = any(%s::uuid[])",
        ([dup, dup2],),
    ).fetchall()
    assert {row[1] for row in rows} == {keep}
    assert _context(client, device, "uv run pytest tests") == ["run the tests with uv run pytest"]
    # Merging superseded memories again finds nothing active.
    assert client.post("/v1/memories/merge", headers=device.headers, json=body).status_code == 404
    detail = client.get(f"/v1/memories/{keep}", headers=device.headers).json()
    assert {m["id"] for m in detail["supersedes"]} == {dup, dup2}


def test_similar_lists_merge_candidates_closest_first(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    target = _memory(service_conn, device, "format with ruff format before commit")
    close = _memory(service_conn, device, "always ruff format before every commit")
    _memory(service_conn, device, "frontend uses tailwind")
    archived = _memory(service_conn, device, "ruff format before commit please")
    service_conn.execute(
        "update public.memories set archived_at = now() where id = %s", (archived,)
    )
    response = client.get(
        f"/v1/memories/{target}/similar", headers=device.headers, params={"limit": 2}
    )
    assert response.status_code == 200, response.text
    similar = response.json()
    assert similar[0]["memory"]["id"] == close
    assert target not in [s["memory"]["id"] for s in similar]
    assert archived not in [s["memory"]["id"] for s in similar]
    assert similar[0]["similarity"] >= similar[1]["similarity"]
    stranger = make_device(service_conn, "stranger")
    path = f"/v1/memories/{target}/similar"
    assert client.get(path, headers=stranger.headers).status_code == 404


def test_memories_sort_server_side(client: TestClient, device: Device, service_conn: Conn) -> None:
    for content, confidence in (("b note", 0.5), ("a note", 0.9), ("c note", 0.1)):
        _memory(service_conn, device, content, confidence)
    page = client.get(
        "/v1/memories", headers=device.headers, params={"sort": "confidence", "order": "asc"}
    ).json()
    assert [m["content"] for m in page["items"]] == ["c note", "b note", "a note"]
    bad = client.get("/v1/memories", headers=device.headers, params={"sort": "content; drop"})
    assert bad.status_code == 422


MERGE_SQL = "select public.somnia_merge_memories(%s, %s, null, null)"


def test_merge_refuses_to_cross_repos_scopes_or_branches(
    client: TestClient, database: TestDatabase, device: Device, service_conn: Conn
) -> None:
    api = _memory(service_conn, device, "run the api tests with uv run pytest")
    web = _memory(service_conn, device, "run the web tests with pnpm vitest", repo="acme/web")
    scoped_to_branch = service_conn.execute(
        "update public.memories set scope = 'branch', branch = 'topic' where id = %s returning id",
        (_memory(service_conn, device, "topic only note"),),
    ).fetchone()
    assert scoped_to_branch is not None
    body = {"keep_id": web, "merge_ids": [api]}
    refused = client.post("/v1/memories/merge", headers=device.headers, json=body)
    assert refused.status_code == 422, refused.text
    assert _context(client, device, "api tests uv run pytest") == [
        "run the api tests with uv run pytest"
    ]

    # Enforced by the function itself, not just the route.
    with psycopg.connect(database.api_url) as conn:
        for keep, merge in ((web, api), (api, str(scoped_to_branch[0]))):
            with (
                pytest.raises(errors.InvalidParameterValue),
                user_transaction(conn, device.user_id),
            ):
                conn.execute(MERGE_SQL, (keep, [merge]))
    still_active = service_conn.execute(
        "select count(*) from public.memories where superseded_by is null"
    ).fetchone()
    assert still_active == (3,)

    # A global keeper is served in every repo, so it may absorb a repo's duplicate.
    shared = _memory(service_conn, device, "run tests with uv run pytest", scope="global")
    merged = client.post(
        "/v1/memories/merge", headers=device.headers, json={"keep_id": shared, "merge_ids": [api]}
    )
    assert merged.status_code == 200, merged.text


def test_similar_only_offers_memories_that_can_be_merged(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    target = _memory(service_conn, device, "format with ruff format before commit")
    same_repo = _memory(service_conn, device, "always ruff format before every commit")
    _memory(service_conn, device, "ruff format before commit in web", repo="acme/web")
    similar = client.get(f"/v1/memories/{target}/similar", headers=device.headers).json()
    assert [s["memory"]["id"] for s in similar] == [same_repo]


def test_concurrent_merges_cannot_absorb_the_same_memory_twice(
    database: TestDatabase, device: Device, service_conn: Conn
) -> None:
    keep_a = _memory(service_conn, device, "keeper a")
    keep_b = _memory(service_conn, device, "keeper b")
    victim = _memory(service_conn, device, "victim c", use_count=5)
    second: list[object] = []
    with (
        psycopg.connect(database.api_url) as first_conn,
        psycopg.connect(database.api_url) as c2,
    ):

        def second_merge() -> None:
            with user_transaction(c2, device.user_id):
                row = c2.execute(MERGE_SQL, (keep_b, [victim])).fetchone()
                second.append(row[0] if row else None)

        with user_transaction(first_conn, device.user_id):
            first_conn.execute(MERGE_SQL, (keep_a, [victim]))
            thread = threading.Thread(target=second_merge)
            thread.start()
            thread.join(1.0)
            assert thread.is_alive(), "the second merge must wait for the victim's row lock"
        thread.join(10)
    assert second == [None]
    counts: dict[str, int] = dict(
        service_conn.execute(
            "select id::text, use_count from public.memories where id = any(%s::uuid[])",
            ([keep_a, keep_b],),
        ).fetchall()
    )
    assert counts == {keep_a: 5, keep_b: 0}
    superseded = service_conn.execute(
        "select superseded_by::text from public.memories where id = %s", (victim,)
    ).fetchone()
    assert superseded == (keep_a,)


def test_opposite_merges_do_not_deadlock(
    database: TestDatabase, device: Device, service_conn: Conn
) -> None:
    a = _memory(service_conn, device, "alpha")
    b = _memory(service_conn, device, "beta")
    results: list[object] = []
    with psycopg.connect(database.api_url) as c1, psycopg.connect(database.api_url) as c2:

        def merge(conn: psycopg.Connection[tuple[object, ...]], keep: str, other: str) -> None:
            with user_transaction(conn, device.user_id):
                row = conn.execute(MERGE_SQL, (keep, [other])).fetchone()
                results.append(row[0] if row else None)

        threads = [
            threading.Thread(target=merge, args=(c1, a, b)),
            threading.Thread(target=merge, args=(c2, b, a)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
    assert sorted(map(str, results)) == sorted([str(a), "None"]) or sorted(
        map(str, results)
    ) == sorted([str(b), "None"])


def test_merge_settles_open_conflicts_and_redirects_the_rest(
    client: TestClient, device: Device, service_conn: Conn
) -> None:
    keep = _memory(service_conn, device, "deploys go through render")
    dup = _memory(service_conn, device, "deploys use render blueprints")
    third = _memory(service_conn, device, "deploys use fly")

    def conflict(existing: str, candidate: str) -> str:
        row = service_conn.execute(
            "insert into public.memory_conflicts (user_id, repo, existing_memory_id,"
            " candidate_memory_id, outcome, status) values (%s, 'acme/api', %s, %s, 'flagged',"
            " 'open') returning id::text",
            (device.user_id, existing, candidate),
        ).fetchone()
        assert row is not None
        return str(row[0])

    between_them = conflict(keep, dup)
    with_third = conflict(third, dup)
    merged = client.post(
        "/v1/memories/merge", headers=device.headers, json={"keep_id": keep, "merge_ids": [dup]}
    )
    assert merged.status_code == 200, merged.text
    rows = {
        row[0]: row[1:]
        for row in service_conn.execute(
            "select id::text, status, resolution, existing_memory_id::text,"
            " candidate_memory_id::text from public.memory_conflicts"
        ).fetchall()
    }
    assert rows[between_them][:2] == ("resolved", "keep_both")
    assert rows[with_third] == ("open", None, third, keep)
    open_disputes = client.get("/v1/conflicts", headers=device.headers).json()["items"]
    assert [c["conflict"]["id"] for c in open_disputes] == [with_third]
