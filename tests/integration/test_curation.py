"""Dashboard curation of memories: edit (re-embedded), archive-as-delete, merge duplicates,
similar memories, and server-side sorting. All RLS-scoped to the caller."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from somnia.db.client import Conn
from somnia.db.vectors import to_vector_literal
from tests.conftest import FIXED_NOW, Device, make_device
from tests.fixtures.providers import FakeEmbedder

pytestmark = pytest.mark.db


def _memory(
    conn: Conn,
    device: Device,
    content: str,
    confidence: float = 0.6,
    sessions: list[uuid.UUID] | None = None,
    age_days: float = 1,
) -> str:
    created = FIXED_NOW - timedelta(days=age_days)
    row = conn.execute(
        "insert into public.memories (user_id, type, scope, repo, content, embedding, confidence,"
        " source_session_ids, created_at, updated_at) values (%s, 'fact', 'repo', 'acme/api',"
        " %s, %s::extensions.vector, %s, %s, %s, %s) returning id",
        (
            device.user_id,
            content,
            to_vector_literal(FakeEmbedder().embed([content])[0]),
            confidence,
            sessions or [],
            created,
            created,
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
